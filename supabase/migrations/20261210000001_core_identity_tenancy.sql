-- =============================================================================
-- 001 Core identity & tenancy
-- Tenants (platform + white-label brands), domains, user profiles, audit log.
--
-- Access model
--   * Frontends never write domain tables. All writes go through the FastAPI
--     backend, which checks permissions in the service layer and runs writes
--     in a privileged context.
--   * RLS governs reads for the `authenticated` role (defence in depth, and the
--     backend runs user-scoped reads as `authenticated` with the caller's JWT).
--   * `anon` gets nothing. The Supabase Data API therefore exposes no data
--     except what RLS allows a signed-in user to read.
-- =============================================================================

create extension if not exists citext with schema extensions;

-- Private schema for helper functions (not exposed through the Data API).
create schema if not exists app;
revoke all on schema app from public, anon;
grant usage on schema app to authenticated, service_role;

-- Lock down defaults: new tables/functions in public are not granted to API roles
-- automatically. Each migration grants exactly what it needs.
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke execute on functions from anon, authenticated, public;
alter default privileges in schema app revoke execute on functions from anon, authenticated, public;

-- -----------------------------------------------------------------------------
-- Enums
-- -----------------------------------------------------------------------------
create type public.tenant_kind as enum ('platform', 'white_label');
create type public.record_status as enum ('pending', 'active', 'suspended', 'closed');
create type public.actor_type as enum (
  'platform_staff',   -- internal roles (§6.1)
  'customer',         -- B2C / white-label end customers
  'partner_user',     -- agency / wholesaler / reseller users (§6.2)
  'corporate_user',   -- corporate travellers, approvers, travel managers
  'tenant_admin'      -- white-label brand administrators
);
create type public.sales_channel as enum ('b2c', 'b2b', 'white_label', 'api');

-- -----------------------------------------------------------------------------
-- Generic triggers
-- -----------------------------------------------------------------------------
create or replace function app.set_updated_at()
returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

create or replace function app.prevent_mutation()
returns trigger language plpgsql set search_path = '' as $$
begin
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op
    using errcode = 'insufficient_privilege';
end $$;

-- -----------------------------------------------------------------------------
-- Tenants
-- The platform tenant owns direct B2C and all B2B/corporate/API business.
-- Each white-label brand is its own tenant.
-- -----------------------------------------------------------------------------
create table public.tenants (
  id                uuid primary key default gen_random_uuid(),
  code              text not null unique check (code ~ '^[a-z0-9][a-z0-9-]{1,62}$'),
  name              text not null,
  kind              public.tenant_kind not null,
  status            public.record_status not null default 'pending',
  default_currency  char(3) not null default 'USD' check (default_currency ~ '^[A-Z]{3}$'),
  default_locale    text not null default 'en',
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
-- Exactly one platform tenant.
create unique index tenants_single_platform on public.tenants ((kind)) where kind = 'platform';
create trigger tenants_updated_at before update on public.tenants
  for each row execute function app.set_updated_at();

create table public.tenant_domains (
  id           uuid primary key default gen_random_uuid(),
  tenant_id    uuid not null references public.tenants(id) on delete cascade,
  domain       extensions.citext not null unique,
  is_primary   boolean not null default false,
  verified_at  timestamptz,
  created_at   timestamptz not null default now()
);
create index tenant_domains_tenant on public.tenant_domains (tenant_id);
create unique index tenant_domains_one_primary on public.tenant_domains (tenant_id) where is_primary;

-- Fixed id so config/tests can refer to it.
insert into public.tenants (id, code, name, kind, status)
values ('00000000-0000-0000-0000-000000000001', 'platform', 'Flyzenia', 'platform', 'active');

create or replace function app.platform_tenant_id()
returns uuid language sql immutable set search_path = '' as $$
  select '00000000-0000-0000-0000-000000000001'::uuid
$$;

-- -----------------------------------------------------------------------------
-- User profiles (1:1 with auth.users)
-- -----------------------------------------------------------------------------
create table public.user_profiles (
  id          uuid primary key references auth.users(id) on delete cascade,
  tenant_id   uuid not null references public.tenants(id),
  actor_type  public.actor_type not null default 'customer',
  email       extensions.citext,
  full_name   text,
  phone       text,
  status      public.record_status not null default 'active',
  -- Set when the user belongs to a B2B partner (FK added with the partner tables).
  partner_id  uuid,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index user_profiles_tenant on public.user_profiles (tenant_id);
create index user_profiles_partner on public.user_profiles (partner_id) where partner_id is not null;
create trigger user_profiles_updated_at before update on public.user_profiles
  for each row execute function app.set_updated_at();

-- New sign-ups always become customers. A storefront may pass `tenant_code` in
-- signup metadata to register the customer with an active white-label brand;
-- anything else falls back to the platform tenant. Staff/partner/corporate
-- actor types are only ever set by the backend.
create or replace function app.handle_new_auth_user()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  v_tenant uuid;
begin
  select t.id into v_tenant
  from public.tenants t
  where t.code = new.raw_user_meta_data ->> 'tenant_code'
    and t.status = 'active';

  insert into public.user_profiles (id, tenant_id, actor_type, email, full_name)
  values (
    new.id,
    coalesce(v_tenant, app.platform_tenant_id()),
    'customer',
    new.email,
    nullif(new.raw_user_meta_data ->> 'full_name', '')
  );
  return new;
end $$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function app.handle_new_auth_user();

-- -----------------------------------------------------------------------------
-- JWT claim helpers
-- -----------------------------------------------------------------------------
create or replace function app.jwt_tenant_id()
returns uuid language sql stable set search_path = '' as $$
  select nullif(auth.jwt() ->> 'tenant_id', '')::uuid
$$;

-- -----------------------------------------------------------------------------
-- Audit log (append-only). Written by the backend; readable with audit.read.
-- -----------------------------------------------------------------------------
create table public.audit_logs (
  id               bigint generated always as identity primary key,
  occurred_at      timestamptz not null default now(),
  tenant_id        uuid references public.tenants(id),
  actor_user_id    uuid,
  actor_type       text,          -- actor_type value, 'api_client' or 'system'
  actor_api_client_id uuid,
  action           text not null, -- e.g. 'role.assigned', 'booking.cancelled'
  resource_type    text not null,
  resource_id      text,
  correlation_id   text,
  ip_address       inet,
  user_agent       text,
  before_data      jsonb,         -- redacted by the backend before insert
  after_data       jsonb,
  metadata         jsonb not null default '{}'::jsonb
);
create index audit_logs_resource on public.audit_logs (resource_type, resource_id);
create index audit_logs_actor on public.audit_logs (actor_user_id, occurred_at desc);
create index audit_logs_tenant_time on public.audit_logs (tenant_id, occurred_at desc);
create index audit_logs_correlation on public.audit_logs (correlation_id);
create trigger audit_logs_immutable before update or delete on public.audit_logs
  for each row execute function app.prevent_mutation();

-- RLS is enabled here; read policies are created in the RBAC migration, once
-- app.has_permission() exists. With RLS on and no policy, nothing is visible.
alter table public.tenants        enable row level security;
alter table public.tenant_domains enable row level security;
alter table public.user_profiles  enable row level security;
alter table public.audit_logs     enable row level security;
