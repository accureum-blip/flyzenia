-- =============================================================================
-- 007 Central ledger, payments, refunds, notification outbox (blueprint §10)
--
-- Double-entry ledger. Entry amounts are signed: debit > 0, credit < 0.
-- Every transaction must balance to zero per currency (checked at commit by a
-- deferred constraint trigger). Ledger rows are append-only: corrections are
-- new reversing transactions linked to the original.
-- Each economic event has a unique external_ref, so it can never be posted twice.
-- =============================================================================

create type public.ledger_side as enum ('debit', 'credit');

create table public.ledger_accounts (
  id           uuid primary key default gen_random_uuid(),
  tenant_id    uuid not null references public.tenants(id),
  code         text not null,            -- psp_clearing, customer_deposits, supplier_payable, markup_revenue, fee_revenue, ...
  currency     char(3) not null,
  owner_type   text not null default 'platform' check (owner_type in ('platform', 'partner', 'customer', 'api_client')),
  owner_id     uuid,
  normal_side  public.ledger_side not null,
  name         text not null,
  created_at   timestamptz not null default now(),
  check ((owner_type = 'platform') = (owner_id is null))
);
create unique index ledger_accounts_key on public.ledger_accounts
  (tenant_id, code, currency, owner_type, coalesce(owner_id, '00000000-0000-0000-0000-000000000000'::uuid));

create table public.ledger_transactions (
  id                       uuid primary key default gen_random_uuid(),
  tenant_id                uuid not null references public.tenants(id),
  kind                     text not null,   -- payment_capture, booking_fulfilment, refund, reversal, adjustment
  external_ref             text not null unique,
  booking_id               uuid references public.bookings(id),
  payment_id               uuid,
  reverses_transaction_id  uuid references public.ledger_transactions(id),
  description              text not null,
  occurred_at              timestamptz not null default now(),
  created_by               uuid,
  correlation_id           text,
  metadata                 jsonb not null default '{}'::jsonb
);
create index ledger_transactions_booking on public.ledger_transactions (booking_id) where booking_id is not null;

create table public.ledger_entries (
  id              bigint generated always as identity primary key,
  transaction_id  uuid not null references public.ledger_transactions(id),
  account_id      uuid not null references public.ledger_accounts(id),
  amount          numeric(18,4) not null check (amount <> 0),
  currency        char(3) not null,
  created_at      timestamptz not null default now()
);
create index ledger_entries_transaction on public.ledger_entries (transaction_id);
create index ledger_entries_account on public.ledger_entries (account_id, id);

create trigger ledger_transactions_immutable before update or delete on public.ledger_transactions
  for each row execute function app.prevent_mutation();
create trigger ledger_entries_immutable before update or delete on public.ledger_entries
  for each row execute function app.prevent_mutation();

-- Entry currency must match its account.
create or replace function app.check_ledger_entry_currency()
returns trigger language plpgsql set search_path = '' as $$
begin
  if not exists (select 1 from public.ledger_accounts a where a.id = new.account_id and a.currency = new.currency) then
    raise exception 'ledger entry currency % does not match account', new.currency using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger ledger_entries_currency before insert on public.ledger_entries
  for each row execute function app.check_ledger_entry_currency();

-- Balanced transactions, checked once per transaction at commit.
create or replace function app.check_ledger_transaction_balanced()
returns trigger language plpgsql set search_path = '' as $$
declare
  v_entries int;
  v_unbalanced text;
begin
  select count(*) into v_entries from public.ledger_entries where transaction_id = new.transaction_id;
  if v_entries < 2 then
    raise exception 'ledger transaction % needs at least two entries', new.transaction_id using errcode = 'check_violation';
  end if;
  select string_agg(currency || ':' || total, ', ') into v_unbalanced
  from (select currency, sum(amount) as total from public.ledger_entries
        where transaction_id = new.transaction_id group by currency having sum(amount) <> 0) s;
  if v_unbalanced is not null then
    raise exception 'ledger transaction % is unbalanced (%)', new.transaction_id, v_unbalanced using errcode = 'check_violation';
  end if;
  return null;
end $$;
create constraint trigger ledger_entries_balanced after insert on public.ledger_entries
  deferrable initially deferred
  for each row execute function app.check_ledger_transaction_balanced();

create view public.ledger_account_balances with (security_invoker = true) as
  select a.id as account_id, a.tenant_id, a.code, a.currency, a.owner_type, a.owner_id, a.normal_side,
         coalesce(sum(e.amount), 0)::numeric(18,4) as balance   -- debit-positive
  from public.ledger_accounts a
  left join public.ledger_entries e on e.account_id = a.id
  group by a.id;

