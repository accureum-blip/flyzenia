-- =============================================================================
-- 004 Customers & travellers
-- A customer is whoever a booking is made for. B2C customers are linked to
-- their own login (user_id); partner-managed customers (Phase 3) are owned by
-- a partner and usually have no login.
-- Passport/ID numbers are encrypted by the backend (application-level key)
-- before they reach the database; only ciphertext and the last 4 characters
-- are stored.
-- =============================================================================

create table public.customers (
  id                uuid primary key default gen_random_uuid(),
  tenant_id         uuid not null references public.tenants(id),
  user_id           uuid references public.user_profiles(id) on delete set null,
  owner_partner_id  uuid,            -- FK added with partner tables (Phase 2)
  full_name         text not null,
  email             extensions.citext,
  phone             text,
  status            public.record_status not null default 'active',
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
-- One self-service customer record per login and tenant.
create unique index customers_user_tenant on public.customers (tenant_id, user_id) where user_id is not null;
create index customers_partner on public.customers (owner_partner_id) where owner_partner_id is not null;
create trigger customers_updated_at before update on public.customers
  for each row execute function app.set_updated_at();

create type public.traveller_type as enum ('adult', 'child', 'infant');
create type public.gender as enum ('female', 'male', 'unspecified');

-- Saved travellers on a customer profile (reused when booking).
create table public.travellers (
  id                     uuid primary key default gen_random_uuid(),
  customer_id            uuid not null references public.customers(id) on delete cascade,
  title                  text,
  given_name             text not null,
  family_name            text not null,
  date_of_birth          date,
  gender                 public.gender not null default 'unspecified',
  nationality            char(2),
  document_type          text check (document_type in ('passport', 'national_id')),
  document_number_enc    text,           -- ciphertext from the backend
  document_number_last4  text,
  document_expiry        date,
  document_country       char(2),
  created_at             timestamptz not null default now(),
  updated_at             timestamptz not null default now()
);
create index travellers_customer on public.travellers (customer_id);
create trigger travellers_updated_at before update on public.travellers
  for each row execute function app.set_updated_at();

alter table public.customers  enable row level security;
alter table public.travellers enable row level security;
grant select on public.customers, public.travellers to authenticated;

-- A customer record is visible to its own login, to staff with customers.read,
-- and to a brand admin with customers.read on that tenant.
create or replace function app.can_read_customer(p_customer public.customers)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_customer.user_id = auth.uid()
      or app.has_permission('customers.read')
      or app.has_permission('customers.read', 'tenant', p_customer.tenant_id)
      or (p_customer.owner_partner_id is not null
          and app.has_permission('customers.read', 'partner', p_customer.owner_partner_id))
$$;
grant execute on function app.can_read_customer(public.customers) to authenticated;

create policy customers_read on public.customers for select to authenticated
  using (app.can_read_customer(customers));

create policy travellers_read on public.travellers for select to authenticated
  using (exists (select 1 from public.customers c where c.id = customer_id));  -- inherits customers_read
