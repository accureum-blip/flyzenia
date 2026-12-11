-- Phase 7 (migration 013/014): invoices for partners trading on credit, and payment disputes (chargebacks).
--
-- * An invoice bills a partner's credit-account activity for a period: every credit capture (a booking
--   charged on account) and every refund to credit, each billed exactly once (unique per funds transaction).
--   Invoices and their lines are immutable; corrections go into a later invoice.
-- * Settlements are applied to invoices oldest first when status and ageing are reported (computed, not stored).
-- * Disputes record card chargebacks raised by the payment provider; a lost dispute is posted to the ledger.

create sequence public.invoice_number_seq start 1001;

create table public.invoices (
  id              uuid primary key default gen_random_uuid(),
  tenant_id       uuid not null references public.tenants(id),
  partner_id      uuid not null references public.b2b_partners(id),
  invoice_number  text not null unique default ('INV-' || lpad(nextval('public.invoice_number_seq')::text, 6, '0')),
  period_from     date not null,
  period_to       date not null,
  issue_date      date not null default (now() at time zone 'utc')::date,
  due_date        date not null,
  currency        char(3) not null,
  charges         numeric(18,4) not null check (charges >= 0),
  credits         numeric(18,4) not null check (credits >= 0),   -- refunds to credit in the period
  total           numeric(18,4) not null,                         -- charges - credits; may be negative
  line_count      int not null check (line_count > 0),
  created_by      uuid references public.user_profiles(id),       -- null: the monthly billing run
  created_at      timestamptz not null default now(),
  check (period_from <= period_to and due_date >= issue_date and total = charges - credits)
);
create index invoices_partner on public.invoices (partner_id, issue_date desc);

create table public.invoice_lines (
  id                     uuid primary key default gen_random_uuid(),
  invoice_id             uuid not null references public.invoices(id) on delete cascade,
  funds_transaction_id   uuid not null unique references public.b2b_funds_transactions(id),   -- billed once
  booking_id             uuid references public.bookings(id),
  kind                   text not null check (kind in ('charge', 'refund')),
  description            text not null,
  amount                 numeric(18,4) not null,   -- charge > 0, refund < 0
  occurred_at            timestamptz not null,
  check ((kind = 'charge') = (amount > 0))
);
create index invoice_lines_invoice on public.invoice_lines (invoice_id, occurred_at);

create trigger invoices_immutable before update or delete on public.invoices
  for each row execute function app.prevent_mutation();
create trigger invoice_lines_immutable before update or delete on public.invoice_lines
  for each row execute function app.prevent_mutation();

-- Lines must add up to the invoice (checked at commit).
create or replace function app.check_invoice_total()
returns trigger language plpgsql security definer set search_path = '' as $$
declare v_inv public.invoices; v_sum numeric; v_n int;
begin
  select * into v_inv from public.invoices where id = new.invoice_id;
  select coalesce(sum(amount), 0), count(*) into v_sum, v_n from public.invoice_lines where invoice_id = new.invoice_id;
  if v_sum <> v_inv.total or v_n <> v_inv.line_count then
    raise exception 'invoice % lines (% / %) do not match its total (% / %)', v_inv.invoice_number, v_sum, v_n,
      v_inv.total, v_inv.line_count using errcode = 'check_violation';
  end if;
  return null;
end $$;
create constraint trigger invoice_lines_total after insert on public.invoice_lines
  deferrable initially deferred for each row execute function app.check_invoice_total();

-- ----------------------------------------------------------------- disputes --
create table public.payment_disputes (
  id              uuid primary key default gen_random_uuid(),
  tenant_id       uuid not null references public.tenants(id),
  payment_id      uuid not null references public.payments(id),
  booking_id      uuid not null references public.bookings(id),
  amount          numeric(18,4) not null check (amount > 0),
  currency        char(3) not null,
  reason_code     text not null check (char_length(reason_code) between 1 and 40),
  provider_reference text check (char_length(provider_reference) <= 100),
  status          text not null default 'open' check (status in ('open', 'won', 'lost')),
  note            text check (char_length(note) <= 1000),
  opened_at       timestamptz not null default now(),
  opened_by       uuid references public.user_profiles(id),
  resolved_at     timestamptz,
  resolved_by     uuid references public.user_profiles(id),
  resolution_note text check (char_length(resolution_note) <= 1000),
  ledger_transaction_id uuid references public.ledger_transactions(id),
  check ((status = 'open') = (resolved_at is null))
);
create index payment_disputes_status on public.payment_disputes (status, opened_at desc);
create unique index payment_disputes_one_open on public.payment_disputes (payment_id) where status = 'open';

-- ---------------------------------------------------------------------- RLS --
alter table public.invoices enable row level security;
alter table public.invoice_lines enable row level security;
alter table public.payment_disputes enable row level security;
grant select on public.invoices, public.invoice_lines, public.payment_disputes to authenticated;

create policy invoices_read on public.invoices for select to authenticated
  using ((select app.has_permission('invoices.read')) or app.has_permission('invoices.read', 'partner', partner_id));
create policy invoice_lines_read on public.invoice_lines for select to authenticated
  using (exists (select 1 from public.invoices i where i.id = invoice_lines.invoice_id));
create policy payment_disputes_read on public.payment_disputes for select to authenticated
  using ((select app.has_permission('payments.read')));
