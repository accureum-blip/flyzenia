-- Booking state machine, ledger integrity and booking visibility (blueprint §10, §14, §17).
begin;
create extension if not exists pgtap with schema extensions;
select plan(17);

-- ---------------------------------------------------------------- fixtures --
insert into public.tenants (id, code, name, kind, status, default_currency)
values ('aaaaaaaa-0000-0000-0000-00000000000a', 'brand-a', 'Brand A', 'white_label', 'active', 'EUR');
insert into public.flight_api_providers (id, code, name, adapter, is_enabled)
values ('99999999-0000-0000-0000-000000000001', 'test_air', 'Test Air', 'mock', true);

create function pg_temp.mk_user(p_id uuid, p_tenant_code text) returns void language sql as $$
  insert into auth.users (id, aud, role, email, raw_user_meta_data, created_at, updated_at)
  values (p_id, 'authenticated', 'authenticated', p_id::text || '@test.local',
          coalesce(jsonb_build_object('tenant_code', p_tenant_code), '{}'::jsonb), now(), now());
$$;
create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
declare v_tenant uuid;
begin
  select tenant_id into v_tenant from public.user_profiles where id = p_id;
  perform set_config('request.jwt.claims',
    json_build_object('sub', p_id, 'role', 'authenticated', 'tenant_id', v_tenant)::text, true);
  set local role authenticated;
end $$;

select pg_temp.mk_user('a1000000-0000-0000-0000-000000000001', null);       -- customer 1
select pg_temp.mk_user('a1000000-0000-0000-0000-000000000002', null);       -- customer 2
select pg_temp.mk_user('a1000000-0000-0000-0000-000000000003', 'brand-a');  -- brand A admin
update public.user_profiles set actor_type = 'tenant_admin' where id = 'a1000000-0000-0000-0000-000000000003';
insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
select 'a1000000-0000-0000-0000-000000000003', id, 'tenant', 'aaaaaaaa-0000-0000-0000-00000000000a'
  from public.roles where code = 'tenant_admin' and tenant_id is null;

insert into public.customers (id, tenant_id, user_id, full_name, email) values
  ('c1000000-0000-0000-0000-000000000001', app.platform_tenant_id(), 'a1000000-0000-0000-0000-000000000001', 'C One', 'c1@test.local'),
  ('c1000000-0000-0000-0000-000000000002', app.platform_tenant_id(), 'a1000000-0000-0000-0000-000000000002', 'C Two', 'c2@test.local'),
  ('c1000000-0000-0000-0000-000000000003', 'aaaaaaaa-0000-0000-0000-00000000000a', null, 'Brand Guest', 'g@test.local');

insert into public.bookings (id, tenant_id, sales_channel, customer_id, booked_by_user_id, provider_id, provider_code,
                             supplier_offer_ref, currency, total_amount, contact_email, offer_expires_at) values
  ('b1000000-0000-0000-0000-000000000001', app.platform_tenant_id(), 'b2c', 'c1000000-0000-0000-0000-000000000001',
   'a1000000-0000-0000-0000-000000000001', '99999999-0000-0000-0000-000000000001', 'test_air', 'o1', 'USD', 100, 'c1@test.local', now() + interval '15 minutes'),
  ('b1000000-0000-0000-0000-000000000002', app.platform_tenant_id(), 'b2c', 'c1000000-0000-0000-0000-000000000002',
   'a1000000-0000-0000-0000-000000000002', '99999999-0000-0000-0000-000000000001', 'test_air', 'o2', 'USD', 200, 'c2@test.local', now() + interval '15 minutes'),
  ('b1000000-0000-0000-0000-000000000003', 'aaaaaaaa-0000-0000-0000-00000000000a', 'white_label', 'c1000000-0000-0000-0000-000000000003',
   null, '99999999-0000-0000-0000-000000000001', 'test_air', 'o3', 'EUR', 300, 'g@test.local', now() + interval '15 minutes');

-- ------------------------------------------------------------ state machine --
select matches((select reference from public.bookings where id = 'b1000000-0000-0000-0000-000000000001'),
  '^FZ[A-Z2-9]{6}$', 'bookings get a human reference');
select is((select count(*)::int from public.booking_status_history where booking_id = 'b1000000-0000-0000-0000-000000000001'),
  1, 'creation is recorded in status history');

select set_config('app.status_reason', 'card authorised', true);
update public.bookings set status = 'payment_authorised' where id = 'b1000000-0000-0000-0000-000000000001';
select is((select reason from public.booking_status_history
           where booking_id = 'b1000000-0000-0000-0000-000000000001' order by id desc limit 1),
  'card authorised', 'transition reason is captured');
