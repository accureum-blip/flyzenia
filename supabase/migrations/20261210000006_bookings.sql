-- =============================================================================
-- 006 Searches and bookings (blueprint §8, §9.4)
-- One shared bookings table for every channel, with channel/ownership
-- attribution, an immutable commercial snapshot, and a status state machine
-- enforced by a trigger that also writes the status history.
-- =============================================================================

create table public.search_requests (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references public.tenants(id),
  sales_channel  public.sales_channel not null,
  user_id        uuid references public.user_profiles(id) on delete set null,
  partner_id     uuid,
  api_client_id  uuid,
  product        text not null default 'flight',
  criteria       jsonb not null,
  providers      jsonb not null default '[]'::jsonb,   -- [{code, offers, latency_ms, error}]
  result_count   int not null default 0,
  created_at     timestamptz not null default now()
);
create index search_requests_tenant_time on public.search_requests (tenant_id, created_at desc);

create type public.booking_status as enum (
  'pending_payment',     -- priced and held for payment
  'payment_failed',      -- authorisation declined; may retry
  'payment_authorised',  -- funds held, supplier booking queued
  'supplier_booking',    -- supplier call in flight
  'supplier_failed',     -- supplier refused; payment voided (terminal)
  'confirmed',           -- supplier reference (PNR) held, payment captured
  'ticketed',            -- tickets / vouchers issued
  'cancel_requested',
  'cancelled',
  'expired'              -- never paid before the offer expired (terminal)
);
create type public.payment_source as enum ('card', 'wallet', 'credit', 'invoice', 'customer_payment');
create type public.supplier_refund_status as enum ('not_applicable', 'pending', 'received', 'rejected');
create type public.customer_refund_status as enum ('not_applicable', 'pending', 'refunded', 'failed');

create or replace function app.generate_booking_reference()
returns text language plpgsql volatile set search_path = '' as $$
declare
  alphabet constant text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  candidate text;
begin
  loop
    candidate := 'FZ';
    for i in 1..6 loop
      candidate := candidate || substr(alphabet, 1 + floor(random() * length(alphabet))::int, 1);
    end loop;
    exit when not exists (select 1 from public.bookings where reference = candidate);
  end loop;
  return candidate;
end $$;

create table public.bookings (
  id                     uuid primary key default gen_random_uuid(),
  reference              text not null unique,
  tenant_id              uuid not null references public.tenants(id),
  sales_channel          public.sales_channel not null,
  product                text not null default 'flight',
  status                 public.booking_status not null default 'pending_payment',
  -- ownership / attribution (§9.4); FKs for partner-side columns arrive with those tables
  customer_id            uuid not null references public.customers(id),
  booked_by_user_id      uuid references public.user_profiles(id),
  partner_id             uuid,
  organisation_id        uuid,
  branch_id              uuid,
  parent_partner_id      uuid,
  corporate_employee_id  uuid,
  api_client_id          uuid,
  pricing_profile_id     uuid,
  payment_source         public.payment_source,
  -- supplier
  provider_id            uuid not null references public.flight_api_providers(id),
  provider_code          text not null,
  supplier_offer_ref     text not null,
  supplier_reference     text,                     -- PNR / supplier booking id
  -- money (selling currency)
  currency               char(3) not null,
  total_amount           numeric(18,4) not null check (total_amount >= 0),
  -- contact
  contact_email          extensions.citext not null,
  contact_phone          text,
  -- lifecycle
  offer_expires_at       timestamptz not null,
  confirmed_at           timestamptz,
  ticketed_at            timestamptz,
  cancelled_at           timestamptz,
  cancellation_reason    text,
  supplier_refund_status public.supplier_refund_status not null default 'not_applicable',
  supplier_refund_amount numeric(18,4),
  customer_refund_status public.customer_refund_status not null default 'not_applicable',
  customer_refund_amount numeric(18,4),
  failure_reason         text,
  version                int not null default 1,
  created_at             timestamptz not null default now(),
  updated_at             timestamptz not null default now()
);
alter table public.bookings alter column reference set default app.generate_booking_reference();
create index bookings_tenant_time on public.bookings (tenant_id, created_at desc);
create index bookings_customer on public.bookings (customer_id, created_at desc);
create index bookings_booked_by on public.bookings (booked_by_user_id, created_at desc);
create index bookings_partner on public.bookings (partner_id, created_at desc) where partner_id is not null;
create index bookings_status on public.bookings (status) where status in ('payment_authorised', 'supplier_booking', 'confirmed', 'cancel_requested');
create trigger bookings_updated_at before update on public.bookings
  for each row execute function app.set_updated_at();

