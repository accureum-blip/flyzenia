-- =============================================================================
-- 008 B2B partners, organisation hierarchy, partner users, invitations,
--     verification documents (blueprint §4.2–4.4, §5, §6.2, §8.1, §9.1)
--
-- Partner lifecycle:  applied -> under_review -> active <-> suspended
--                     applied/under_review -> rejected ; any -> closed
-- Roles held at partner / branch / team scope only take effect while the
-- partner is active and the user's membership is active. A partner-scope role
-- covers the partner's branches and teams; a branch-scope role covers its teams.
-- =============================================================================

create type public.partner_type as enum ('agency', 'corporate', 'wholesaler');
create type public.partner_status as enum ('applied', 'under_review', 'active', 'suspended', 'rejected', 'closed');
create type public.membership_status as enum ('invited', 'active', 'deactivated');

create sequence public.partner_code_seq start 10001;

create table public.b2b_partners (
  id               uuid primary key default gen_random_uuid(),
  partner_code     text not null unique,
  partner_type     public.partner_type not null,
  legal_name       text not null check (length(legal_name) between 2 and 200),
  trading_name     text,
  status           public.partner_status not null default 'applied',
  tenant_id        uuid not null default app.platform_tenant_id() references public.tenants(id),
  currency         char(3) not null default 'USD' check (currency ~ '^[A-Z]{3}$'),
  country          char(2) not null check (country ~ '^[A-Z]{2}$'),
  created_via      text not null check (created_via in ('application', 'invitation')),
  status_reason    text,
  approved_at      timestamptz,
  approved_by      uuid references public.user_profiles(id),
  created_by       uuid references public.user_profiles(id),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index b2b_partners_status on public.b2b_partners (status, created_at desc);
create trigger b2b_partners_updated_at before update on public.b2b_partners
  for each row execute function app.set_updated_at();

create or replace function app.assign_partner_code()
returns trigger language plpgsql set search_path = '' as $$
begin
  if new.partner_code is null then
    new.partner_code := case new.partner_type when 'agency' then 'AG' when 'corporate' then 'CO' else 'WS' end
                        || nextval('public.partner_code_seq')::text;
  end if;
  return new;
end $$;
create trigger b2b_partners_code before insert on public.b2b_partners
  for each row execute function app.assign_partner_code();

create or replace function app.check_partner_status_transition()
returns trigger language plpgsql set search_path = '' as $$
begin
  if new.status is distinct from old.status and not (old.status, new.status) in (
    ('applied', 'under_review'), ('applied', 'rejected'), ('applied', 'closed'),
    ('under_review', 'active'), ('under_review', 'rejected'), ('under_review', 'closed'),
    ('active', 'suspended'), ('active', 'closed'),
    ('suspended', 'active'), ('suspended', 'closed')
  ) then
    raise exception 'invalid partner status transition % -> %', old.status, new.status using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger b2b_partners_status before update of status on public.b2b_partners
  for each row execute function app.check_partner_status_transition();

create table public.b2b_partner_profiles (
  partner_id            uuid primary key references public.b2b_partners(id) on delete cascade,
  contact_name          text not null,
  contact_email         extensions.citext not null,
  contact_phone         text,
  website               text,
  address               jsonb not null default '{}'::jsonb,   -- line1, line2, city, region, postal_code, country
  tax_id                text,
  registration_number   text,
  iata_number           text,
  agreement_reference   text,
  agreement_signed_at   date,
  risk_rating           text check (risk_rating in ('low', 'medium', 'high')),
  notes                 text,                                  -- internal; never shown to the partner
  updated_at            timestamptz not null default now()
);
create trigger b2b_partner_profiles_updated_at before update on public.b2b_partner_profiles
  for each row execute function app.set_updated_at();

create table public.b2b_partner_settings (
  partner_id           uuid primary key references public.b2b_partners(id) on delete cascade,
  branches_enabled     boolean not null default false,
  teams_enabled        boolean not null default false,
  hierarchy_enabled    boolean not null default false,       -- may have sub-agents / downstream partners
  allowed_products     text[] not null default array['flight'],
  payment_methods      text[] not null default array['customer_payment']
                        check (payment_methods <@ array['wallet', 'credit', 'customer_payment', 'invoice']),
  max_booking_amount   numeric(18,4),
  daily_booking_limit  int check (daily_booking_limit > 0),
  require_mfa          boolean not null default false,
  updated_by           uuid references public.user_profiles(id),
  updated_at           timestamptz not null default now(),
  check (not teams_enabled or branches_enabled)
);
create trigger b2b_partner_settings_updated_at before update on public.b2b_partner_settings
  for each row execute function app.set_updated_at();

create table public.b2b_organisations (
  id          uuid primary key default gen_random_uuid(),
  partner_id  uuid not null unique references public.b2b_partners(id) on delete cascade,
  name        text not null,
  settings    jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);

create table public.b2b_branches (
  id               uuid primary key default gen_random_uuid(),
  organisation_id  uuid not null references public.b2b_organisations(id) on delete cascade,
  partner_id       uuid not null references public.b2b_partners(id) on delete cascade,
  name             text not null,
  code             text,
  address          jsonb not null default '{}'::jsonb,
  status           public.record_status not null default 'active',
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  unique (partner_id, name)
);
create trigger b2b_branches_updated_at before update on public.b2b_branches
  for each row execute function app.set_updated_at();

create table public.b2b_teams (
  id          uuid primary key default gen_random_uuid(),
  branch_id   uuid not null references public.b2b_branches(id) on delete cascade,
  partner_id  uuid not null references public.b2b_partners(id) on delete cascade,
  name        text not null,
  status      public.record_status not null default 'active',
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (branch_id, name)
);
create trigger b2b_teams_updated_at before update on public.b2b_teams
  for each row execute function app.set_updated_at();

-- A team's partner must match its branch's partner.
create or replace function app.check_team_partner()
returns trigger language plpgsql set search_path = '' as $$
begin
  if not exists (select 1 from public.b2b_branches b where b.id = new.branch_id and b.partner_id = new.partner_id) then
    raise exception 'team partner must match its branch' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger b2b_teams_partner before insert or update on public.b2b_teams
  for each row execute function app.check_team_partner();

-- One partner per user.
create table public.b2b_partner_users (
  id            uuid primary key default gen_random_uuid(),
  partner_id    uuid not null references public.b2b_partners(id) on delete cascade,
  user_id       uuid not null unique references public.user_profiles(id) on delete cascade,
  job_title     text,
  status        public.membership_status not null default 'invited',
  invited_by    uuid references public.user_profiles(id),
  invited_at    timestamptz not null default now(),
  activated_at  timestamptz,
  deactivated_at timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);
create index b2b_partner_users_partner on public.b2b_partner_users (partner_id);
create trigger b2b_partner_users_updated_at before update on public.b2b_partner_users
  for each row execute function app.set_updated_at();

-- Home branch / team of a user (visibility); permissions come from role assignments.
create table public.b2b_user_assignments (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references public.b2b_partner_users(user_id) on delete cascade,
  branch_id   uuid references public.b2b_branches(id) on delete cascade,
  team_id     uuid references public.b2b_teams(id) on delete cascade,
  created_at  timestamptz not null default now(),
  check (branch_id is not null or team_id is not null),
  unique (user_id, branch_id, team_id)
);

create table public.b2b_partner_invitations (
  id           uuid primary key default gen_random_uuid(),
  partner_id   uuid not null references public.b2b_partners(id) on delete cascade,
  user_id      uuid not null references public.user_profiles(id) on delete cascade,
  email        extensions.citext not null,
  role_code    text not null,
  scope_type   public.scope_type not null check (scope_type in ('partner', 'branch', 'team')),
  scope_id     uuid not null,
  status       text not null default 'pending' check (status in ('pending', 'accepted', 'revoked')),
  invited_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  accepted_at  timestamptz
);
create index b2b_partner_invitations_partner on public.b2b_partner_invitations (partner_id, created_at desc);

create table public.b2b_partner_relationships (
  id                 uuid primary key default gen_random_uuid(),
  parent_partner_id  uuid not null references public.b2b_partners(id) on delete cascade,
  child_partner_id   uuid not null unique references public.b2b_partners(id) on delete cascade,  -- single parent
  relationship_type  text not null check (relationship_type in ('sub_agent', 'sub_reseller', 'corporate_client')),
  status             public.record_status not null default 'active',
  created_by         uuid references public.user_profiles(id),
  created_at         timestamptz not null default now(),
  check (parent_partner_id <> child_partner_id)
);

-- No cycles in the partner hierarchy.
create or replace function app.check_partner_relationship_cycle()
returns trigger language plpgsql set search_path = '' as $$
begin
  if exists (
    with recursive ancestors(id) as (
      select new.parent_partner_id
      union
      select r.parent_partner_id from public.b2b_partner_relationships r join ancestors a on r.child_partner_id = a.id
    )
    select 1 from ancestors where id = new.child_partner_id
  ) then
    raise exception 'partner relationship would create a cycle' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger b2b_partner_relationships_cycle before insert or update on public.b2b_partner_relationships
  for each row execute function app.check_partner_relationship_cycle();

create type public.document_review_status as enum ('pending', 'approved', 'rejected');

create table public.partner_documents (
  id            uuid primary key default gen_random_uuid(),
  partner_id    uuid not null references public.b2b_partners(id) on delete cascade,
  doc_type      text not null check (doc_type in ('business_registration', 'tax_certificate', 'iata_certificate',
                                                  'agreement', 'id_proof', 'other')),
  storage_path  text not null unique,
  file_name     text not null,
  content_type  text not null,
  size_bytes    int not null check (size_bytes > 0),
  status        public.document_review_status not null default 'pending',
  review_note   text,
  reviewed_by   uuid references public.user_profiles(id),
  reviewed_at   timestamptz,
  uploaded_by   uuid references public.user_profiles(id),
  created_at    timestamptz not null default now()
);
create index partner_documents_partner on public.partner_documents (partner_id, created_at desc);

-- Foreign keys deferred from earlier migrations.
alter table public.user_profiles add constraint user_profiles_partner_fk
  foreign key (partner_id) references public.b2b_partners(id);
alter table public.customers add constraint customers_owner_partner_fk
  foreign key (owner_partner_id) references public.b2b_partners(id);
alter table public.bookings
  add constraint bookings_partner_fk foreign key (partner_id) references public.b2b_partners(id),
  add constraint bookings_parent_partner_fk foreign key (parent_partner_id) references public.b2b_partners(id),
  add constraint bookings_organisation_fk foreign key (organisation_id) references public.b2b_organisations(id),
  add constraint bookings_branch_fk foreign key (branch_id) references public.b2b_branches(id);

-- Private bucket for verification documents. Only the backend (service role) touches it.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('partner-documents', 'partner-documents', false, 10485760,
        array['application/pdf', 'image/png', 'image/jpeg'])
on conflict (id) do nothing;

-- -----------------------------------------------------------------------------
-- Permission checks with hierarchy and partner status
-- -----------------------------------------------------------------------------
-- The partner that owns a partner/branch/team scope (null for other scopes).
create or replace function app.scope_partner(p_scope_type public.scope_type, p_scope_id uuid)
returns uuid language sql stable security definer set search_path = '' as $$
  select case p_scope_type
    when 'partner' then p_scope_id
    when 'branch'  then (select partner_id from public.b2b_branches where id = p_scope_id)
    when 'team'    then (select partner_id from public.b2b_teams where id = p_scope_id)
  end
$$;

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
      -- partner-side roles only count while the partner and the membership are active
      and (a.scope_type not in ('partner', 'branch', 'team') or exists (
             select 1 from public.b2b_partners p
             join public.b2b_partner_users m on m.partner_id = p.id and m.user_id = a.user_id
             where p.id = app.scope_partner(a.scope_type, a.scope_id)
               and p.status = 'active' and m.status = 'active'))
      and (
        a.scope_type = 'platform'
        or (a.scope_type = p_scope_type and a.scope_id = p_scope_id)
        -- partner role covers its branches and teams
        or (a.scope_type = 'partner' and p_scope_type in ('branch', 'team')
            and a.scope_id = app.scope_partner(p_scope_type, p_scope_id))
        -- branch role covers its teams
        or (a.scope_type = 'branch' and p_scope_type = 'team'
            and a.scope_id = (select t.branch_id from public.b2b_teams t where t.id = p_scope_id))
      )
  )
