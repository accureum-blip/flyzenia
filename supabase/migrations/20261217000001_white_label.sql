-- Phase 8 (migration 012/013 in the plan): white-label brands.
--
-- * A brand is a tenant of kind 'white_label' with its own storefront domains, theme, currencies and products.
--   Its customers, bookings, pricing rules and ledger are already tenant-scoped (Phases 1–7).
-- * Domains: a platform subdomain (<code>.<base domain>) is verified on creation. Custom domains are verified by
--   a DNS TXT record; only verified domains of active brands resolve or get a TLS certificate at the edge.
-- * Brands set their own markup and service fee on the white-label channel. The platform charges a subscription:
--   a monthly fee (prorated, nothing during a trial), a fee per ticketed booking beyond an allowance, and a
--   percentage of ticketed sales. Bills are issued monthly and posted to the platform ledger.

-- ------------------------------------------------------------------ tenants --
alter table public.tenants
  add column legal_name     text check (char_length(legal_name) <= 200),
  add column contact_email  extensions.citext,
  add column activated_at   timestamptz,
  add column status_reason  text check (char_length(status_reason) <= 500),
  add column created_by     uuid references public.user_profiles(id);

create table public.tenant_branding (
  tenant_id      uuid primary key references public.tenants(id) on delete cascade,
  display_name   text not null check (char_length(display_name) between 2 and 80),
  tagline        text check (char_length(tagline) <= 160),
  logo_path      text check (char_length(logo_path) <= 300),          -- object in the public 'branding' bucket
  primary_color  text not null default '#0369a1' check (primary_color ~ '^#[0-9a-f]{6}$'),
  accent_color   text not null default '#f59e0b' check (accent_color ~ '^#[0-9a-f]{6}$'),
  font           text not null default 'sans' check (font in ('sans', 'serif', 'rounded')),
  hero_heading   text check (char_length(hero_heading) <= 120),
  hero_text      text check (char_length(hero_text) <= 400),
  footer_text    text check (char_length(footer_text) <= 400),
  support_email  extensions.citext,
  support_phone  text check (char_length(support_phone) <= 40),
  terms_url      text check (terms_url ~ '^https?://' and char_length(terms_url) <= 300),
  privacy_url    text check (privacy_url ~ '^https?://' and char_length(privacy_url) <= 300),
  updated_at     timestamptz not null default now(),
  updated_by     uuid references public.user_profiles(id)
);
create trigger tenant_branding_updated_at before update on public.tenant_branding
  for each row execute function app.set_updated_at();

create table public.tenant_settings (
  tenant_id        uuid primary key references public.tenants(id) on delete cascade,
  currencies       text[] not null check (cardinality(currencies) between 1 and 10),   -- selling currencies
  products         text[] not null default array['flights'] check (products <@ array['flights', 'hotels']),
  customer_signup  boolean not null default true,
  updated_at       timestamptz not null default now(),
  updated_by       uuid references public.user_profiles(id)
);
create trigger tenant_settings_updated_at before update on public.tenant_settings
  for each row execute function app.set_updated_at();

-- ------------------------------------------------------------------ domains --
alter table public.tenant_domains
  add column kind                text not null default 'custom' check (kind in ('platform', 'custom')),
  add column status              text not null default 'pending' check (status in ('pending', 'verified', 'failed')),
  add column verification_token  text not null default replace(gen_random_uuid()::text, '-', ''),
  add column last_checked_at     timestamptz,
  add column check_attempts      int not null default 0,
  add column last_error          text check (char_length(last_error) <= 300),
  add column created_by          uuid references public.user_profiles(id);
update public.tenant_domains set status = 'verified', kind = 'platform' where verified_at is not null;
alter table public.tenant_domains
  add constraint tenant_domains_verified check ((status = 'verified') = (verified_at is not null)),
  add constraint tenant_domains_primary_verified check (not is_primary or status = 'verified'),
  add constraint tenant_domains_format check (domain ~ '^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$');
