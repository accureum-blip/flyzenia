-- =============================================================================
-- 002 RBAC: permissions, roles, scoped role assignments, permission checks,
--     custom access token hook, and read policies for 001 tables.
--
-- A role assignment is scoped:
--   platform              -> applies everywhere (internal staff, §6.1)
--   tenant  <tenant_id>   -> a white-label brand
--   partner <partner_id>  -> a B2B partner (agency, corporate, wholesaler/reseller)
--   branch  <branch_id>   -> a partner branch
--   team    <team_id>     -> a partner team
-- Partner→branch→team inheritance is added to app.has_permission() when the
-- partner hierarchy tables are created.
-- =============================================================================

create type public.scope_type as enum ('platform', 'tenant', 'partner', 'branch', 'team');

create table public.permissions (
  code         text primary key check (code ~ '^[a-z_]+(\.[a-z_]+)+$'),
  category     text not null,
  description  text not null
);

create table public.roles (
  id           uuid primary key default gen_random_uuid(),
  code         text not null check (code ~ '^[a-z][a-z0-9_]*$'),
  name         text not null,
  description  text,
  -- The scope types this role may be assigned at.
  scope_type   public.scope_type not null,
  -- null = system role available everywhere; otherwise a tenant-defined role.
  tenant_id    uuid references public.tenants(id) on delete cascade,
  is_system    boolean not null default false,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create unique index roles_system_code on public.roles (code) where tenant_id is null;
create unique index roles_tenant_code on public.roles (tenant_id, code) where tenant_id is not null;
create trigger roles_updated_at before update on public.roles
  for each row execute function app.set_updated_at();

create table public.role_permissions (
  role_id          uuid not null references public.roles(id) on delete cascade,
  permission_code  text not null references public.permissions(code) on delete cascade,
  primary key (role_id, permission_code)
);

create table public.user_role_assignments (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references public.user_profiles(id) on delete cascade,
  role_id      uuid not null references public.roles(id) on delete restrict,
  scope_type   public.scope_type not null,
  scope_id     uuid,
  granted_by   uuid references public.user_profiles(id),
  granted_at   timestamptz not null default now(),
  expires_at   timestamptz,
  revoked_at   timestamptz,
  revoked_by   uuid references public.user_profiles(id),
  constraint scope_id_matches_type check ((scope_type = 'platform') = (scope_id is null))
);
create unique index user_role_assignments_active
  on public.user_role_assignments (user_id, role_id, scope_type, coalesce(scope_id, '00000000-0000-0000-0000-000000000000'::uuid))
  where revoked_at is null;
create index user_role_assignments_user on public.user_role_assignments (user_id) where revoked_at is null;
create index user_role_assignments_scope on public.user_role_assignments (scope_type, scope_id) where revoked_at is null;

-- Explicit extra visibility grants beyond a user's role scope (§6.3 "unless
-- explicitly granted broader access"), e.g. an agent allowed to see another branch.
create table public.resource_access_scopes (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references public.user_profiles(id) on delete cascade,
  resource_type  public.scope_type not null,
  resource_id    uuid not null,
  access_level   text not null check (access_level in ('read', 'write')),
  granted_by     uuid references public.user_profiles(id),
  granted_at     timestamptz not null default now(),
  revoked_at     timestamptz
);
create unique index resource_access_scopes_active
  on public.resource_access_scopes (user_id, resource_type, resource_id) where revoked_at is null;

-- -----------------------------------------------------------------------------
-- Permission checks. SECURITY DEFINER so they can read assignment tables
-- regardless of the caller's RLS; they only ever answer for auth.uid().
-- -----------------------------------------------------------------------------
create or replace function app.has_permission(
  p_permission text,
  p_scope_type public.scope_type default 'platform',
  p_scope_id   uuid default null
) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1
    from public.user_role_assignments a
    join public.role_permissions rp on rp.role_id = a.role_id
    join public.user_profiles u on u.id = a.user_id
    where a.user_id = auth.uid()
      and u.status = 'active'
      and a.revoked_at is null
      and (a.expires_at is null or a.expires_at > now())
      and rp.permission_code = p_permission
      and (
        a.scope_type = 'platform'
        or (a.scope_type = p_scope_type and a.scope_id = p_scope_id)
      )
  )
$$;