create table public.booking_items (
  id              uuid primary key default gen_random_uuid(),
  booking_id      uuid not null references public.bookings(id) on delete cascade,
  sequence        int not null,
  product_type    text not null default 'flight',
  origin          char(3),
  destination     char(3),
  departure_at    timestamptz,
  arrival_at      timestamptz,
  details         jsonb not null,                  -- normalised segments, cabin, baggage, fare rules
  unique (booking_id, sequence)
);

create table public.booking_passengers (
  id                     uuid primary key default gen_random_uuid(),
  booking_id             uuid not null references public.bookings(id) on delete cascade,
  traveller_id           uuid references public.travellers(id) on delete set null,
  sequence               int not null,
  passenger_type         public.traveller_type not null,
  title                  text,
  given_name             text not null,
  family_name            text not null,
  date_of_birth          date,
  gender                 public.gender not null default 'unspecified',
  nationality            char(2),
  document_type          text,
  document_number_enc    text,
  document_number_last4  text,
  document_expiry        date,
  document_country       char(2),
  unique (booking_id, sequence)
);

create table public.booking_tickets (
  id             uuid primary key default gen_random_uuid(),
  booking_id     uuid not null references public.bookings(id) on delete cascade,
  passenger_id   uuid not null references public.booking_passengers(id) on delete cascade,
  ticket_number  text not null,
  status         text not null default 'issued' check (status in ('issued', 'voided', 'refunded', 'exchanged')),
  issued_at      timestamptz not null default now(),
  unique (ticket_number)
);

-- Exact commercial terms at confirmation (§2, §17). Append-only.
create table public.booking_commercial_snapshots (
  id                 uuid primary key default gen_random_uuid(),
  booking_id         uuid not null unique references public.bookings(id) on delete cascade,
  taken_at           timestamptz not null default now(),
  supplier_currency  char(3) not null,
  supplier_amount    numeric(18,4) not null,        -- incl. supplier taxes
  supplier_taxes     numeric(18,4) not null default 0,
  fx_rate            numeric(20,10) not null,       -- supplier -> selling
  fx_source          text not null,
  selling_currency   char(3) not null,
  base_amount        numeric(18,4) not null,        -- supplier amount in selling currency
  markup_amount      numeric(18,4) not null,
  commission_amount  numeric(18,4) not null default 0,
  fees_amount        numeric(18,4) not null,
  total_amount       numeric(18,4) not null,
  applied_rules      jsonb not null,                -- [{id, name, kind, percent, fixed_amount, amount}]
  pricing_inputs     jsonb not null,                -- channel, tenant, passengers, rounding, engine version
  check (total_amount = base_amount + markup_amount + fees_amount)
);
create trigger booking_commercial_snapshots_immutable before update or delete on public.booking_commercial_snapshots
  for each row execute function app.prevent_mutation();

create table public.booking_status_history (
  id               bigint generated always as identity primary key,
  booking_id       uuid not null references public.bookings(id) on delete cascade,
  from_status      public.booking_status,
  to_status        public.booking_status not null,
  occurred_at      timestamptz not null default now(),
  actor_user_id    uuid,
  reason           text,
  correlation_id   text
);
create index booking_status_history_booking on public.booking_status_history (booking_id, id);
create trigger booking_status_history_immutable before update or delete on public.booking_status_history
  for each row execute function app.prevent_mutation();

