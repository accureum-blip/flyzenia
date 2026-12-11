-- Reseller network (migration 012): who reads terms, terms are history, upstream markups in the snapshot
-- total, one reseller earning per upstream partner. Uses the Atlas -> Harbour -> Meridian seed.
begin;
create extension if not exists pgtap with schema extensions;
select plan(11);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- ------------------------------------------------------------------ terms --
select throws_ok($$
  update public.b2b_reseller_terms set markup_percent = 9
   where relationship_id = '70000000-0000-0000-0000-000000000002' $$,
  '23514', null, 'open terms cannot be edited in place');
select throws_ok($$
  delete from public.b2b_reseller_terms where relationship_id = '70000000-0000-0000-0000-000000000002' $$,
  '23514', null, 'terms cannot be deleted');
select throws_ok($$
  insert into public.b2b_reseller_terms (relationship_id, parent_partner_id, child_partner_id, markup_percent, currency)
  values ('70000000-0000-0000-0000-000000000002', '30000000-0000-0000-0000-000000000005',
          '30000000-0000-0000-0000-000000000006', 4, 'GBP') $$,
  '23505', null, 'only one open set of terms per relationship');
select lives_ok($$
  update public.b2b_reseller_terms set effective_to = now()
   where relationship_id = '70000000-0000-0000-0000-000000000002' and effective_to is null;
  insert into public.b2b_reseller_terms (relationship_id, parent_partner_id, child_partner_id, markup_percent, currency)
  values ('70000000-0000-0000-0000-000000000002', '30000000-0000-0000-0000-000000000005',
          '30000000-0000-0000-0000-000000000006', 4, 'GBP') $$,
  'closing the open terms and adding new ones works');
select throws_ok($$
  insert into public.b2b_reseller_terms (relationship_id, parent_partner_id, child_partner_id, markup_percent, currency)
  values ('70000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000004',
          '30000000-0000-0000-0000-000000000005', 75, 'GBP') $$,
  '23514', null, 'markup is capped at 50 %');

-- -------------------------------------------------------------- snapshots --
insert into public.bookings (id, tenant_id, sales_channel, customer_id, booked_by_user_id, partner_id,
                             parent_partner_id, reseller_path, provider_id, provider_code, supplier_offer_ref,
                             currency, total_amount, contact_email, offer_expires_at)
select '70000000-0000-0000-0000-0000000000c1', app.platform_tenant_id(), 'b2b', c.id,
       '10000000-0000-0000-0000-000000000017', '30000000-0000-0000-0000-000000000006',
       '30000000-0000-0000-0000-000000000005',
       array['30000000-0000-0000-0000-000000000004', '30000000-0000-0000-0000-000000000005']::uuid[],
       '20000000-0000-0000-0000-000000000001', 'mock', 'x', 'GBP', 130, 'm@example.com', now() + interval '1 hour'
from public.customers c limit 1;
select throws_ok($$
  insert into public.booking_commercial_snapshots (booking_id, supplier_currency, supplier_amount, fx_rate, fx_source,
    selling_currency, base_amount, markup_amount, fees_amount, total_amount, applied_rules, pricing_inputs,
    reseller_markup_amount)
  values ('70000000-0000-0000-0000-0000000000c1', 'GBP', 100, 1, 'identity', 'GBP', 100, 5, 0, 105, '[]', '{}', 25) $$,
  '23514', null, 'the snapshot total must include the upstream markups');
select lives_ok($$
  insert into public.booking_commercial_snapshots (booking_id, supplier_currency, supplier_amount, fx_rate, fx_source,
    selling_currency, base_amount, markup_amount, fees_amount, total_amount, applied_rules, pricing_inputs,
    reseller_markup_amount, agency_markup_amount)
  values ('70000000-0000-0000-0000-0000000000c1', 'GBP', 100, 1, 'identity', 'GBP', 100, 5, 0, 130, '[]', '{}', 15, 10) $$,
  'base + markup + upstream markups + agency markup = total');
select lives_ok($$
  insert into public.b2b_earnings (partner_id, tenant_id, booking_id, kind, currency, amount) values
    ('30000000-0000-0000-0000-000000000004', app.platform_tenant_id(), '70000000-0000-0000-0000-0000000000c1',
     'reseller_markup', 'GBP', 5),
    ('30000000-0000-0000-0000-000000000005', app.platform_tenant_id(), '70000000-0000-0000-0000-0000000000c1',
     'reseller_markup', 'GBP', 10) $$,
  'each upstream partner earns its own markup on the booking');

-- -------------------------------------------------------------------- RLS --
select pg_temp.act_as('10000000-0000-0000-0000-000000000015');   -- Atlas owner
select is((select count(*)::int from public.b2b_reseller_terms
            where '30000000-0000-0000-0000-000000000004' not in (parent_partner_id, child_partner_id)), 0,
  'Atlas reads only contracts it is party to (not Harbour''s with Meridian)');
select pg_temp.act_as('10000000-0000-0000-0000-000000000017');   -- Meridian agent
select is((select array_agg(distinct parent_partner_id::text) from public.b2b_reseller_terms),
  array['30000000-0000-0000-0000-000000000005'], 'Meridian reads the terms Harbour set for it');
select pg_temp.act_as('10000000-0000-0000-0000-000000000007');   -- Skyline owner
select is((select count(*)::int from public.b2b_reseller_terms), 0, 'an unrelated agency reads no terms');

select * from finish();
rollback;