$$;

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
    and (a.scope_type not in ('partner', 'branch', 'team') or exists (
           select 1 from public.b2b_partners p
           join public.b2b_partner_users m on m.partner_id = p.id and m.user_id = a.user_id
           where p.id = app.scope_partner(a.scope_type, a.scope_id)
             and p.status = 'active' and m.status = 'active'))
$$;

-- The caller's partner membership (any status), for onboarding screens.
create or replace function app.my_partner_id()
returns uuid language sql stable security definer set search_path = '' as $$
  select partner_id from public.b2b_partner_users where user_id = auth.uid() and status <> 'deactivated'
$$;

grant execute on function app.scope_partner(public.scope_type, uuid) to authenticated, service_role;
grant execute on function app.my_partner_id() to authenticated, service_role;

-- Partner owners also manage corporate policies and downstream resellers for their own
-- partner; which modules apply is decided by partner type and settings, not by role.
insert into public.role_permissions (role_id, permission_code)
select r.id, p.code from public.roles r
cross join (values ('corporate.policies_manage'), ('corporate.approve'), ('resellers.manage')) as p(code)
where r.code = 'partner_owner' and r.tenant_id is null
on conflict do nothing;

-- -----------------------------------------------------------------------------
-- RLS
-- -----------------------------------------------------------------------------
alter table public.b2b_partners              enable row level security;
alter table public.b2b_partner_profiles      enable row level security;
alter table public.b2b_partner_settings      enable row level security;
alter table public.b2b_organisations         enable row level security;
alter table public.b2b_branches              enable row level security;
alter table public.b2b_teams                 enable row level security;
alter table public.b2b_partner_users         enable row level security;
alter table public.b2b_user_assignments      enable row level security;
alter table public.b2b_partner_invitations   enable row level security;
alter table public.b2b_partner_relationships enable row level security;
alter table public.partner_documents         enable row level security;

