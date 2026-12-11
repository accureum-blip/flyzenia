-- API connections: credentials are either encrypted in the database or a secrets-manager reference, and the
-- ciphertext is never readable by signed-in users, even supplier managers.
begin;
create extension if not exists pgtap with schema extensions;
select plan(6);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

insert into public.flight_api_providers (id, code, name, adapter, settings, environment)
values ('30000000-0000-0000-0000-000000000001', 'xa_test', 'XML.Agency test', 'xml_agency',
        '{"api_login": "test"}', 'test');

select throws_ok($$
  insert into public.provider_credentials (provider_id, environment)
  values ('30000000-0000-0000-0000-000000000001', 'test') $$,
  '23514', null, 'credentials need a ciphertext or a secret reference');
select lives_ok($$
  insert into public.provider_credentials (provider_id, environment, secret_ciphertext, secret_keys)
  values ('30000000-0000-0000-0000-000000000001', 'test', 'gAAAA-ciphertext', array['api_password']) $$,
  'encrypted credentials can be stored');
select throws_ok($$
  update public.flight_api_providers set environment = 'staging' where code = 'xa_test' $$,
  '23514', null, 'environment is test or production');

select pg_temp.act_as('10000000-0000-0000-0000-000000000001');   -- platform admin (providers.manage)
select is((select secret_keys from public.provider_credentials
           where provider_id = '30000000-0000-0000-0000-000000000001'), array['api_password'],
          'supplier managers can see which secrets are set');
select throws_ok($$ select secret_ciphertext from public.provider_credentials $$,
                 '42501', null, 'the ciphertext is never readable by signed-in users');
select is((select settings ->> 'api_login' from public.flight_api_providers where code = 'xa_test'), 'test',
          'non-secret connection settings are readable with providers.read');

select * from finish();
rollback;