create or replace function app.is_platform_staff()
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.user_profiles
    where id = auth.uid() and actor_type = 'platform_staff' and status = 'active'
  )
$$;

-- Effective permissions of the current user, with the scopes they apply to.
create or replace function app.my_permissions()
returns table (permission_code text, scope_type public.scope_type, scope_id uuid)
language sql stable security definer set search_path = '' as $$
  select distinct rp.permission_code, a.scope_type, a.scope_id
  from public.user_role_assignments a
  join public.role_permissions rp on rp.role_id = a.role_id
  join public.user_profiles u on u.id = a.user_id
  where a.user_id = auth.uid()
    and u.status = 'active'
    and a.revoked_at is null
    and (a.expires_at is null or a.expires_at > now())
$$;

grant execute on function app.has_permission(text, public.scope_type, uuid) to authenticated, service_role;
grant execute on function app.is_platform_staff() to authenticated, service_role;
grant execute on function app.my_permissions() to authenticated, service_role;
grant execute on function app.jwt_tenant_id() to authenticated, service_role;
grant execute on function app.platform_tenant_id() to authenticated, service_role;

-- -----------------------------------------------------------------------------
-- Custom access token hook: adds tenant/actor/partner claims to the JWT.
-- -----------------------------------------------------------------------------
create or replace function public.custom_access_token_hook(event jsonb)
returns jsonb language plpgsql stable set search_path = '' as $$
declare
  v_claims  jsonb := event -> 'claims';
  v_profile record;
begin
  select tenant_id, actor_type, partner_id, status
    into v_profile
  from public.user_profiles
  where id = (event ->> 'user_id')::uuid;

  if found then
    v_claims := v_claims
      || jsonb_build_object(
           'tenant_id',     v_profile.tenant_id,
           'actor_type',    v_profile.actor_type,
           'partner_id',    v_profile.partner_id,
           'account_status', v_profile.status
         );
  end if;

  return jsonb_set(event, '{claims}', v_claims);
end $$;

grant usage on schema public to supabase_auth_admin;
grant execute on function public.custom_access_token_hook(jsonb) to supabase_auth_admin;
revoke execute on function public.custom_access_token_hook(jsonb) from authenticated, anon, public;
grant select on table public.user_profiles to supabase_auth_admin;
create policy auth_admin_reads_profiles on public.user_profiles
  as permissive for select to supabase_auth_admin using (true);

-- -----------------------------------------------------------------------------
-- RLS
-- -----------------------------------------------------------------------------
alter table public.permissions            enable row level security;
alter table public.roles                  enable row level security;
alter table public.role_permissions       enable row level security;
alter table public.user_role_assignments  enable row level security;
alter table public.resource_access_scopes enable row level security;

grant select on public.tenants, public.tenant_domains, public.user_profiles, public.audit_logs,
                public.permissions, public.roles, public.role_permissions,
                public.user_role_assignments, public.resource_access_scopes
  to authenticated;

create policy tenants_read on public.tenants for select to authenticated
  using (id = (select app.jwt_tenant_id()) or (select app.has_permission('tenants.read')));

create policy tenant_domains_read on public.tenant_domains for select to authenticated
  using (tenant_id = (select app.jwt_tenant_id()) or (select app.has_permission('tenants.read')));

create policy user_profiles_read on public.user_profiles for select to authenticated
  using (
    id = (select auth.uid())
    or (select app.has_permission('users.read'))
    or app.has_permission('users.read', 'tenant', tenant_id)
    or (partner_id is not null and app.has_permission('users.read', 'partner', partner_id))
  );

create policy audit_logs_read on public.audit_logs for select to authenticated
  using (
    (select app.has_permission('audit.read'))
    or (tenant_id is not null and app.has_permission('audit.read', 'tenant', tenant_id))
  );

create policy permissions_read on public.permissions for select to authenticated using (true);

create policy roles_read on public.roles for select to authenticated
  using (tenant_id is null or tenant_id = (select app.jwt_tenant_id()) or (select app.has_permission('roles.assign')));

create policy role_permissions_read on public.role_permissions for select to authenticated
  using (exists (select 1 from public.roles r where r.id = role_id));  -- inherits roles_read

create policy user_role_assignments_read on public.user_role_assignments for select to authenticated
  using (user_id = (select auth.uid()) or (select app.has_permission('users.read')));

