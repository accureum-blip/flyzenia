-- B2B partners: lifecycle, hierarchy permissions, isolation (blueprint §5, §6.2, §8.1).
begin;
create extension if not exists pgtap with schema extensions;
select plan(24);

-- ---------------------------------------------------------------- fixtures --
create function pg_temp.mk_user(p_id uuid) returns void language sql as $$
  insert into auth.users (id, aud, role, email, raw_user_meta_data, created_at, updated_at)
  values (p_id, 'authenticated', 'authenticated', p_id::text || '@test.local', '{}'::jsonb, now(), now());
$$;
create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  perform set_config('request.jwt.claims',
    json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;
create function pg_temp.grant_role(p_user uuid, p_role text, p_scope public.scope_type, p_scope_id uuid)
returns void language sql as $$
  insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
  select p_user, id, p_scope, p_scope_id from public.roles where code = p_role and tenant_id is null;
$$;

insert into public.b2b_partners (id, partner_type, legal_name, country, created_via) values
  ('a1000000-0000-0000-0000-000000000000', 'agency', 'Agency A Ltd', 'GB', 'invitation'),
  ('b1000000-0000-0000-0000-000000000000', 'agency', 'Agency B Ltd', 'GB', 'invitation'),
  ('c1000000-0000-0000-0000-000000000000', 'wholesaler', 'Wholesale C', 'AE', 'application');
update public.b2b_partners set status = 'under_review' where id in ('a1000000-0000-0000-0000-000000000000', 'b1000000-0000-0000-0000-000000000000');
update public.b2b_partners set status = 'active' where id in ('a1000000-0000-0000-0000-000000000000', 'b1000000-0000-0000-0000-000000000000');

insert into public.b2b_organisations (id, partner_id, name) values
  ('a2000000-0000-0000-0000-000000000000', 'a1000000-0000-0000-0000-000000000000', 'Agency A');
insert into public.b2b_branches (id, organisation_id, partner_id, name) values
  ('a3000000-0000-0000-0000-000000000001', 'a2000000-0000-0000-0000-000000000000', 'a1000000-0000-0000-0000-000000000000', 'London'),
  ('a3000000-0000-0000-0000-000000000002', 'a2000000-0000-0000-0000-000000000000', 'a1000000-0000-0000-0000-000000000000', 'Leeds');
insert into public.b2b_teams (id, branch_id, partner_id, name) values
  ('a4000000-0000-0000-0000-000000000001', 'a3000000-0000-0000-0000-000000000001', 'a1000000-0000-0000-0000-000000000000', 'Leisure');

select pg_temp.mk_user('a0000000-0000-0000-0000-0000000000a1');  -- owner A
select pg_temp.mk_user('a0000000-0000-0000-0000-0000000000a2');  -- London branch manager
select pg_temp.mk_user('a0000000-0000-0000-0000-0000000000a3');  -- invited, not yet active
select pg_temp.mk_user('b0000000-0000-0000-0000-0000000000b1');  -- owner B
select pg_temp.mk_user('d0000000-0000-0000-0000-0000000000d1');  -- platform b2b manager

insert into public.b2b_partner_users (partner_id, user_id, status) values
  ('a1000000-0000-0000-0000-000000000000', 'a0000000-0000-0000-0000-0000000000a1', 'active'),
  ('a1000000-0000-0000-0000-000000000000', 'a0000000-0000-0000-0000-0000000000a2', 'active'),
  ('a1000000-0000-0000-0000-000000000000', 'a0000000-0000-0000-0000-0000000000a3', 'invited'),
  ('b1000000-0000-0000-0000-000000000000', 'b0000000-0000-0000-0000-0000000000b1', 'active');
update public.user_profiles set actor_type = 'partner_user', partner_id = 'a1000000-0000-0000-0000-000000000000'
  where id::text like 'a0000000%';
update public.user_profiles set actor_type = 'partner_user', partner_id = 'b1000000-0000-0000-0000-000000000000'
  where id = 'b0000000-0000-0000-0000-0000000000b1';
update public.user_profiles set actor_type = 'platform_staff' where id = 'd0000000-0000-0000-0000-0000000000d1';

select pg_temp.grant_role('a0000000-0000-0000-0000-0000000000a1', 'partner_owner', 'partner', 'a1000000-0000-0000-0000-000000000000');
select pg_temp.grant_role('a0000000-0000-0000-0000-0000000000a2', 'branch_manager', 'branch', 'a3000000-0000-0000-0000-000000000001');
select pg_temp.grant_role('a0000000-0000-0000-0000-0000000000a3', 'partner_admin', 'partner', 'a1000000-0000-0000-0000-000000000000');
select pg_temp.grant_role('b0000000-0000-0000-0000-0000000000b1', 'partner_owner', 'partner', 'b1000000-0000-0000-0000-000000000000');
select pg_temp.grant_role('d0000000-0000-0000-0000-0000000000d1', 'b2b_manager', 'platform', null);

-- ------------------------------------------------------- structural checks --
select matches((select partner_code from public.b2b_partners where id = 'a1000000-0000-0000-0000-000000000000'),
  '^AG\d+$', 'agency partner codes start with AG');
select matches((select partner_code from public.b2b_partners where id = 'c1000000-0000-0000-0000-000000000000'),
  '^WS\d+$', 'wholesaler partner codes start with WS');
select throws_ok($$ update public.b2b_partners set status = 'active' where id = 'c1000000-0000-0000-0000-000000000000' $$,
  '23514', null, 'a partner cannot skip review: applied -> active is refused');
select throws_ok($$ insert into public.b2b_teams (branch_id, partner_id, name)
                    values ('a3000000-0000-0000-0000-000000000001', 'b1000000-0000-0000-0000-000000000000', 'X') $$,
  '23514', null, 'a team cannot belong to another partner''s branch');
select throws_ok($$ insert into public.b2b_partner_settings (partner_id, teams_enabled) values ('c1000000-0000-0000-0000-000000000000', true) $$,
  '23514', null, 'teams need branches enabled');

insert into public.b2b_partner_relationships (parent_partner_id, child_partner_id, relationship_type)
values ('c1000000-0000-0000-0000-000000000000', 'a1000000-0000-0000-0000-000000000000', 'sub_agent');
select throws_ok($$ insert into public.b2b_partner_relationships (parent_partner_id, child_partner_id, relationship_type)
                    values ('a1000000-0000-0000-0000-000000000000', 'c1000000-0000-0000-0000-000000000000', 'sub_agent') $$,
  '23514', null, 'partner hierarchy refuses cycles');
select throws_ok($$ insert into public.b2b_partner_relationships (parent_partner_id, child_partner_id, relationship_type)
                    values ('b1000000-0000-0000-0000-000000000000', 'a1000000-0000-0000-0000-000000000000', 'sub_agent') $$,
  '23505', null, 'a partner has at most one parent');

-- --------------------------------------------------------------- owner A --
select pg_temp.act_as('a0000000-0000-0000-0000-0000000000a1');
select ok(app.has_permission('bookings.create', 'partner', 'a1000000-0000-0000-0000-000000000000'), 'owner has partner permission');
select ok(app.has_permission('bookings.create', 'branch', 'a3000000-0000-0000-0000-000000000002'), 'partner role covers branches');
select ok(app.has_permission('bookings.create', 'team', 'a4000000-0000-0000-0000-000000000001'), 'partner role covers teams');
select ok(not app.has_permission('bookings.create', 'partner', 'b1000000-0000-0000-0000-000000000000'), 'owner A has nothing on partner B');
select results_eq($$ select id from public.b2b_partners $$,
  $$ values ('a1000000-0000-0000-0000-000000000000'::uuid) $$, 'owner A sees only partner A');
select is((select count(*)::int from public.b2b_partner_profiles), 0, 'partners cannot read internal partner profiles');
reset role;

-- ----------------------------------------------------- branch manager A --
select pg_temp.act_as('a0000000-0000-0000-0000-0000000000a2');
select ok(app.has_permission('bookings.create', 'branch', 'a3000000-0000-0000-0000-000000000001'), 'branch manager has own branch');
select ok(app.has_permission('bookings.create', 'team', 'a4000000-0000-0000-0000-000000000001'), 'branch role covers its teams');
select ok(not app.has_permission('bookings.create', 'branch', 'a3000000-0000-0000-0000-000000000002'), 'branch manager has no sibling branch');
select ok(not app.has_permission('bookings.create', 'partner', 'a1000000-0000-0000-0000-000000000000'), 'branch role does not grant partner scope');
reset role;

-- ------------------------------------------------- invited (not active) --
select pg_temp.act_as('a0000000-0000-0000-0000-0000000000a3');
select ok(not app.has_permission('users.manage', 'partner', 'a1000000-0000-0000-0000-000000000000'), 'invited member has no permissions yet');
select is(app.my_partner_id(), 'a1000000-0000-0000-0000-000000000000'::uuid, 'invited member still knows their partner');
reset role;

-- ------------------------------------------------------- platform staff --
select pg_temp.act_as('d0000000-0000-0000-0000-0000000000d1');
select is((select count(*)::int from public.b2b_partners where id::text like '_1000000-%'), 3,
  'b2b manager sees every partner');
reset role;

-- ------------------------------------------------------------ suspension --
update public.b2b_partners set status = 'suspended' where id = 'a1000000-0000-0000-0000-000000000000';
select pg_temp.act_as('a0000000-0000-0000-0000-0000000000a1');
select ok(not app.has_permission('bookings.create', 'partner', 'a1000000-0000-0000-0000-000000000000'), 'suspending a partner removes its users'' permissions');
select is((select count(*)::int from app.my_permissions()), 0, 'my_permissions is empty while suspended');
select is((select count(*)::int from public.b2b_partners), 1, 'suspended members can still see their partner record');
reset role;

update public.b2b_partners set status = 'active' where id = 'a1000000-0000-0000-0000-000000000000';
update public.b2b_partner_users set status = 'deactivated' where user_id = 'a0000000-0000-0000-0000-0000000000a2';
select pg_temp.act_as('a0000000-0000-0000-0000-0000000000a2');
select ok(not app.has_permission('bookings.read', 'branch', 'a3000000-0000-0000-0000-000000000001'), 'deactivated member loses permissions');
reset role;

select * from finish();
rollback;
