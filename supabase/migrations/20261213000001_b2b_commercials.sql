-- =============================================================================
-- 010 B2B commercials: pricing profiles, partner-scoped pricing rules, wallet,
-- credit, partner earnings (commission / agency markup), reconciliation.
-- (blueprint §8.2, §9.4, §10)
--
-- Money model for a partner booking (selling currency):
--   base            supplier amount converted
--   - discount      negotiated discount (pricing profile)
--   + markup        platform markup (profile, channel or global rule)
--   + fees          platform service fees
--   = net           what the partner owes the platform (charged to wallet/credit)
--   + agency markup the partner's own markup
--   = total         what the customer pays
--   commission      paid by the platform to the partner on ticketing (percent of base - discount)
--
-- Wallet and credit balances are projections of ledger accounts owned by the
-- partner. They are updated in the same database transaction as the ledger
-- posting, under a row lock; finance.reconcile compares the two.
-- =============================================================================

-- ---------------------------------------------------------------- permissions --
insert into public.permissions (code, category, description) values
  ('wallet.topup', 'finance', 'Top up the partner wallet by card');

insert into public.role_permissions (role_id, permission_code)
select r.id, x.perm
from (values
  ('super_admin',          array['wallet.topup']),
  ('partner_owner',        array['wallet.topup']),
  ('reseller_admin',       array['wallet.topup']),
  ('partner_finance_user', array['wallet.topup', 'pricing.read'])
) as x0(role_code, perms)
cross join lateral unnest(x0.perms) as x(perm)
join public.roles r on r.code = x0.role_code and r.tenant_id is null
on conflict do nothing;

-- ----------------------------------------------------------- pricing profiles --
create table public.b2b_pricing_profiles (
  id           uuid primary key default gen_random_uuid(),
  tenant_id    uuid not null references public.tenants(id),
  name         text not null check (length(name) between 2 and 120),
  description  text,
  status       text not null default 'active' check (status in ('active', 'archived')),
  created_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (tenant_id, name)
);
create trigger b2b_pricing_profiles_updated_at before update on public.b2b_pricing_profiles
  for each row execute function app.set_updated_at();

alter table public.b2b_partner_settings
  add column pricing_profile_id uuid references public.b2b_pricing_profiles(id);

-- New rule kinds. (New enum values cannot be used in this transaction: checks below compare text.)
alter type public.pricing_rule_kind add value if not exists 'negotiated_discount';
alter type public.pricing_rule_kind add value if not exists 'commission';
alter type public.pricing_rule_kind add value if not exists 'agency_markup';

-- Rules gain two scopes. Most specific wins: partner > profile > tenant > channel > global.
--   pricing_profile_id: platform rules for the partners on that profile (B2B only)
--   partner_id:         the partner's own agency markup (only kind allowed there)
alter table public.pricing_rules
  add column pricing_profile_id uuid references public.b2b_pricing_profiles(id) on delete cascade,
  add column partner_id uuid references public.b2b_partners(id) on delete cascade,
  add constraint pricing_rules_partner_scope check ((kind::text = 'agency_markup') = (partner_id is not null)),
  add constraint pricing_rules_profile_channel check (
    pricing_profile_id is null or sales_channel is null or sales_channel = 'b2b'),
  add constraint pricing_rules_commission_b2b check (
    kind::text <> 'commission' or sales_channel is null or sales_channel = 'b2b');
create index pricing_rules_profile on public.pricing_rules (pricing_profile_id) where pricing_profile_id is not null;
create index pricing_rules_partner on public.pricing_rules (partner_id) where partner_id is not null;

-- --------------------------------------------------------- commercial snapshot --
alter table public.booking_commercial_snapshots
  add column discount_amount numeric(18,4) not null default 0 check (discount_amount >= 0),
  add column agency_markup_amount numeric(18,4) not null default 0 check (agency_markup_amount >= 0),
  add column pricing_profile_id uuid,
  add column net_amount numeric(18,4) generated always as (total_amount - agency_markup_amount) stored;
alter table public.booking_commercial_snapshots drop constraint booking_commercial_snapshots_check;
alter table public.booking_commercial_snapshots add constraint booking_commercial_snapshots_total check (
  total_amount = base_amount - discount_amount + markup_amount + fees_amount + agency_markup_amount);

-- ---------------------------------------------------------------------- funds --
create table public.b2b_wallets (
  partner_id  uuid primary key references public.b2b_partners(id) on delete cascade,
  tenant_id   uuid not null references public.tenants(id),
  currency    char(3) not null,
  balance     numeric(18,4) not null default 0,   -- all funds, including held
  held        numeric(18,4) not null default 0 check (held >= 0),
  updated_at  timestamptz not null default now(),
  check (held <= balance)                         -- available = balance - held, never negative
);
create trigger b2b_wallets_updated_at before update on public.b2b_wallets
  for each row execute function app.set_updated_at();

create table public.b2b_credit_accounts (
  partner_id          uuid primary key references public.b2b_partners(id) on delete cascade,
  tenant_id           uuid not null references public.tenants(id),
  currency            char(3) not null,
  credit_limit        numeric(18,4) not null default 0 check (credit_limit >= 0),
  used                numeric(18,4) not null default 0 check (used >= 0),  -- captured, not yet settled
  held                numeric(18,4) not null default 0 check (held >= 0),
  status              text not null default 'active' check (status in ('active', 'frozen')),
  payment_terms_days  int not null default 30 check (payment_terms_days between 0 and 120),
  updated_by          uuid references public.user_profiles(id),
  updated_at          timestamptz not null default now()
);
-- used + held <= credit_limit is enforced when a hold is placed; a lowered limit blocks new holds only.
create trigger b2b_credit_accounts_updated_at before update on public.b2b_credit_accounts
  for each row execute function app.set_updated_at();

