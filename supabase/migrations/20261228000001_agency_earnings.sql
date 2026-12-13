-- =============================================================================
-- Agency CRM part B (docs/AGENCY_CRM.md): white-label agency earnings and payouts.
--
-- The platform collects the customer's card payment. On a ticketed white-label booking the markup and service
-- fee from the agency's own pricing rules are owed to the agency (ledger: agency_earnings_payable, owned by the
-- tenant). A cancellation refund takes back the same share of the earning. A payout settles everything owed in
-- one currency, after deducting the agency's open subscription bills in that currency.
--
-- tenant_earnings lines: 'earning' (+) when ticketed, 'reversal' (-) on refund. Unpaid lines (payout_id null)
-- are what is owed now, so a reversal after payout is taken off the next payout.
-- =============================================================================

create table public.tenant_payouts (
  id                     uuid primary key default gen_random_uuid(),
  payout_number          text not null unique,
  tenant_id              uuid not null references public.tenants(id),
  currency               char(3) not null,
  earnings_amount        numeric(18,4) not null check (earnings_amount > 0),   -- owed to the agency
  bills_offset           numeric(18,4) not null default 0 check (bills_offset >= 0),
  amount                 numeric(18,4) not null check (amount >= 0),           -- sent to the agency's bank
  bill_ids               uuid[] not null default '{}',
  reference              text not null check (char_length(reference) between 1 and 100),   -- bank transfer ref
  note                   text check (char_length(note) <= 500),
  ledger_transaction_id  uuid references public.ledger_transactions(id),
  created_by             uuid references public.user_profiles(id),
  created_at             timestamptz not null default now(),
  check (amount = earnings_amount - bills_offset)
);
create sequence public.tenant_payout_seq;
alter table public.tenant_payouts
  alter column payout_number set default ('PAY-' || lpad(nextval('public.tenant_payout_seq')::text, 6, '0'));
create index tenant_payouts_tenant on public.tenant_payouts (tenant_id, created_at desc);

create table public.tenant_earnings (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references public.tenants(id),
  booking_id     uuid not null references public.bookings(id),
  kind           text not null check (kind in ('earning', 'reversal')),
  currency       char(3) not null,
  markup_amount  numeric(18,4) not null,
  fees_amount    numeric(18,4) not null,
  amount         numeric(18,4) not null check (amount <> 0),
  refund_share   numeric(7,6) check (refund_share > 0 and refund_share <= 1),   -- reversals only
  payout_id      uuid references public.tenant_payouts(id),
  created_at     timestamptz not null default now(),
  unique (booking_id, kind),
  check (amount = markup_amount + fees_amount),
  check ((kind = 'reversal') = (refund_share is not null))
);
create index tenant_earnings_unpaid on public.tenant_earnings (tenant_id, currency) where payout_id is null;
create index tenant_earnings_tenant_time on public.tenant_earnings (tenant_id, created_at desc);

-- Lines are fixed once written; the only change allowed is linking an unpaid line to its payout.
create or replace function app.tenant_earnings_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'tenant_earnings is append-only' using errcode = 'insufficient_privilege';
  end if;
  if old.payout_id is not null or new.payout_id is null
     or (to_jsonb(new) - 'payout_id') is distinct from (to_jsonb(old) - 'payout_id') then
    raise exception 'an earning can only be linked to a payout, once' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger tenant_earnings_guard before update or delete on public.tenant_earnings
  for each row execute function app.tenant_earnings_guard();
create trigger tenant_payouts_immutable before update or delete on public.tenant_payouts
  for each row execute function app.prevent_mutation();

-- Agency administrators read their statement (invoices.read); platform finance and brand managers read all.
alter table public.tenant_earnings enable row level security;
alter table public.tenant_payouts enable row level security;
grant select on public.tenant_earnings, public.tenant_payouts to authenticated;
create policy tenant_earnings_read on public.tenant_earnings for select to authenticated
  using ((select app.has_permission('tenants.read')) or (select app.has_permission('invoices.read'))
         or app.has_permission('invoices.read', 'tenant', tenant_id));
create policy tenant_payouts_read on public.tenant_payouts for select to authenticated
  using ((select app.has_permission('tenants.read')) or (select app.has_permission('invoices.read'))
         or app.has_permission('invoices.read', 'tenant', tenant_id));

comment on table public.tenant_earnings is
  'White-label agency earnings: markup and service fee from the agency''s own pricing rules on ticketed bookings, less refunded shares';
comment on table public.tenant_payouts is
  'Payouts of agency earnings to the agency''s bank, net of the open subscription bills settled with them';