-- -----------------------------------------------------------------------------
-- Payments
-- -----------------------------------------------------------------------------
create type public.payment_status as enum
  ('authorised', 'captured', 'voided', 'partially_refunded', 'refunded', 'failed');

create table public.payments (
  id                 uuid primary key default gen_random_uuid(),
  booking_id         uuid not null references public.bookings(id),
  tenant_id          uuid not null references public.tenants(id),
  method             public.payment_source not null,
  gateway            text not null,
  gateway_reference  text,
  status             public.payment_status not null,
  currency           char(3) not null,
  amount             numeric(18,4) not null check (amount > 0),
  captured_amount    numeric(18,4) not null default 0,
  refunded_amount    numeric(18,4) not null default 0,
  failure_code       text,
  failure_message    text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  check (refunded_amount <= captured_amount and captured_amount <= amount)
);
create index payments_booking on public.payments (booking_id);
-- At most one live (authorised/captured) payment per booking.
create unique index payments_one_live_per_booking on public.payments (booking_id)
  where status in ('authorised', 'captured', 'partially_refunded');
create trigger payments_updated_at before update on public.payments
  for each row execute function app.set_updated_at();

-- Every gateway interaction, append-only (reconciliation trail).
create table public.payment_events (
  id                 bigint generated always as identity primary key,
  payment_id         uuid not null references public.payments(id),
  kind               text not null check (kind in ('authorise', 'capture', 'void', 'refund')),
  amount             numeric(18,4),
  success            boolean not null,
  gateway_reference  text,
  gateway_status     text,
  error_code         text,
  occurred_at        timestamptz not null default now()
);
create index payment_events_payment on public.payment_events (payment_id, id);
create trigger payment_events_immutable before update or delete on public.payment_events
  for each row execute function app.prevent_mutation();

create table public.refunds (
  id                 uuid primary key default gen_random_uuid(),
  payment_id         uuid not null references public.payments(id),
  booking_id         uuid not null references public.bookings(id),
  amount             numeric(18,4) not null check (amount > 0),
  currency           char(3) not null,
  status             text not null check (status in ('pending', 'succeeded', 'failed')),
  gateway_reference  text,
  reason             text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
create index refunds_booking on public.refunds (booking_id);
create trigger refunds_updated_at before update on public.refunds
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- Notification outbox: written in the business transaction, delivered by workers.
-- Backend-only (no grants).
-- -----------------------------------------------------------------------------
create table public.notifications_outbox (
  id          uuid primary key default gen_random_uuid(),
  tenant_id   uuid not null references public.tenants(id),
  channel     text not null default 'email' check (channel in ('email', 'sms', 'webhook')),
  template    text not null,
  recipient   text not null,
  payload     jsonb not null default '{}'::jsonb,
  dedupe_key  text unique,
  status      text not null default 'pending' check (status in ('pending', 'sent', 'failed')),
  attempts    int not null default 0,
  last_error  text,
  created_at  timestamptz not null default now(),
  sent_at     timestamptz
);
create index notifications_outbox_pending on public.notifications_outbox (created_at) where status = 'pending';

-- -----------------------------------------------------------------------------
-- RLS
-- -----------------------------------------------------------------------------
alter table public.ledger_accounts      enable row level security;
alter table public.ledger_transactions  enable row level security;
alter table public.ledger_entries       enable row level security;
alter table public.payments             enable row level security;
alter table public.payment_events       enable row level security;
alter table public.refunds              enable row level security;
alter table public.notifications_outbox enable row level security;

grant select on public.ledger_accounts, public.ledger_transactions, public.ledger_entries,
                public.ledger_account_balances, public.payments, public.payment_events, public.refunds
  to authenticated;

create policy ledger_accounts_read on public.ledger_accounts for select to authenticated
  using ((select app.has_permission('payments.read')) or app.has_permission('payments.read', 'tenant', tenant_id));
create policy ledger_transactions_read on public.ledger_transactions for select to authenticated
  using ((select app.has_permission('payments.read')) or app.has_permission('payments.read', 'tenant', tenant_id));
create policy ledger_entries_read on public.ledger_entries for select to authenticated
  using (exists (select 1 from public.ledger_transactions t where t.id = transaction_id));

-- Payment status is visible to whoever can see the booking; gateway trail to finance only.
create policy payments_read on public.payments for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
create policy refunds_read on public.refunds for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));
create policy payment_events_read on public.payment_events for select to authenticated
  using ((select app.has_permission('payments.read')));