select is((select version from public.bookings where id = 'b1000000-0000-0000-0000-000000000001'), 2,
  'version increments on status change');
select throws_ok(
  $$ update public.bookings set status = 'ticketed' where id = 'b1000000-0000-0000-0000-000000000001' $$,
  '23514', null, 'illegal transition payment_authorised -> ticketed is rejected');
select lives_ok(
  $$ update public.bookings set status = 'supplier_booking' where id = 'b1000000-0000-0000-0000-000000000001' $$,
  'legal transition is accepted');

-- ------------------------------------------------------------------ ledger --
-- Own tenant, so the fixtures never collide with accounts created by API tests.
insert into public.tenants (id, code, name, kind, status)
values ('0e000000-0000-0000-0000-00000000000e', 'ledger-test', 'Ledger test', 'white_label', 'active');
insert into public.ledger_accounts (id, tenant_id, code, currency, normal_side, name) values
  ('11000000-0000-0000-0000-000000000001', '0e000000-0000-0000-0000-00000000000e', 'psp_clearing', 'USD', 'debit', 'PSP clearing'),
  ('11000000-0000-0000-0000-000000000002', '0e000000-0000-0000-0000-00000000000e', 'customer_deposits', 'USD', 'credit', 'Customer deposits'),
  ('11000000-0000-0000-0000-000000000003', '0e000000-0000-0000-0000-00000000000e', 'customer_deposits', 'EUR', 'credit', 'Customer deposits EUR');

insert into public.ledger_transactions (id, tenant_id, kind, external_ref, description)
values ('12000000-0000-0000-0000-000000000001', '0e000000-0000-0000-0000-00000000000e', 'payment_capture', 'test:capture:1', 'balanced');
insert into public.ledger_entries (transaction_id, account_id, amount, currency) values
  ('12000000-0000-0000-0000-000000000001', '11000000-0000-0000-0000-000000000001',  100, 'USD'),
  ('12000000-0000-0000-0000-000000000001', '11000000-0000-0000-0000-000000000002', -100, 'USD');
select lives_ok($$ set constraints ledger_entries_balanced immediate $$, 'balanced transaction passes');
set constraints ledger_entries_balanced deferred;

select throws_ok($$ insert into public.ledger_transactions (tenant_id, kind, external_ref, description)
                    values ('0e000000-0000-0000-0000-00000000000e', 'payment_capture', 'test:capture:1', 'dup') $$,
  '23505', null, 'the same economic event cannot be posted twice');

savepoint unbalanced;
insert into public.ledger_transactions (id, tenant_id, kind, external_ref, description)
values ('12000000-0000-0000-0000-000000000002', '0e000000-0000-0000-0000-00000000000e', 'adjustment', 'test:bad:1', 'unbalanced');
insert into public.ledger_entries (transaction_id, account_id, amount, currency) values
  ('12000000-0000-0000-0000-000000000002', '11000000-0000-0000-0000-000000000001',  100, 'USD'),
  ('12000000-0000-0000-0000-000000000002', '11000000-0000-0000-0000-000000000002',  -90, 'USD');
select throws_ok($$ set constraints ledger_entries_balanced immediate $$, '23514', null,
  'unbalanced transaction is rejected');
rollback to savepoint unbalanced;

select throws_ok($$ insert into public.ledger_entries (transaction_id, account_id, amount, currency)
                    values ('12000000-0000-0000-0000-000000000001', '11000000-0000-0000-0000-000000000003', 5, 'USD') $$,
  '23514', null, 'entry currency must match the account');
select throws_ok($$ update public.ledger_entries set amount = 1 $$, '42501', null, 'ledger entries are immutable');
select throws_ok($$ delete from public.ledger_transactions $$, '42501', null, 'ledger transactions are immutable');

-- ------------------------------------------------------------ visibility --
select pg_temp.act_as('a1000000-0000-0000-0000-000000000001');
select results_eq($$ select id from public.bookings $$,
  $$ values ('b1000000-0000-0000-0000-000000000001'::uuid) $$, 'customer sees only own bookings');
select is((select count(*)::int from public.booking_commercial_snapshots), 0,
  'customers cannot see commercial snapshots');
select is((select count(*)::int from public.ledger_entries), 0, 'customers cannot see the ledger');
reset role;

select pg_temp.act_as('a1000000-0000-0000-0000-000000000003');
select results_eq($$ select id from public.bookings $$,
  $$ values ('b1000000-0000-0000-0000-000000000003'::uuid) $$, 'brand admin sees only own brand bookings');
select is((select count(*)::int from public.flight_api_providers), 0,
  'brand admins cannot see supplier configuration');
reset role;

select * from finish();
rollback;