grant select on public.b2b_partners, public.b2b_partner_profiles, public.b2b_partner_settings,
                public.b2b_organisations, public.b2b_branches, public.b2b_teams, public.b2b_partner_users,
                public.b2b_user_assignments, public.b2b_partner_invitations, public.b2b_partner_relationships,
                public.partner_documents
  to authenticated;

-- Staff with partners.read see every partner; members see their own partner (even while onboarding).
create or replace function app.can_see_partner(p_partner uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select app.has_permission('partners.read') or p_partner = app.my_partner_id()
$$;
grant execute on function app.can_see_partner(uuid) to authenticated;

create policy b2b_partners_read on public.b2b_partners for select to authenticated
  using (app.can_see_partner(id));
create policy b2b_partner_settings_read on public.b2b_partner_settings for select to authenticated
  using (app.can_see_partner(partner_id));
create policy b2b_organisations_read on public.b2b_organisations for select to authenticated
  using (app.can_see_partner(partner_id));
create policy b2b_branches_read on public.b2b_branches for select to authenticated
  using (app.can_see_partner(partner_id));
create policy b2b_teams_read on public.b2b_teams for select to authenticated
  using (app.can_see_partner(partner_id));
create policy b2b_partner_relationships_read on public.b2b_partner_relationships for select to authenticated
  using (app.can_see_partner(parent_partner_id) or app.can_see_partner(child_partner_id));
create policy partner_documents_read on public.partner_documents for select to authenticated
  using (app.can_see_partner(partner_id));
-- Profiles carry internal notes and risk rating: staff only. Partners read their profile through the API.
create policy b2b_partner_profiles_read on public.b2b_partner_profiles for select to authenticated
  using ((select app.has_permission('partners.read')));
-- Member lists: staff, or users.read inside the partner.
create policy b2b_partner_users_read on public.b2b_partner_users for select to authenticated
  using ((select app.has_permission('partners.read')) or app.has_permission('users.read', 'partner', partner_id)
         or user_id = (select auth.uid()));
create policy b2b_user_assignments_read on public.b2b_user_assignments for select to authenticated
  using (exists (select 1 from public.b2b_partner_users m where m.user_id = b2b_user_assignments.user_id));
create policy b2b_partner_invitations_read on public.b2b_partner_invitations for select to authenticated
  using ((select app.has_permission('partners.read')) or app.has_permission('users.manage', 'partner', partner_id));

-- Branch managers see their branch's bookings (partner-scope roles already do).
create or replace function app.can_read_booking(p_booking public.bookings)
returns boolean language sql stable security definer set search_path = '' as $$
  select p_booking.booked_by_user_id = auth.uid()
      or exists (select 1 from public.customers c where c.id = p_booking.customer_id and c.user_id = auth.uid())
      or app.has_permission('bookings.read')
      or app.has_permission('bookings.read', 'tenant', p_booking.tenant_id)
      or (p_booking.partner_id is not null and app.has_permission('bookings.read', 'partner', p_booking.partner_id))
      or (p_booking.branch_id is not null and app.has_permission('bookings.read', 'branch', p_booking.branch_id))
$$;
