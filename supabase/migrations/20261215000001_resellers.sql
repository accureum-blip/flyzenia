-- Phase 6 (migration 012): wholesalers and resellers (blueprint P5).
--
-- * Reseller terms: what a parent partner adds on top of its own cost when a
--   downstream partner sells (percent of the running net + fixed amount).
--   Versioned: one open row per relationship; a change closes it and adds a new one.
-- * Downstream attribution: every partner booking records its upstream chain
--   (bookings.reseller_path, root first) and the downstream partner's own reference.
-- * Each upstream markup is stored in the commercial snapshot and becomes a
--   'reseller_markup' earning for that ancestor when the booking is ticketed.

-- ------------------------------------------------------------ relationships --
alter table public.b2b_partner_relationships
  add column account_reference text check (char_length(account_reference) <= 60);

alter table public.b2b_partners drop constraint b2b_partners_created_via_check;
alter table public.b2b_partners add constraint b2b_partners_created_via_check
  check (created_via in ('application', 'invitation', 'reseller'));

create table public.b2b_reseller_terms (
  id                uuid primary key default gen_random_uuid(),
  relationship_id   uuid not null references public.b2b_partner_relationships(id) on delete cascade,
  parent_partner_id uuid not null references public.b2b_partners(id) on delete cascade,
  child_partner_id  uuid not null references public.b2b_partners(id) on delete cascade,
  markup_percent    numeric(7,4) not null default 0 check (markup_percent >= 0 and markup_percent <= 50),
  markup_fixed      numeric(18,4) not null default 0 check (markup_fixed >= 0),
  per_passenger     boolean not null default true,
  currency          char(3) not null,
  note              text check (char_length(note) <= 500),
  effective_from    timestamptz not null default now(),
  effective_to      timestamptz,
  created_by        uuid references public.user_profiles(id),
  created_at        timestamptz not null default now(),
  check (effective_to is null or effective_to >= effective_from)
);
create unique index b2b_reseller_terms_open on public.b2b_reseller_terms (relationship_id) where effective_to is null;
create index b2b_reseller_terms_child on public.b2b_reseller_terms (child_partner_id, effective_from desc);

-- Terms are history: only closing the open row is allowed. Removing the relationship itself (staff only)
-- cascades from inside the foreign-key trigger (depth > 0), which the guard lets through.
create or replace function app.reseller_terms_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'reseller terms are kept as history' using errcode = 'check_violation';
  end if;
  if old.effective_to is not null
     or (to_jsonb(new) - 'effective_to') <> (to_jsonb(old) - 'effective_to') then
    raise exception 'reseller terms can only be closed, not changed' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger b2b_reseller_terms_guard before update or delete on public.b2b_reseller_terms
  for each row when (pg_trigger_depth() = 0) execute function app.reseller_terms_guard();

-- ------------------------------------------------------------------ bookings --
alter table public.bookings
  add column reseller_path uuid[] not null default '{}',
  add column downstream_reference text check (char_length(downstream_reference) <= 60);
create index bookings_reseller_path on public.bookings using gin (reseller_path) where reseller_path <> '{}';

alter table public.booking_commercial_snapshots
  add column reseller_markup_amount numeric(18,4) not null default 0 check (reseller_markup_amount >= 0),
  add column reseller_markups jsonb not null default '[]'::jsonb;
alter table public.booking_commercial_snapshots drop constraint booking_commercial_snapshots_total;
alter table public.booking_commercial_snapshots add constraint booking_commercial_snapshots_total check (
  total_amount = base_amount - discount_amount + markup_amount + fees_amount + reseller_markup_amount
                 + agency_markup_amount);

-- ------------------------------------------------------------------ earnings --
alter table public.b2b_earnings drop constraint b2b_earnings_kind_check;
alter table public.b2b_earnings add constraint b2b_earnings_kind_check
  check (kind in ('commission', 'agency_markup', 'reseller_markup'));
alter table public.b2b_earnings drop constraint b2b_earnings_booking_id_kind_key;
alter table public.b2b_earnings add constraint b2b_earnings_booking_kind_partner unique (booking_id, kind, partner_id);

-- ----------------------------------------------------------------------- RLS --
alter table public.b2b_reseller_terms enable row level security;
grant select on public.b2b_reseller_terms to authenticated;
-- Both sides of the contract, and staff, may read it.
create policy b2b_reseller_terms_read on public.b2b_reseller_terms for select to authenticated
  using (app.can_see_partner(parent_partner_id) or app.can_see_partner(child_partner_id));
