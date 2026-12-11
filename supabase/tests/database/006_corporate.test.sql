-- Corporate travel (migration 011): who sees employees, set-up, approvals and trips; cost split
-- must total 100 %; approval state machine. Uses the Northwind seed and Skyline (an agency).
begin;
create extension if not exists pgtap with schema extensions;
select plan(16);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- Fixture: a trip for Tom booked by the travel manager, waiting for Alex.
insert into public.bookings (id, tenant_id, sales_channel, customer_id, booked_by_user_id, partner_id,
                             corporate_employee_id, provider_id, provider_code, supplier_offer_ref, currency,
                             total_amount, contact_email, offer_expires_at, status)
values ('70000000-0000-0000-0000-0000000000b1', app.platform_tenant_id(), 'b2b', '60000000-0000-0000-0000-0000000000e0',
        '10000000-0000-0000-0000-000000000012', '30000000-0000-0000-0000-000000000003',
        '60000000-0000-0000-0000-000000000004', '20000000-0000-0000-0000-000000000001', 'mock', 'x', 'GBP', 500,
        'traveller@northwind.local', now() + interval '1 hour', 'pending_approval');
insert into public.corporate_booking_approvals (id, booking_id, partner_id, employee_id, in_policy, status,
                                                approver_user_id, requested_by, expires_at)
values ('70000000-0000-0000-0000-0000000000a1', '70000000-0000-0000-0000-0000000000b1',
        '30000000-0000-0000-0000-000000000003', '60000000-0000-0000-0000-000000000004', false, 'pending',
        '10000000-0000-0000-0000-000000000013', '10000000-0000-0000-0000-000000000012', now() + interval '1 hour');

-- ------------------------------------------------------------- constraints --
select throws_ok($$
  insert into public.corporate_cost_allocations (booking_id, partner_id, cost_centre_id, percent, amount, currency)
  values ('70000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-000000000003',
          '60000000-0000-0000-0000-0000000000c1', 60, 300, 'GBP');
  set constraints all immediate $$, '23514', null, 'a cost split that does not total 100 % is refused');
select lives_ok($$
  insert into public.corporate_cost_allocations (booking_id, partner_id, cost_centre_id, project_code, percent, amount, currency)
  values ('70000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-000000000003',
          '60000000-0000-0000-0000-0000000000c1', null, 60, 300, 'GBP'),
         ('70000000-0000-0000-0000-0000000000b1', '30000000-0000-0000-0000-000000000003',
          '60000000-0000-0000-0000-0000000000c2', 'PRJ-1', 40, 200, 'GBP');
  set constraints all immediate $$, 'a 60/40 split is accepted');
select throws_ok($$ update public.corporate_cost_allocations set percent = 50
                    where booking_id = '70000000-0000-0000-0000-0000000000b1' $$,
  null, null, 'cost allocations cannot be changed afterwards');
select throws_ok($$ insert into public.corporate_travel_policies (partner_id, name, is_default)
                    values ('30000000-0000-0000-0000-000000000003', 'Second default', true) $$,
  '23505', null, 'only one default policy per company');
select throws_ok($$ insert into public.corporate_approval_rules (partner_id, name, trigger, approver)
                    values ('30000000-0000-0000-0000-000000000003', 'No amount', 'amount_over', 'any_approver') $$,
  '23514', null, 'an amount rule needs a threshold');
select ok(app.booking_transition_allowed('pending_approval', 'pending_payment')
          and app.booking_transition_allowed('pending_approval', 'approval_rejected')
          and not app.booking_transition_allowed('approval_rejected', 'pending_payment')
          and not app.booking_transition_allowed('pending_payment', 'pending_approval'),
  'approval transitions: approve or reject from pending_approval only; rejection is final');

-- ----------------------------------------------------------------------- RLS --
-- Tom (traveller): his own employee record only; set-up is visible; the trip booked for him is visible.
select pg_temp.act_as('10000000-0000-0000-0000-000000000014');
select results_eq($$ select id from public.corporate_employees $$,
  $$ values ('60000000-0000-0000-0000-000000000004'::uuid) $$, 'a traveller sees only their own employee record');
select ok((select count(*) from public.corporate_cost_centres) >= 3, 'a traveller sees the cost centres');
select is((select count(*)::int from public.bookings where id = '70000000-0000-0000-0000-0000000000b1'), 1,
  'the traveller sees a trip booked for them by someone else');
select is((select count(*)::int from public.corporate_cost_allocations
           where booking_id = '70000000-0000-0000-0000-0000000000b1'), 2, 'and its cost split');

-- Alex (approver): all employees, the request and the trip.
select pg_temp.act_as('10000000-0000-0000-0000-000000000013');
select ok((select count(*) from public.corporate_employees) >= 3, 'an approver sees the company''s employees');
select is((select count(*)::int from public.corporate_booking_approvals where id = '70000000-0000-0000-0000-0000000000a1'), 1,
  'the approver sees the request');

-- Skyline (another partner): nothing of Northwind.
select pg_temp.act_as('10000000-0000-0000-0000-000000000007');
select is((select count(*)::int from public.corporate_employees), 0, 'another partner sees no employees');
select is((select count(*)::int from public.corporate_travel_policies), 0, 'another partner sees no policies');
select is((select count(*)::int from public.corporate_booking_approvals), 0, 'another partner sees no approvals');
select is((select count(*)::int from public.bookings where id = '70000000-0000-0000-0000-0000000000b1'), 0,
  'another partner does not see the trip');

select * from finish();
rollback;
