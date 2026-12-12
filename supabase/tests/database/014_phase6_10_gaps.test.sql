-- Phase 6–10 gaps: the new tables keep RLS on and give signed-in users no direct access (the API reads them
-- through the service role); sandbox key prefixes follow the key's environment; request and routing checks hold.
begin;
create extension if not exists pgtap with schema extensions;
select plan(14);

select ok((select relrowsecurity from pg_class where oid = ('public.' || t)::regclass), t || ' has RLS')
from unnest(array['credit_notes', 'payment_webhook_events', 'saved_reports', 'api_sandbox_bookings',
                  'api_access_requests', 'marketing_brand_choices', 'marketing_cost_postings']) t;

set local role authenticated;
select throws_ok('select count(*) from public.api_sandbox_bookings', '42501', null,
                 'users cannot read sandbox bookings');
select throws_ok('select count(*) from public.api_access_requests', '42501', null, 'users cannot read access requests');
select throws_ok('select count(*) from public.marketing_cost_postings', '42501', null,
                 'users cannot read cost postings');
reset role;

select throws_ok(
  $$insert into public.api_keys (api_client_id, name, prefix, key_hash, scopes, environment)
    values ('a0000000-0000-0000-0000-0000000000a1', 'x test', 'fz_live_abcdefgh', repeat('a', 64), array['search'],
            'test')$$,
  '23514', null, 'a test key needs the fz_test_ prefix');
select lives_ok(
  $$insert into public.api_keys (api_client_id, name, prefix, key_hash, scopes, environment)
    values ('a0000000-0000-0000-0000-0000000000a1', 'x test', 'fz_test_abcdefgh', repeat('b', 64), array['search'],
            'test')$$,
  'a test key with the fz_test_ prefix is accepted');
select throws_ok(
  $$insert into public.api_access_requests (tenant_id, partner_id, kind, plan_code)
    values ('00000000-0000-0000-0000-000000000001', '30000000-0000-0000-0000-000000000001', 'new_client',
            'api-basic')$$,
  '23514', null, 'a new-client request needs a name and contact');
select throws_ok(
  $$update public.provider_channel_settings set brand_managed = true where scope_type = 'channel'$$,
  '23514', null, 'brand-managed routing rows are tenant scope only');

select * from finish();
rollback;
