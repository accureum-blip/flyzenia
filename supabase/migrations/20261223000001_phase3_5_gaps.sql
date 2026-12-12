-- Phase 3-5 follow-ups (see docs/IMPLEMENTATION_PLAN.md "Known gaps").

-- Phase 4: credit is blocked once an invoice is overdue by more than the grace period (null = never block).
alter table public.b2b_credit_accounts
  add column overdue_grace_days int default 7 check (overdue_grace_days between 0 and 90);

-- Phase 4: wallet top-ups by bank transfer. The partner tells us about a transfer; finance confirms the amount
-- actually received, which credits the wallet through the ledger (bank_clearing -> partner_wallet).
create table public.b2b_bank_transfers (
  id                     uuid primary key default gen_random_uuid(),
  partner_id             uuid not null references public.b2b_partners(id) on delete cascade,
  tenant_id              uuid not null references public.tenants(id),
  currency               char(3) not null,
  amount                 numeric(18,4) not null check (amount > 0),
  reference              text not null check (length(reference) between 3 and 100),
  note                   text,
  status                 text not null default 'pending' check (status in ('pending', 'credited', 'rejected')),
  amount_received        numeric(18,4) check (amount_received > 0),
  decision_note          text,
  requested_by           uuid references public.user_profiles(id),
  decided_by             uuid references public.user_profiles(id),
  decided_at             timestamptz,
  funds_transaction_id   uuid references public.b2b_funds_transactions(id),
  created_at             timestamptz not null default now(),
  check ((status = 'pending') = (decided_at is null))
);
create index b2b_bank_transfers_partner on public.b2b_bank_transfers (partner_id, created_at desc);
create index b2b_bank_transfers_pending on public.b2b_bank_transfers (created_at) where status = 'pending';
alter table public.b2b_bank_transfers enable row level security;  -- API only (no direct grants)

-- Phase 4: commission is reversed in proportion to what the customer got back on cancellation (none if the
-- airline kept the fare). reversed_amount is how much of the row was reversed.
alter table public.b2b_earnings add column reversed_amount numeric(18,4);
update public.b2b_earnings set reversed_amount = amount where status = 'reversed';
alter table public.b2b_earnings
  add constraint b2b_earnings_reversed_amount check (
    (status = 'reversed') = (reversed_amount is not null) and (reversed_amount is null or
                                                              (reversed_amount > 0 and reversed_amount <= amount)));

-- Phase 5: approval requests outlive the airline's offer. The search is kept so an approval after the offer
-- expired can find the same flights and fare again; the trip moves to a new booking at the new price.
alter table public.corporate_booking_approvals
  add column search_criteria jsonb,
  add column match_key text,
  add column previous_booking_ids uuid[] not null default '{}',
  add column reminded_at timestamptz;

-- Phase 5: an approver hands their approvals to a colleague for a period (holiday cover).
create table public.corporate_approval_delegations (
  id                 uuid primary key default gen_random_uuid(),
  partner_id         uuid not null references public.b2b_partners(id) on delete cascade,
  delegator_user_id  uuid not null references public.user_profiles(id),
  delegate_user_id   uuid not null references public.user_profiles(id),
  starts_at          timestamptz not null default now(),
  ends_at            timestamptz not null,
  note               text,
  created_by         uuid references public.user_profiles(id),
  created_at         timestamptz not null default now(),
  revoked_at         timestamptz,
  check (delegator_user_id <> delegate_user_id),
  check (ends_at > starts_at)
);
create index corporate_approval_delegations_active
  on public.corporate_approval_delegations (partner_id, delegate_user_id) where revoked_at is null;
alter table public.corporate_approval_delegations enable row level security;  -- API only

-- Phase 3: a quote's price can be refreshed with the airline; the customer is told when it changed.
alter table public.quotes
  add column previous_total_amount numeric(18,4) check (previous_total_amount >= 0),
  add column repriced_at timestamptz;

-- Phase 3: a structured change request on a ticket (name correction, date change), handled by support staff.
alter table public.support_tickets
  add column amendment jsonb check (amendment is null or (jsonb_typeof(amendment) = 'object'
                                                         and amendment->>'kind' in ('name_correction', 'date_change')));