-- -----------------------------------------------------------------------------
-- State machine. The backend sets app.actor_user_id / app.status_reason /
-- app.correlation_id (transaction-local) so history rows carry them.
-- -----------------------------------------------------------------------------
create or replace function app.booking_transition_allowed(p_from public.booking_status, p_to public.booking_status)
returns boolean language sql immutable set search_path = '' as $$
  select (p_from, p_to) in (
    ('pending_payment',    'payment_authorised'),
    ('pending_payment',    'payment_failed'),
    ('pending_payment',    'expired'),
    ('pending_payment',    'cancelled'),
    ('payment_failed',     'payment_authorised'),
    ('payment_failed',     'payment_failed'),
    ('payment_failed',     'expired'),
    ('payment_failed',     'cancelled'),
    ('payment_authorised', 'supplier_booking'),
    ('supplier_booking',   'confirmed'),
    ('supplier_booking',   'supplier_failed'),
    ('confirmed',          'ticketed'),
    ('confirmed',          'cancel_requested'),
    ('ticketed',           'cancel_requested'),
    ('cancel_requested',   'cancelled'),
    ('cancel_requested',   'confirmed'),    -- supplier rejected the cancellation
    ('cancel_requested',   'ticketed')
  )
$$;

create or replace function app.track_booking_status()
returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'UPDATE' then
    if new.status is not distinct from old.status then
      return new;
    end if;
    if not app.booking_transition_allowed(old.status, new.status) then
      raise exception 'invalid booking status transition % -> %', old.status, new.status
        using errcode = 'check_violation';
    end if;
    new.version := old.version + 1;
  end if;
  insert into public.booking_status_history (booking_id, from_status, to_status, actor_user_id, reason, correlation_id)
  values (
    new.id,
    case when tg_op = 'UPDATE' then old.status end,
    new.status,
    nullif(current_setting('app.actor_user_id', true), '')::uuid,
    nullif(current_setting('app.status_reason', true), ''),
    nullif(current_setting('app.correlation_id', true), '')
  );
  return new;
end $$;

create trigger bookings_status_insert after insert on public.bookings
  for each row execute function app.track_booking_status();
create trigger bookings_status_update before update of status on public.bookings
  for each row execute function app.track_booking_status();

-- -----------------------------------------------------------------------------
-- RLS
-- -----------------------------------------------------------------------------
alter table public.search_requests              enable row level security;
alter table public.bookings                     enable row level security;
alter table public.booking_items                enable row level security;
alter table public.booking_passengers           enable row level security;
alter table public.booking_tickets              enable row level security;
alter table public.booking_commercial_snapshots enable row level security;
alter table public.booking_status_history       enable row level security;

grant select on public.search_requests, public.bookings, public.booking_items, public.booking_passengers,
                public.booking_tickets, public.booking_commercial_snapshots, public.booking_status_history
  to authenticated;

create or replace function app.can_read_booking(p_booking public.bookings)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_booking.booked_by_user_id = auth.uid()
      or exists (select 1 from public.customers c where c.id = p_booking.customer_id and c.user_id = auth.uid())
      or app.has_permission('bookings.read')
      or app.has_permission('bookings.read', 'tenant', p_booking.tenant_id)
      or (p_booking.partner_id is not null and app.has_permission('bookings.read', 'partner', p_booking.partner_id))
$$;
grant execute on function app.can_read_booking(public.bookings) to authenticated;

create policy bookings_read on public.bookings for select to authenticated
  using (app.can_read_booking(bookings));
create policy booking_items_read on public.booking_items for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
create policy booking_passengers_read on public.booking_passengers for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
create policy booking_tickets_read on public.booking_tickets for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
create policy booking_status_history_read on public.booking_status_history for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
-- Commercial breakdown (markup, supplier cost) is internal: pricing.read only, not customers.
create policy booking_snapshots_read on public.booking_commercial_snapshots for select to authenticated
  using (
    (select app.has_permission('pricing.read'))
    or exists (select 1 from public.bookings b
               where b.id = booking_id and app.has_permission('pricing.read', 'tenant', b.tenant_id))
  );

create policy search_requests_read on public.search_requests for select to authenticated
  using ((select app.has_permission('reports.read')) or user_id = (select auth.uid()));
