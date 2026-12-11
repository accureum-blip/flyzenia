-- White-label (Phase 8): domain rules, one current subscription, bills paid once and otherwise immutable,
-- and brand data visible only to that brand's administrators and platform staff.
begin;
create extension if not exists pgtap with schema extensions;
select plan(14);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- ------------------------------------------------------------------ domains --
select throws_ok($$
  insert into public.tenant_domains (tenant_id, domain, is_primary)
  values ('00000000-0000-0000-0000-0000000000b1', 'unverified.demo.test', true) $$,
  '23514', null, 'only a verified domain can be primary');
select throws_ok($$
  insert into public.tenant_domains (tenant_id, domain, status)
  values ('00000000-0000-0000-0000-0000000000b1', 'claims.demo.test', 'verified') $$,
  '23514', null, 'verified status needs a verification time');
select throws_ok($$
  insert into public.tenant_domains (tenant_id, domain) values ('00000000-0000-0000-0000-0000000000b1', 'Bad Host!') $$,
  '23514', null, 'host names are validated');
select isnt((select verification_token from public.tenant_domains where domain = 'demo.localhost'), null,
  'every domain gets a verification token');

-- ------------------------------------------------------------ subscriptions --
select throws_ok($$
  insert into public.tenant_subscriptions (tenant_id, plan_id, currency, monthly_fee, included_bookings, booking_fee,
                                           sales_percent, max_custom_domains, starts_on)
  select '00000000-0000-0000-0000-0000000000b1', id, currency, monthly_fee, 0, 0, 0, 1, current_date
  from public.subscription_plans where code = 'growth' $$,
  '23505', null, 'a brand has at most one current subscription');

-- -------------------------------------------------------------------- bills --
insert into public.tenant_bills (id, tenant_id, period_from, period_to, due_date, currency, subscription_fee, bookings,
                                 billable_bookings, booking_fees, sales_volume, sales_fees, total)
values ('80000000-0000-0000-0000-0000000000e1', '00000000-0000-0000-0000-0000000000b1', '2026-01-01', '2026-01-31',
        current_date + 14, 'EUR', 199, 0, 0, 0, 0, 0, 199);
select throws_ok($$
  insert into public.tenant_bills (tenant_id, period_from, period_to, due_date, currency, subscription_fee, bookings,
                                   billable_bookings, booking_fees, sales_volume, sales_fees, total)
  values ('00000000-0000-0000-0000-0000000000b1', '2026-02-01', '2026-02-28', current_date + 14, 'EUR', 199, 0, 0,
          0, 0, 0, 150) $$,
  '23514', null, 'total = subscription + booking + sales fees');
select throws_ok($$
  update public.tenant_bills set subscription_fee = 0, total = 0 where id = '80000000-0000-0000-0000-0000000000e1' $$,
  '42501', null, 'bill amounts cannot change');
select lives_ok($$
  update public.tenant_bills set status = 'paid', paid_at = now(), paid_reference = 'BACS-9'
   where id = '80000000-0000-0000-0000-0000000000e1' $$,
  'a bill can be marked paid');
select throws_ok($$
  update public.tenant_bills set paid_reference = 'BACS-10' where id = '80000000-0000-0000-0000-0000000000e1' $$,
  '42501', null, 'and only once');
select throws_ok($$ delete from public.tenant_bills where id = '80000000-0000-0000-0000-0000000000e1' $$,
  '42501', null, 'bills cannot be deleted');

-- -------------------------------------------------------------------- RLS --
select pg_temp.act_as('10000000-0000-0000-0000-000000000004');   -- demo brand admin
select is((select array_agg(tenant_id::text) from public.tenant_branding), array['00000000-0000-0000-0000-0000000000b1'],
  'a brand admin reads only their brand''s theme');
select is((select count(*)::int from public.tenant_bills where tenant_id <> '00000000-0000-0000-0000-0000000000b1'), 0,
  'and only their bills');
select pg_temp.act_as('10000000-0000-0000-0000-000000000005');   -- demo brand shopper
select is((select count(*)::int from public.tenant_settings) + (select count(*)::int from public.tenant_bills)
          + (select count(*)::int from public.subscription_plans), 0, 'shoppers read no brand set-up or billing');
select pg_temp.act_as('10000000-0000-0000-0000-000000000010');   -- platform finance admin
select ok((select count(*) from public.tenant_branding) >= 2, 'finance staff read every brand');

select * from finish();
rollback;
