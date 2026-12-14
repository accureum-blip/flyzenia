-- =============================================================================
-- Agency CRM part G (docs/AGENCY_CRM.md): cruises paid as a deposit at booking and the balance later.
--
-- A booking with deposit_amount is paid in two card payments: the deposit when booking (payments.purpose
-- 'deposit'), then the balance (purpose 'balance') by balance_due_at. The cruise line confirms the booking on the
-- deposit; documents and vouchers are issued once the balance is paid (balance_paid_at). Bookings paid in one go
-- keep deposit_amount null and payments.purpose 'full'.
-- =============================================================================

alter table public.bookings
  add column deposit_amount numeric(14, 2),
  add column balance_due_at timestamptz,
  add column balance_paid_at timestamptz,
  add column balance_reminded_at timestamptz,
  add constraint bookings_deposit_check check (
    deposit_amount is null
    or (deposit_amount > 0 and deposit_amount < total_amount and balance_due_at is not null));

comment on column public.bookings.deposit_amount is
  'Paid at booking when the supplier takes a deposit (selling currency); the rest is due by balance_due_at';
comment on column public.bookings.balance_paid_at is 'When the balance was paid; vouchers are issued after it';

create index bookings_balance_due on public.bookings (balance_due_at)
  where deposit_amount is not null and balance_paid_at is null;

alter table public.payments
  add column purpose text not null default 'full' check (purpose in ('full', 'deposit', 'balance'));

comment on column public.payments.purpose is 'full: the whole booking; deposit / balance: the two parts of a deposit booking';

-- A deposit booking has two live payments (deposit and balance): at most one live payment per purpose.
drop index public.payments_one_live_per_booking;
create unique index payments_one_live_per_booking on public.payments (booking_id, purpose)
  where status in ('authorised', 'captured', 'partially_refunded');
