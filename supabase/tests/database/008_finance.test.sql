-- Finance (migrations 013/014): invoices are immutable, lines add up to the invoice and bill each credit
-- movement once; partners read only their own invoices; disputes and reporting views are staff only.
begin;
create extension if not exists pgtap with schema extensions;
select plan(13);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- Two credit captures for Skyline to bill.
insert into public.b2b_funds_transactions (id, partner_id, tenant_id, account, kind, amount, currency, balance_after,
                                           held_after)
values ('80000000-0000-0000-0000-0000000000f1', '30000000-0000-0000-0000-000000000001', app.platform_tenant_id(),
        'credit', 'capture', 100, 'GBP', 100, 0),
       ('80000000-0000-0000-0000-0000000000f2', '30000000-0000-0000-0000-000000000001', app.platform_tenant_id(),
        'credit', 'capture', 50, 'GBP', 150, 0);

-- ----------------------------------------------------------------- totals --
savepoint bad_total;
insert into public.invoices (id, tenant_id, partner_id, period_from, period_to, due_date, currency, charges, credits,
                             total, line_count)
values ('80000000-0000-0000-0000-0000000000a9', app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001',
        current_date, current_date, current_date + 30, 'GBP', 150, 0, 150, 2);
insert into public.invoice_lines (invoice_id, funds_transaction_id, kind, description, amount, occurred_at)
values ('80000000-0000-0000-0000-0000000000a9', '80000000-0000-0000-0000-0000000000f1', 'charge', 'x', 100, now());
select throws_ok($$ set constraints public.invoice_lines_total immediate $$, '23514', null,
  'lines that do not add up to the invoice are refused at commit');
rollback to savepoint bad_total;

select throws_ok($$
  insert into public.invoices (tenant_id, partner_id, period_from, period_to, due_date, currency, charges, credits,
                               total, line_count)
  values (app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001', current_date, current_date,
          current_date + 30, 'GBP', 150, 0, 140, 2) $$,
  '23514', null, 'total must be charges less credits');

insert into public.invoices (id, tenant_id, partner_id, period_from, period_to, due_date, currency, charges, credits,
                             total, line_count)
values ('80000000-0000-0000-0000-0000000000a1', app.platform_tenant_id(), '30000000-0000-0000-0000-000000000001',
        current_date, current_date, current_date + 30, 'GBP', 150, 0, 150, 2);
insert into public.invoice_lines (invoice_id, funds_transaction_id, kind, description, amount, occurred_at)
values ('80000000-0000-0000-0000-0000000000a1', '80000000-0000-0000-0000-0000000000f1', 'charge', 'a', 100, now()),
       ('80000000-0000-0000-0000-0000000000a1', '80000000-0000-0000-0000-0000000000f2', 'charge', 'b', 50, now());
select lives_ok($$ set constraints public.invoice_lines_total immediate $$, 'matching lines are accepted');
select matches((select invoice_number from public.invoices where id = '80000000-0000-0000-0000-0000000000a1'),
  '^INV-[0-9]{6}$', 'invoices are numbered INV-nnnnnn');

select throws_ok($$
  insert into public.invoice_lines (invoice_id, funds_transaction_id, kind, description, amount, occurred_at)
  values ('80000000-0000-0000-0000-0000000000a1', '80000000-0000-0000-0000-0000000000f1', 'charge', 'again', 100,
          now()) $$,
  '23505', null, 'a credit movement is billed only once');
select throws_ok($$
  update public.invoices set total = 0 where id = '80000000-0000-0000-0000-0000000000a1' $$,
  '42501', null, 'invoices are immutable');
select throws_ok($$
  delete from public.invoice_lines where invoice_id = '80000000-0000-0000-0000-0000000000a1' $$,
  '42501', null, 'invoice lines are immutable');

-- -------------------------------------------------------------------- RLS --
select pg_temp.act_as('10000000-0000-0000-0000-000000000011');   -- Skyline finance user
select is((select count(*)::int from public.invoice_lines where invoice_id = '80000000-0000-0000-0000-0000000000a1'),
  2, 'the partner''s finance user reads its invoice lines');
select is((select count(*)::int from public.invoices where partner_id <> '30000000-0000-0000-0000-000000000001'), 0,
  'and no other partner''s invoices');
select is((select count(*)::int from public.payment_disputes), 0, 'partners do not read disputes');
select pg_temp.act_as('10000000-0000-0000-0000-000000000017');   -- Meridian agent
select is((select count(*)::int from public.invoices where id = '80000000-0000-0000-0000-0000000000a1'), 0,
  'another partner cannot read the invoice');
select pg_temp.act_as('10000000-0000-0000-0000-000000000010');   -- platform finance admin
select is((select count(*)::int from public.invoices where id = '80000000-0000-0000-0000-0000000000a1'), 1,
  'finance staff read every invoice');
select throws_ok($$ select count(*) from reporting.booking_facts $$, '42501', null,
  'the reporting schema is not exposed to signed-in users');

select * from finish();
rollback;
