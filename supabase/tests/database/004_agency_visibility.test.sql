-- B2B booking and quote visibility inside a partner (blueprint §9.2). Uses the Skyline seed:
-- London HQ branch, Leisure team; owner, branch manager and agent.
begin;
create extension if not exists pgtap with schema extensions;
select plan(12);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- Fixtures: a second branch with its own agent, a customer, and one booking + quote per agent.
insert into public.b2b_branches (id, organisation_id, partner_id, name)
values ('30000000-0000-0000-0000-0000000000b2', '30000000-0000-0000-0000-0000000000a1',
        '30000000-0000-0000-0000-000000000001', 'Leeds');
insert into auth.users (id, aud, role, email, raw_user_meta_data, created_at, updated_at)
values ('40000000-0000-0000-0000-000000000001', 'authenticated', 'authenticated', 'leeds@test.local', '{}', now(), now());
update public.user_profiles set actor_type = 'partner_user', partner_id = '30000000-0000-0000-0000-000000000001'
 where id = '40000000-0000-0000-0000-000000000001';
insert into public.b2b_partner_users (partner_id, user_id, status)
values ('30000000-0000-0000-0000-000000000001', '40000000-0000-0000-0000-000000000001', 'active');
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select '40000000-0000-0000-0000-000000000001', id, 'partner', '30000000-0000-0000-0000-000000000001'
  from public.roles where code = 'travel_agent' and tenant_id is null;

insert into public.customers (id, tenant_id, owner_partner_id, full_name)
values ('40000000-0000-0000-0000-0000000000c1', app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001', 'Acme');

insert into public.bookings (id, tenant_id, sales_channel, customer_id, booked_by_user_id, partner_id, branch_id, team_id,
                             provider_id, provider_code, supplier_offer_ref, currency, total_amount, contact_email,
                             offer_expires_at) values
  ('40000000-0000-0000-0000-0000000000a1', app.platform_tenant_id(), 'b2b', '40000000-0000-0000-0000-0000000000c1',
   '10000000-0000-0000-0000-000000000008', '30000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-0000000000c1',
   '20000000-0000-0000-0000-000000000001', 'mock', 'x', 'GBP', 100, 'a@x.test', now() + interval '1 hour'),
  ('40000000-0000-0000-0000-0000000000a2', app.platform_tenant_id(), 'b2b', '40000000-0000-0000-0000-0000000000c1',
   '40000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-0000000000b2', null,
   '20000000-0000-0000-0000-000000000001', 'mock', 'y', 'GBP', 200, 'b@x.test', now() + interval '1 hour');

insert into public.quotes (id, tenant_id, partner_id, branch_id, team_id, customer_id, created_by_user_id, search_criteria,
                           offer, match_key, provider_code, currency, total_amount, valid_until) values
  ('40000000-0000-0000-0000-0000000000f1', app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-0000000000c1',
   '40000000-0000-0000-0000-0000000000c1', '10000000-0000-0000-0000-000000000008', '{}', '{}', 'k', 'mock', 'GBP', 100,
   now() + interval '1 day'),
  ('40000000-0000-0000-0000-0000000000f2', app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001',
   '30000000-0000-0000-0000-0000000000b2', null,
   '40000000-0000-0000-0000-0000000000c1', '40000000-0000-0000-0000-000000000001', '{}', '{}', 'k', 'mock', 'GBP', 200,
   now() + interval '1 day');

select matches((select reference from public.quotes where id = '40000000-0000-0000-0000-0000000000f1'),
  '^QT[A-Z2-9]{6}$', 'quotes get a QT reference');

-- Agent (London, Leisure team): own only
select pg_temp.act_as('10000000-0000-0000-0000-000000000008');
select results_eq($$ select id from public.bookings where id::text like '40000000-%' $$,
  $$ values ('40000000-0000-0000-0000-0000000000a1'::uuid) $$, 'agent sees only own bookings');
select results_eq($$ select id from public.quotes where id::text like '40000000-%' $$,
  $$ values ('40000000-0000-0000-0000-0000000000f1'::uuid) $$, 'agent sees only own quotes');
select ok(not app.has_permission('bookings.read', 'partner', '30000000-0000-0000-0000-000000000001'),
  'agents no longer hold bookings.read');
select is((select count(*)::int from public.customers where id::text like '40000000-%'),
  1, 'agent sees the partner''s customers');
reset role;

-- Leeds agent: own only
select pg_temp.act_as('40000000-0000-0000-0000-000000000001');
select results_eq($$ select id from public.bookings where id::text like '40000000-%' $$,
  $$ values ('40000000-0000-0000-0000-0000000000a2'::uuid) $$, 'other agent sees only theirs');
reset role;

-- London branch manager: London branch (incl. its team), not Leeds
select pg_temp.act_as('10000000-0000-0000-0000-000000000009');
select results_eq($$ select id from public.bookings where id::text like '40000000-%' $$,
  $$ values ('40000000-0000-0000-0000-0000000000a1'::uuid) $$, 'branch manager sees own branch bookings');
select results_eq($$ select id from public.quotes where id::text like '40000000-%' $$,
  $$ values ('40000000-0000-0000-0000-0000000000f1'::uuid) $$, 'branch manager sees own branch quotes');
reset role;

-- Owner: everything in the partner
select pg_temp.act_as('10000000-0000-0000-0000-000000000007');
select is((select count(*)::int from public.bookings where id::text like '40000000-%'), 2,
  'owner sees all partner bookings');
select is((select count(*)::int from public.quotes where id::text like '40000000-%'), 2, 'owner sees all partner quotes');
reset role;

-- B2C customer: nothing
select pg_temp.act_as('10000000-0000-0000-0000-000000000003');
select is((select count(*)::int from public.quotes), 0, 'outsiders see no quotes');
select is((select count(*)::int from public.bookings where partner_id is not null), 0, 'outsiders see no B2B bookings');
reset role;

select * from finish();
rollback;