create policy resource_access_scopes_read on public.resource_access_scopes for select to authenticated
  using (user_id = (select auth.uid()) or (select app.has_permission('users.read')));

-- -----------------------------------------------------------------------------
-- Reference data: permission catalogue and system roles (§6.1, §6.2).
-- This is required in every environment, so it lives in a migration, not seed.
-- -----------------------------------------------------------------------------
insert into public.permissions (code, category, description) values
  ('platform.settings_manage',  'system',     'Platform-wide configuration'),
  ('tenants.read',              'tenancy',    'View tenants / white-label brands'),
  ('tenants.manage',            'tenancy',    'Create and configure tenants'),
  ('whitelabel.manage',         'tenancy',    'Manage own brand: domains, branding, content'),
  ('users.read',                'users',      'View users in scope'),
  ('users.manage',              'users',      'Invite, edit, deactivate users in scope'),
  ('roles.assign',              'users',      'Assign and revoke roles in scope'),
  ('audit.read',                'audit',      'View audit history'),
  ('customers.read',            'customers',  'View customer and traveller profiles'),
  ('customers.manage',          'customers',  'Create and edit customer profiles'),
  ('search.execute',            'booking',    'Search inventory'),
  ('bookings.read',             'booking',    'View bookings in scope'),
  ('bookings.create',           'booking',    'Create quotes and bookings'),
  ('bookings.amend',            'booking',    'Amend bookings'),
  ('bookings.cancel',           'booking',    'Cancel bookings'),
  ('bookings.ticket',           'booking',    'Ticketing / voucher operations'),
  ('pricing.read',              'commercial', 'View pricing, markups, commissions'),
  ('pricing.manage',            'commercial', 'Change pricing, markups, commissions, negotiated rates'),
  ('payments.read',             'finance',    'View payments'),
  ('refunds.issue',             'finance',    'Issue refunds'),
  ('wallet.read',               'finance',    'View wallet balances and transactions'),
  ('wallet.manage',             'finance',    'Top-up / adjust wallets'),
  ('credit.read',               'finance',    'View credit accounts'),
  ('credit.manage',             'finance',    'Set credit limits, post credit adjustments'),
  ('invoices.read',             'finance',    'View invoices and statements'),
  ('invoices.manage',           'finance',    'Issue invoices and statements'),
  ('finance.reconcile',         'finance',    'Run and resolve reconciliation'),
  ('partners.read',             'b2b',        'View partner accounts'),
  ('partners.manage',           'b2b',        'Configure partner accounts and agreements'),
  ('partners.approve',          'b2b',        'Approve, suspend or activate partners'),
  ('organisation.manage',       'b2b',        'Manage branches, teams, hierarchy'),
  ('resellers.manage',          'b2b',        'Manage downstream resellers/customers'),
  ('corporate.policies_manage', 'corporate',  'Manage travel policies and approval rules'),
  ('corporate.approve',         'corporate',  'Approve or reject bookings'),
  ('corporate.book_self',       'corporate',  'Book own travel within policy'),
  ('providers.read',            'supply',     'View suppliers, routing and health'),
  ('providers.manage',          'supply',     'Configure suppliers, routing, credential references'),
  ('marketing.manage',          'marketing',  'Configure marketing/metasearch integrations'),
  ('api_clients.manage',        'api',        'Manage API clients, keys, plans'),
  ('support.read',              'support',    'View support cases'),
  ('support.manage',            'support',    'Handle and escalate support cases'),
  ('reports.read',              'reporting',  'View reports and analytics');

