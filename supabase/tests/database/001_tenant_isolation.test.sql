-- Tenant isolation and access lockdown (blueprint §6.3, §14, §17).
-- Self-contained: creates its own fixtures and rolls back.
begin;
create extension if not exists pgtap with schema extensions;
select plan(18);

-- ---------------------------------------------------------------- fixtures --
insert into public.tenants (id, code, name, kind, status)
values ('aaaaaaaa-0000-0000-0000-00000000000a', 'brand-a', 'Brand A', 'white_label', 'active'),
       ('bbbbbbbb-0000-0000-0000-00000000000b', 'brand-b', 'Brand B', 'white_label', 'active');

create function pg_temp.mk_user(p_id uuid, p_tenant_code text) returns void language sql as $$
  insert into auth.users (id, aud, role, email, raw_user_meta_data, created_at, updated_at)
  values (p_id, 'authenticated', 'authenticated', p_id::text || '@test.local',
          coalesce(jsonb_build_object('tenant_code', p_tenant_code), '{}'::jsonb), now(), now());
$$;
-- Act as a signed-in user, with the claims the access-token hook would add.
create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
declare v_tenant uuid;
begin
  select tenant_id into v_tenant from public.user_profiles where id = p_id;
  perform set_config('request.jwt.claims',
    json_build_object('sub', p_id, 'role', 'authenticated', 'tenant_id', v_tenant)::text, true);
  set local role authenticated;
end $$;

select pg_temp.mk_user('a0000000-0000-0000-0000-000000000001', 'brand-a');  -- shopper A
select pg_temp.mk_user('a0000000-0000-0000-0000-000000000002', 'brand-a');  -- brand A admin
select pg_temp.mk_user('b0000000-0000-0000-0000-000000000001', 'brand-b');  -- shopper B
select pg_temp.mk_user('c0000000-0000-0000-0000-000000000001', null);       -- platform customer
select pg_temp.mk_user('d0000000-0000-0000-0000-000000000001', null);       -- platform staff
select pg_temp.mk_user('e0000000-0000-0000-0000-000000000001', 'no-such');  -- unknown tenant code

update public.user_profiles set actor_type = 'tenant_admin' where id = 'a0000000-0000-0000-0000-000000000002';
update public.user_profiles set actor_type = 'platform_staff' where id = 'd0000000-0000-0000-0000-000000000001';
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select 'a0000000-0000-0000-0000-000000000002', id, 'tenant', 'aaaaaaaa-0000-0000-0000-00000000000a'
  from public.roles where code = 'tenant_admin' and tenant_id is null;
insert into public.user_role_assignments (user_id, role_id, scope_type)
select 'd0000000-0000-0000-0000-000000000001', id, 'platform'
  from public.roles where code = 'super_admin' and tenant_id is null;
insert into public.audit_logs (tenant_id, action, resource_type) values
  ('aaaaaaaa-0000-0000-0000-00000000000a', 'test.a', 'test'),
  ('bbbbbbbb-0000-0000-0000-00000000000b', 'test.b', 'test');

-- ------------------------------------------------------- structural checks --
select is(
  (select count(*)::int from pg_tables where schemaname = 'public' and not rowsecurity),
  0, 'RLS is enabled on every public table');

select is(
  (select tenant_id from public.user_profiles where id = 'a0000000-0000-0000-0000-000000000001'),
  'aaaaaaaa-0000-0000-0000-00000000000a'::uuid, 'signup with tenant_code joins that tenant');
select is(
  (select tenant_id from public.user_profiles where id = 'e0000000-0000-0000-0000-000000000001'),
  app.platform_tenant_id(), 'unknown tenant_code falls back to platform tenant');
select is(
  (select actor_type::text from public.user_profiles where id = 'e0000000-0000-0000-0000-000000000001'),
  'customer', 'signup can never choose its own actor type');

select is(
  public.custom_access_token_hook(jsonb_build_object(
    'user_id', 'a0000000-0000-0000-0000-000000000001', 'claims', '{"role":"authenticated"}'::jsonb
  )) -> 'claims' ->> 'tenant_id',
  'aaaaaaaa-0000-0000-0000-00000000000a', 'access token hook adds tenant_id claim');

select throws_ok(
  $$ update public.audit_logs set action = 'tampered' $$,
  '42501', null, 'audit_logs cannot be updated, even by the owner role');

-- ------------------------------------------------------------- shopper A --
select pg_temp.act_as('a0000000-0000-0000-0000-000000000001');
select results_eq($$ select id from public.user_profiles $$,
  $$ values ('a0000000-0000-0000-0000-000000000001'::uuid) $$, 'shopper sees only own profile');
select results_eq($$ select code from public.tenants $$,
  $$ values ('brand-a') $$, 'shopper sees only own tenant');
select is((select count(*)::int from public.audit_logs), 0, 'shopper sees no audit logs');
select throws_ok($$ insert into public.tenants (code, name, kind) values ('evil', 'Evil', 'white_label') $$,
  '42501', null, 'authenticated users cannot write domain tables');
select throws_ok($$ select * from public.idempotency_keys $$,
  '42501', null, 'idempotency keys are backend-only');
select ok(not app.has_permission('users.read', 'tenant', 'aaaaaaaa-0000-0000-0000-00000000000a'),
  'shopper has no tenant permissions');
reset role;

-- ----------------------------------------------------------- brand A admin --
select pg_temp.act_as('a0000000-0000-0000-0000-000000000002');
select set_eq($$ select id from public.user_profiles $$,
  $$ values ('a0000000-0000-0000-0000-000000000001'::uuid), ('a0000000-0000-0000-0000-000000000002'::uuid) $$,
  'brand admin sees users of own brand only');
select results_eq($$ select action from public.audit_logs $$,
  $$ values ('test.a') $$, 'brand admin sees only own brand audit history');
select ok(not app.has_permission('users.read', 'tenant', 'bbbbbbbb-0000-0000-0000-00000000000b'),
  'brand admin has no rights over another brand');
reset role;

-- ------------------------------------------------------- platform customer --
select pg_temp.act_as('c0000000-0000-0000-0000-000000000001');
select results_eq($$ select code from public.tenants $$,
  $$ values ('platform') $$, 'platform customer sees only the platform tenant');
reset role;

-- ----------------------------------------------------------- platform staff --
select pg_temp.act_as('d0000000-0000-0000-0000-000000000001');
select ok((select count(*) from public.tenants where code in ('brand-a', 'brand-b', 'platform')) = 3,
  'super admin sees all tenants');
reset role;

-- ------------------------------------------------------------------- anon --
set local role anon;
select throws_ok($$ select * from public.tenants $$, '42501', null, 'anon cannot read tenants');
reset role;

select * from finish();
rollback;
