-- B2B commercials (migration 010): who can see wallets, credit, funds history, earnings
-- and pricing profiles; immutability of the funds history; money constraints.
-- Uses the Skyline seed (owner, agent, finance user) and a second partner.
begin;
create extension if not exists pgtap with schema extensions;
select plan(20);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- Fixtures (as owner): a second partner, wallets for both, a funds movement and an earning each.
insert into public.b2b_partners (id, partner_type, legal_name, country, created_via, currency)
values ('50000000-0000-0000-0000-0000000000b1', 'agency', 'Other Agency Ltd', 'GB', 'invitation', 'GBP');

insert into public.b2b_wallets (partner_id, tenant_id, currency, balance, held) values
  ('30000000-0000-0000-0000-000000000001', app.platform_tenant_id(), 'GBP', 500, 100),
  ('50000000-0000-0000-0000-0000000000b1', app.platform_tenant_id(), 'GBP', 900, 0)
on conflict (partner_id) do update set balance = excluded.balance, held = excluded.held;  -- tests may have made one

insert into public.b2b_funds_transactions (id, partner_id, tenant_id, account, kind, amount, currency, balance_after, held_after)
values ('50000000-0000-0000-0000-0000000000f1', '30000000-0000-0000-0000-000000000001', app.platform_tenant_id(),
        'wallet', 'top_up', 500, 'GBP', 500, 0),
       ('50000000-0000-0000-0000-0000000000f2', '30000000-0000-0000-0000-000000000001', app.platform_tenant_id(),
        'credit', 'settlement', 50, 'GBP', 0, 0),
       ('50000000-0000-0000-0000-0000000000f3', '50000000-0000-0000-0000-0000000000b1', app.platform_tenant_id(),
        'wallet', 'top_up', 900, 'GBP', 900, 0);

-- --------------------------------------------------------------- constraints --
select throws_ok($$ update public.b2b_funds_transactions set amount = 1 where id = '50000000-0000-0000-0000-0000000000f1' $$,
  null, null, 'funds history cannot be edited');
select throws_ok($$ delete from public.b2b_funds_transactions where id = '50000000-0000-0000-0000-0000000000f1' $$,
  null, null, 'funds history cannot be deleted');
select throws_ok($$ insert into public.b2b_funds_transactions (partner_id, tenant_id, account, kind, amount, currency, balance_after, held_after)
  values ('30000000-0000-0000-0000-000000000001', app.platform_tenant_id(), 'wallet', 'top_up', -5, 'GBP', 0, 0) $$,
  '23514', null, 'only adjustments may be negative');
select lives_ok($$ insert into public.b2b_funds_transactions (partner_id, tenant_id, account, kind, amount, currency, balance_after, held_after)
  values ('30000000-0000-0000-0000-000000000001', app.platform_tenant_id(), 'wallet', 'adjustment', -5, 'GBP', 495, 100) $$,
  'a negative adjustment is allowed');
select throws_ok($$ update public.b2b_wallets set held = 600 where partner_id = '30000000-0000-0000-0000-000000000001' $$,
  '23514', null, 'held can never exceed the wallet balance');
select throws_ok($$ insert into public.pricing_rules (name, kind, percent)
  values ('orphan agency markup', 'agency_markup', 5) $$,
  '23514', null, 'an agency markup must belong to a partner');
select throws_ok($$ insert into public.pricing_rules (name, kind, percent, partner_id)
  values ('partner platform markup', 'markup', 5, '30000000-0000-0000-0000-000000000001') $$,
  '23514', null, 'only agency markups may be scoped to a partner');
select throws_ok($$ insert into public.pricing_rules (name, kind, percent, sales_channel, pricing_profile_id)
  values ('b2c in profile', 'markup', 5, 'b2c', '50000000-0000-0000-0000-000000000001') $$,
  '23514', null, 'profile rules are B2B only');
select is((select count(*)::int from pg_constraint where conname = 'booking_commercial_snapshots_total'), 1,
  'snapshot total = base - discount + markup + fees + agency markup is enforced');

-- ----------------------------------------------------------------------- RLS --
-- Partner owner: own wallet, both accounts' history, not the other partner.
select pg_temp.act_as('10000000-0000-0000-0000-000000000007');
select results_eq($$ select partner_id from public.b2b_wallets $$,
  $$ values ('30000000-0000-0000-0000-000000000001'::uuid) $$, 'owner sees only their wallet');
select is((select count(*)::int from public.b2b_funds_transactions where partner_id = '50000000-0000-0000-0000-0000000000b1'), 0,
  'owner cannot see another partner''s funds history');
select is((select count(*)::int from public.b2b_credit_accounts), 1, 'owner sees their credit account');

-- Partner finance user: same partner view.
select pg_temp.act_as('10000000-0000-0000-0000-000000000011');
select ok((select count(*) from public.b2b_funds_transactions
           where account = 'credit' and id = '50000000-0000-0000-0000-0000000000f2') = 1,
  'partner finance user sees credit history');
select is((select count(*)::int from public.b2b_wallets), 1, 'partner finance user sees one wallet');

-- Travel agent: no finance permissions.
select pg_temp.act_as('10000000-0000-0000-0000-000000000008');
select is((select count(*)::int from public.b2b_wallets), 0, 'agent cannot see the wallet');
select is((select count(*)::int from public.b2b_funds_transactions), 0, 'agent cannot see funds history');
select is((select count(*)::int from public.b2b_pricing_profiles), 0, 'agent cannot see pricing profiles');

-- Platform finance admin: everything, plus reconciliation runs.
select pg_temp.act_as('10000000-0000-0000-0000-000000000010');
select is((select count(*)::int from public.b2b_wallets where partner_id in
  ('30000000-0000-0000-0000-000000000001', '50000000-0000-0000-0000-0000000000b1')), 2, 'finance admin sees all wallets');
select lives_ok($$ select * from public.ledger_reconciliation_runs $$, 'finance admin can read reconciliation runs');

-- B2B manager: sees profiles (pricing.read) but not reconciliation runs.
reset role;
insert into public.ledger_reconciliation_runs (status) values ('ok');
select pg_temp.act_as('10000000-0000-0000-0000-000000000006');
select is((select count(*)::int from public.ledger_reconciliation_runs), 0, 'b2b manager cannot see reconciliation runs');

select * from finish();
rollback;