create type public.b2b_funds_kind as enum
  ('top_up', 'hold', 'capture', 'release', 'refund', 'adjustment', 'settlement', 'earnings_payout');

-- Every movement of partner funds, append-only. balance_after/held_after are the
-- projection after the movement (wallet: balance; credit: used).
create table public.b2b_funds_transactions (
  id                     uuid primary key default gen_random_uuid(),
  partner_id             uuid not null references public.b2b_partners(id),
  tenant_id              uuid not null references public.tenants(id),
  account                text not null check (account in ('wallet', 'credit')),
  kind                   public.b2b_funds_kind not null,
  amount                 numeric(18,4) not null check (amount <> 0),  -- signed only for adjustments
  currency               char(3) not null,
  balance_after          numeric(18,4) not null,
  held_after             numeric(18,4) not null,
  booking_id             uuid references public.bookings(id),
  payment_id             uuid references public.payments(id),
  ledger_transaction_id  uuid references public.ledger_transactions(id),
  reference              text,
  note                   text,
  created_by             uuid references public.user_profiles(id),
  created_at             timestamptz not null default now(),
  check (kind = 'adjustment' or amount > 0)
);
create index b2b_funds_transactions_partner on public.b2b_funds_transactions (partner_id, account, created_at desc);
create trigger b2b_funds_transactions_immutable before update or delete on public.b2b_funds_transactions
  for each row execute function app.prevent_mutation();

-- ------------------------------------------------------------------- earnings --
create table public.b2b_earnings (
  id                     uuid primary key default gen_random_uuid(),
  partner_id             uuid not null references public.b2b_partners(id),
  tenant_id              uuid not null references public.tenants(id),
  booking_id             uuid not null references public.bookings(id),
  kind                   text not null check (kind in ('commission', 'agency_markup')),
  currency               char(3) not null,
  amount                 numeric(18,4) not null check (amount > 0),
  status                 text not null default 'earned' check (status in ('earned', 'paid', 'reversed')),
  earned_at              timestamptz not null default now(),
  paid_at                timestamptz,
  payout_id              uuid references public.b2b_funds_transactions(id),
  reversed_at            timestamptz,
  -- A paid amount that is later reversed is clawed back from the next payout.
  clawback_payout_id     uuid references public.b2b_funds_transactions(id),
  unique (booking_id, kind)
);
create index b2b_earnings_partner on public.b2b_earnings (partner_id, status, earned_at desc);

-- ------------------------------------------------------------- reconciliation --
create table public.ledger_reconciliation_runs (
  id            uuid primary key default gen_random_uuid(),
  started_at    timestamptz not null default now(),
  finished_at   timestamptz,
  status        text not null default 'running' check (status in ('running', 'ok', 'mismatch', 'failed')),
  checks        int not null default 0,
  mismatches    jsonb not null default '[]'::jsonb,
  triggered_by  uuid references public.user_profiles(id)
);
create index ledger_reconciliation_runs_recent on public.ledger_reconciliation_runs (started_at desc);

-- ------------------------------------------------------------------------ RLS --
alter table public.b2b_pricing_profiles        enable row level security;
alter table public.b2b_wallets                 enable row level security;
alter table public.b2b_credit_accounts         enable row level security;
alter table public.b2b_funds_transactions      enable row level security;
alter table public.b2b_earnings                enable row level security;
alter table public.ledger_reconciliation_runs  enable row level security;

grant select on public.b2b_pricing_profiles, public.b2b_wallets, public.b2b_credit_accounts,
                public.b2b_funds_transactions, public.b2b_earnings, public.ledger_reconciliation_runs
  to authenticated;

create policy b2b_pricing_profiles_read on public.b2b_pricing_profiles for select to authenticated
  using ((select app.has_permission('pricing.read')));

-- Partner rules are visible to the partner's pricing readers, in addition to platform pricing readers.
create policy pricing_rules_partner_read on public.pricing_rules for select to authenticated
  using (partner_id is not null and app.has_permission('pricing.read', 'partner', partner_id));

create policy b2b_wallets_read on public.b2b_wallets for select to authenticated
  using ((select app.has_permission('wallet.read')) or app.has_permission('wallet.read', 'partner', partner_id));
create policy b2b_credit_accounts_read on public.b2b_credit_accounts for select to authenticated
  using ((select app.has_permission('credit.read')) or app.has_permission('credit.read', 'partner', partner_id));
create policy b2b_funds_transactions_read on public.b2b_funds_transactions for select to authenticated
  using (
    case account
      when 'wallet' then (select app.has_permission('wallet.read')) or app.has_permission('wallet.read', 'partner', partner_id)
      else (select app.has_permission('credit.read')) or app.has_permission('credit.read', 'partner', partner_id)
    end);
create policy b2b_earnings_read on public.b2b_earnings for select to authenticated
  using ((select app.has_permission('wallet.read')) or app.has_permission('wallet.read', 'partner', partner_id)
         or app.has_permission('pricing.read', 'partner', partner_id));
create policy ledger_reconciliation_runs_read on public.ledger_reconciliation_runs for select to authenticated
  using ((select app.has_permission('finance.reconcile')));

-- Ledger accounts owned by a partner are readable by that partner's finance readers.
create policy ledger_accounts_partner_read on public.ledger_accounts for select to authenticated
  using (owner_type = 'partner' and (app.has_permission('wallet.read', 'partner', owner_id)
                                     or app.has_permission('credit.read', 'partner', owner_id)));

-- Partner users now post ledger entries (top-ups, holds) from their own request. The deferred
-- balance check must count every entry of the transaction, not only those RLS lets the caller see.
alter function app.check_ledger_transaction_balanced() security definer;