create index tenant_domains_pending on public.tenant_domains (last_checked_at) where status = 'pending';

-- --------------------------------------------------------------- subscription --
create table public.subscription_plans (
  id                 uuid primary key default gen_random_uuid(),
  code               text not null unique check (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name               text not null check (char_length(name) between 2 and 80),
  description        text check (char_length(description) <= 500),
  currency           char(3) not null check (currency ~ '^[A-Z]{3}$'),
  monthly_fee        numeric(18,2) not null check (monthly_fee >= 0),
  included_bookings  int not null default 0 check (included_bookings >= 0),
  booking_fee        numeric(18,2) not null default 0 check (booking_fee >= 0),   -- per ticketed booking beyond
  sales_percent      numeric(5,2) not null default 0 check (sales_percent between 0 and 20),
  max_custom_domains int not null default 3 check (max_custom_domains between 0 and 50),
  is_active          boolean not null default true,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);
create trigger subscription_plans_updated_at before update on public.subscription_plans
  for each row execute function app.set_updated_at();

-- A brand's subscription. Terms are copied from the plan, so later plan changes never alter what was agreed.
-- Changing plan ends the current row and starts a new one; at most one row is open per brand.
create table public.tenant_subscriptions (
  id                 uuid primary key default gen_random_uuid(),
  tenant_id          uuid not null references public.tenants(id) on delete cascade,
  plan_id            uuid not null references public.subscription_plans(id),
  currency           char(3) not null,
  monthly_fee        numeric(18,2) not null check (monthly_fee >= 0),
  included_bookings  int not null check (included_bookings >= 0),
  booking_fee        numeric(18,2) not null check (booking_fee >= 0),
  sales_percent      numeric(5,2) not null check (sales_percent between 0 and 20),
  max_custom_domains int not null,
  starts_on          date not null,
  trial_ends_on      date,                       -- last day of the free trial
  ends_on            date,                       -- last day in force; null while current
  created_by         uuid references public.user_profiles(id),
  created_at         timestamptz not null default now(),
  check (ends_on is null or ends_on >= starts_on - 1),
  check (trial_ends_on is null or trial_ends_on >= starts_on)
);
create unique index tenant_subscriptions_current on public.tenant_subscriptions (tenant_id) where ends_on is null;
create index tenant_subscriptions_tenant on public.tenant_subscriptions (tenant_id, starts_on);

create sequence public.tenant_bill_seq start 1001;
create table public.tenant_bills (
  id                 uuid primary key default gen_random_uuid(),
  bill_number        text not null unique default ('SUB-' || lpad(nextval('public.tenant_bill_seq')::text, 6, '0')),
  tenant_id          uuid not null references public.tenants(id),
  period_from        date not null,
  period_to          date not null,
  issue_date         date not null default (now() at time zone 'utc')::date,
  due_date           date not null,
  currency           char(3) not null,
  subscription_fee   numeric(18,2) not null check (subscription_fee >= 0),
  bookings           int not null check (bookings >= 0),            -- ticketed in the period
  billable_bookings  int not null check (billable_bookings between 0 and bookings),
  booking_fees       numeric(18,2) not null check (booking_fees >= 0),
  sales_volume       numeric(18,2) not null check (sales_volume >= 0),   -- in the bill currency
  sales_fees         numeric(18,2) not null check (sales_fees >= 0),
  total              numeric(18,2) not null,
  details            jsonb not null default '{}',                  -- proration per subscription, FX used
  status             text not null default 'open' check (status in ('open', 'paid')),
  paid_at            timestamptz,
  paid_reference     text check (char_length(paid_reference) <= 100),
  paid_by            uuid references public.user_profiles(id),
  ledger_transaction_id uuid references public.ledger_transactions(id),
  created_by         uuid references public.user_profiles(id),
  created_at         timestamptz not null default now(),
  unique (tenant_id, period_from),
  check (period_from <= period_to and due_date >= issue_date),
  check (total = subscription_fee + booking_fees + sales_fees),
  check ((status = 'paid') = (paid_at is not null))
);
create index tenant_bills_status on public.tenant_bills (status, due_date);

-- Bills are immutable except for recording payment once (open -> paid).
create or replace function app.tenant_bills_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'tenant_bills is append-only: DELETE is not allowed' using errcode = 'insufficient_privilege';
  end if;
  if old.status <> 'open' or new.status <> 'paid'
     or (to_jsonb(new) - array['status', 'paid_at', 'paid_reference', 'paid_by', 'ledger_transaction_id'])
        is distinct from (to_jsonb(old) - array['status', 'paid_at', 'paid_reference', 'paid_by', 'ledger_transaction_id']) then
    raise exception 'a bill can only be marked paid, once' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger tenant_bills_guard before update or delete on public.tenant_bills
  for each row execute function app.tenant_bills_guard();

-- Ledger: brands owe the platform (platform tenant's books), per brand.
alter table public.ledger_accounts drop constraint ledger_accounts_owner_type_check;
alter table public.ledger_accounts add constraint ledger_accounts_owner_type_check
  check (owner_type in ('platform', 'partner', 'customer', 'api_client', 'tenant'));

-- --------------------------------------------------------------- permissions --
insert into public.roles (code, name, scope_type, is_system) values ('tenant_staff', 'Brand Staff', 'tenant', true);
insert into public.role_permissions (role_id, permission_code)
select r.id, x.perm
from (values
    ('tenant_admin', 'pricing.manage'), ('tenant_admin', 'invoices.read'),
    ('tenant_staff', 'bookings.read'), ('tenant_staff', 'customers.read'), ('tenant_staff', 'reports.read'),
    ('b2b_manager', 'tenants.read'), ('b2b_manager', 'tenants.manage'),
    ('operations_admin', 'tenants.read'), ('finance_admin', 'tenants.read')
  ) as x(role_code, perm)
join public.roles r on r.code = x.role_code and r.tenant_id is null
on conflict do nothing;

-- ---------------------------------------------------------------------- RLS --
alter table public.tenant_branding enable row level security;
alter table public.tenant_settings enable row level security;
alter table public.subscription_plans enable row level security;
alter table public.tenant_subscriptions enable row level security;
alter table public.tenant_bills enable row level security;
grant select on public.tenant_branding, public.tenant_settings, public.subscription_plans,
                public.tenant_subscriptions, public.tenant_bills to authenticated;

create policy tenant_branding_read on public.tenant_branding for select to authenticated
  using ((select app.has_permission('tenants.read')) or app.has_permission('whitelabel.manage', 'tenant', tenant_id));
create policy tenant_settings_read on public.tenant_settings for select to authenticated
  using ((select app.has_permission('tenants.read')) or app.has_permission('whitelabel.manage', 'tenant', tenant_id));
create policy subscription_plans_read on public.subscription_plans for select to authenticated
  using ((select app.has_permission('tenants.read')));
create policy tenant_subscriptions_read on public.tenant_subscriptions for select to authenticated
  using ((select app.has_permission('tenants.read')) or app.has_permission('invoices.read', 'tenant', tenant_id));
create policy tenant_bills_read on public.tenant_bills for select to authenticated
  using ((select app.has_permission('tenants.read')) or (select app.has_permission('invoices.read'))
         or app.has_permission('invoices.read', 'tenant', tenant_id));

-- Logos are public (shown on storefronts); uploads go through the API with the secret key.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('branding', 'branding', true, 1048576, array['image/png', 'image/jpeg', 'image/webp'])
on conflict (id) do nothing;

-- Every existing tenant gets branding and settings.
insert into public.tenant_branding (tenant_id, display_name)
select id, name from public.tenants on conflict do nothing;
insert into public.tenant_settings (tenant_id, currencies)
select id, array[default_currency::text] from public.tenants on conflict do nothing;