insert into public.roles (code, name, scope_type, is_system) values
  -- internal (§6.1)
  ('super_admin',              'Super Admin',              'platform', true),
  ('operations_admin',         'Operations Admin',         'platform', true),
  ('b2b_manager',              'B2B Manager',              'platform', true),
  ('finance_admin',            'Finance Admin',            'platform', true),
  ('supplier_manager',         'Supplier Manager',         'platform', true),
  ('marketing_admin',          'Marketing Admin',          'platform', true),
  ('support_agent',            'Support Agent',            'platform', true),
  ('reporting_analyst',        'Reporting Analyst',        'platform', true),
  ('compliance_audit',         'Compliance / Audit',       'platform', true),
  -- white-label (§4.5)
  ('tenant_admin',             'Brand Administrator',      'tenant',   true),
  -- partner & corporate (§6.2)
  ('partner_owner',            'Partner Owner',            'partner',  true),
  ('partner_admin',            'Partner Admin',            'partner',  true),
  ('branch_manager',           'Branch Manager',           'branch',   true),
  ('team_manager',             'Team Manager',             'team',     true),
  ('travel_agent',             'Travel Agent',             'partner',  true),
  ('corporate_travel_manager', 'Corporate Travel Manager', 'partner',  true),
  ('corporate_approver',       'Corporate Approver',       'partner',  true),
  ('corporate_traveller',      'Corporate Traveller',      'partner',  true),
  ('reseller_admin',           'Reseller Admin',           'partner',  true),
  ('reseller_agent',           'Reseller Agent',           'partner',  true),
  ('partner_finance_user',     'Partner Finance User',     'partner',  true);

insert into public.role_permissions (role_id, permission_code)
select r.id, p.code
from public.roles r
cross join public.permissions p
where r.tenant_id is null and r.code = 'super_admin';

insert into public.role_permissions (role_id, permission_code)
select r.id, x.perm
from (values
  ('operations_admin', array['bookings.read','bookings.amend','bookings.cancel','bookings.ticket','customers.read','search.execute','payments.read','support.read','support.manage','providers.read','reports.read']),
  ('b2b_manager',      array['partners.read','partners.manage','partners.approve','organisation.manage','resellers.manage','users.read','users.manage','roles.assign','pricing.read','pricing.manage','credit.read','wallet.read','reports.read']),
  ('finance_admin',    array['payments.read','refunds.issue','wallet.read','wallet.manage','credit.read','credit.manage','invoices.read','invoices.manage','finance.reconcile','bookings.read','partners.read','reports.read']),
  ('supplier_manager', array['providers.read','providers.manage','reports.read']),
  ('marketing_admin',  array['marketing.manage','reports.read']),
  ('support_agent',    array['support.read','support.manage','bookings.read','customers.read']),
  ('reporting_analyst',array['reports.read']),
  ('compliance_audit', array['audit.read','reports.read','bookings.read','users.read','partners.read']),
  ('tenant_admin',     array['whitelabel.manage','users.read','users.manage','roles.assign','customers.read','bookings.read','pricing.read','reports.read','audit.read']),
  ('partner_owner',    array['users.read','users.manage','roles.assign','organisation.manage','customers.read','customers.manage','search.execute','bookings.read','bookings.create','bookings.amend','bookings.cancel','pricing.read','pricing.manage','wallet.read','credit.read','invoices.read','reports.read','support.read','support.manage']),
  ('partner_admin',    array['users.read','users.manage','roles.assign','organisation.manage','customers.read','customers.manage','search.execute','bookings.read','bookings.create','bookings.amend','bookings.cancel','pricing.read','reports.read','support.read','support.manage']),
  ('branch_manager',   array['users.read','customers.read','customers.manage','search.execute','bookings.read','bookings.create','bookings.amend','bookings.cancel','reports.read']),
  ('team_manager',     array['users.read','customers.read','customers.manage','search.execute','bookings.read','bookings.create','bookings.amend','reports.read']),
  ('travel_agent',     array['customers.read','customers.manage','search.execute','bookings.read','bookings.create']),
  ('corporate_travel_manager', array['users.read','users.manage','corporate.policies_manage','corporate.approve','search.execute','bookings.read','bookings.create','bookings.cancel','invoices.read','reports.read']),
  ('corporate_approver',       array['corporate.approve','bookings.read']),
  ('corporate_traveller',      array['corporate.book_self','search.execute']),
  ('reseller_admin',   array['users.read','users.manage','roles.assign','resellers.manage','customers.read','customers.manage','search.execute','bookings.read','bookings.create','bookings.cancel','pricing.read','pricing.manage','wallet.read','credit.read','invoices.read','reports.read']),
  ('reseller_agent',   array['customers.read','customers.manage','search.execute','bookings.read','bookings.create']),
  ('partner_finance_user', array['wallet.read','credit.read','invoices.read','payments.read'])
) as x0(role_code, perms)
cross join lateral unnest(x0.perms) as x(perm)
join public.roles r on r.code = x0.role_code and r.tenant_id is null;
