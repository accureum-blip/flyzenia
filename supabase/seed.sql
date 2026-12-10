-- =============================================================================
-- LOCAL DEVELOPMENT SEED ONLY. Never run against staging/production.
-- All dev users have the password:  Password123!
-- =============================================================================

-- Demo white-label brand
insert into public.tenants (id, code, name, kind, status, default_currency)
values ('00000000-0000-0000-0000-0000000000b1', 'demo-brand', 'Demo Travel Brand', 'white_label', 'active', 'EUR');

insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at) values
  ('00000000-0000-0000-0000-000000000001', 'localhost',      true, now()),
  ('00000000-0000-0000-0000-0000000000b1', 'demo.localhost', true, now());

-- Helper to create a confirmed email/password user.
create or replace function pg_temp.seed_user(p_id uuid, p_email text, p_name text, p_tenant_code text default null)
returns void language plpgsql as $$
begin
  insert into auth.users (
    instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
    raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
    confirmation_token, recovery_token, email_change_token_new, email_change
  ) values (
    '00000000-0000-0000-0000-000000000000', p_id, 'authenticated', 'authenticated', p_email,
    extensions.crypt('Password123!', extensions.gen_salt('bf')), now(),
    '{"provider":"email","providers":["email"]}',
    jsonb_build_object('full_name', p_name) || coalesce(jsonb_build_object('tenant_code', p_tenant_code), '{}'::jsonb),
    now(), now(), '', '', '', ''
  );
  insert into auth.identities (id, user_id, provider_id, identity_data, provider, last_sign_in_at, created_at, updated_at)
  values (gen_random_uuid(), p_id, p_id::text,
          jsonb_build_object('sub', p_id::text, 'email', p_email, 'email_verified', true),
          'email', now(), now(), now());
end $$;

select pg_temp.seed_user('10000000-0000-0000-0000-000000000001', 'admin@flyzenia.local',     'Platform Admin');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000002', 'ops@flyzenia.local',       'Ops Admin');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000003', 'customer@flyzenia.local',  'Direct Customer');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000004', 'brandadmin@demo.local',    'Brand Admin', 'demo-brand');
select pg_temp.seed_user('10000000-0000-0000-0000-000000000005', 'shopper@demo.local',       'Brand Shopper', 'demo-brand');

update public.user_profiles set actor_type = 'platform_staff'
 where id in ('10000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000002');
update public.user_profiles set actor_type = 'tenant_admin'
 where id = '10000000-0000-0000-0000-000000000004';

insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select '10000000-0000-0000-0000-000000000001'::uuid, id, 'platform'::public.scope_type, null::uuid from public.roles where code = 'super_admin' and tenant_id is null
union all
select '10000000-0000-0000-0000-000000000002'::uuid, id, 'platform'::public.scope_type, null::uuid from public.roles where code = 'operations_admin' and tenant_id is null
union all
select '10000000-0000-0000-0000-000000000004'::uuid, id, 'tenant'::public.scope_type, '00000000-0000-0000-0000-0000000000b1'::uuid from public.roles where code = 'tenant_admin' and tenant_id is null;
