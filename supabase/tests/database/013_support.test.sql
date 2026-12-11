-- Support tickets: requesters see their own, partner support sees the partner's, platform support sees all;
-- internal notes are for platform support only; the assignee helper is not callable by signed-in users.
begin;
create extension if not exists pgtap with schema extensions;
select plan(9);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

insert into public.support_tickets (id, tenant_id, partner_id, requester_user_id, requester_name, subject, sla_due_at)
values ('50000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001',
        '30000000-0000-0000-0000-000000000001', '10000000-0000-0000-0000-000000000008', 'Sky Agent',
        'Partner ticket', now() + interval '1 day'),
       ('50000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000001', null,
        '10000000-0000-0000-0000-000000000003', 'Direct Customer', 'Customer ticket', now() + interval '1 day');
insert into public.support_messages (ticket_id, author_kind, body, is_internal) values
  ('50000000-0000-0000-0000-000000000001', 'requester', 'Hello', false),
  ('50000000-0000-0000-0000-000000000001', 'staff', 'Internal: check fare', true);

select matches((select reference from public.support_tickets where id = '50000000-0000-0000-0000-000000000001'),
               '^SP[A-Z2-9]{6}$', 'references are generated');
select throws_ok($$
  insert into public.support_messages (ticket_id, author_kind, body, is_internal)
  values ('50000000-0000-0000-0000-000000000001', 'requester', 'sneaky', true) $$,
  '23514', null, 'requesters cannot write internal notes');

select pg_temp.act_as('10000000-0000-0000-0000-000000000008');   -- the agent (requester)
select is((select count(*)::int from public.support_tickets where id::text like '50000000-%'), 1, 'a requester sees only their own ticket');
select is((select count(*)::int from public.support_messages where ticket_id::text like '50000000-%'), 1, 'internal notes are hidden from requesters');

select pg_temp.act_as('10000000-0000-0000-0000-000000000007');   -- partner owner (support.read at the partner)
select is((select subject from public.support_tickets where id::text like '50000000-%'), 'Partner ticket', 'partner support sees the partner''s tickets');
select is((select count(*)::int from public.support_messages where ticket_id::text like '50000000-%'), 1, 'internal notes are hidden from partners');

select pg_temp.act_as('10000000-0000-0000-0000-000000000003');   -- direct customer
select is((select subject from public.support_tickets where id::text like '50000000-%'), 'Customer ticket', 'customers see only their own');

select pg_temp.act_as('10000000-0000-0000-0000-000000000002');   -- platform ops (support.read)
select is((select count(*)::int from public.support_messages
           where ticket_id = '50000000-0000-0000-0000-000000000001'), 2, 'platform support sees internal notes');
select throws_ok($$ select app.has_permission_for('10000000-0000-0000-0000-000000000002', 'support.manage') $$,
                 '42501', null, 'the assignee helper is backend-only');

select * from finish();
rollback;
