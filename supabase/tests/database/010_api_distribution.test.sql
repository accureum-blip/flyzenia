-- API distribution (Phase 9): keys are hashes with known scopes, one current plan per client, API booking status
-- changes queue webhook deliveries for subscribed endpoints only, bills are append-only, and secrets are never
-- readable by signed-in users.
begin;
create extension if not exists pgtap with schema extensions;
select plan(16);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- --------------------------------------------------------------------- keys --
select is((select key_hash from public.api_keys where prefix = 'fz_live_skyline1'),
          encode(extensions.digest('fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001', 'sha256'), 'hex'),
          'keys are stored as SHA-256 hashes');
select throws_ok($$
  insert into public.api_keys (api_client_id, name, prefix, key_hash, scopes)
  values ('a0000000-0000-0000-0000-0000000000a1', 'Bad', 'fz_live_aaaaaaaa', repeat('a', 64), array['admin']) $$,
  '23514', null, 'only known scopes');
select throws_ok($$
  insert into public.api_keys (api_client_id, name, prefix, key_hash, scopes)
  values ('a0000000-0000-0000-0000-0000000000a1', 'Bad', 'fz_live_bbbbbbbb', 'not-a-hash', array['search']) $$,
  '23514', null, 'the hash must be a SHA-256 hex digest');
select throws_ok($$
  insert into public.api_subscriptions (api_client_id, plan_id, currency, monthly_fee, included_requests,
                                        overage_per_1000, booking_fee, requests_per_minute, starts_on)
  select 'a0000000-0000-0000-0000-0000000000a1', id, currency, 0, 0, 0, 0, 10, current_date
  from public.api_plans where code = 'api-pro' $$,
  '23505', null, 'a client has at most one current plan');
select throws_ok($$
  update public.api_clients set status = 'suspended' where id = 'a0000000-0000-0000-0000-0000000000a1' $$,
  '23514', null, 'suspension needs a reason');

-- ----------------------------------------------------------------- webhooks --
insert into public.webhook_endpoints (id, api_client_id, url, events, secret_enc) values
  ('a0000000-0000-0000-0000-0000000000e1', 'a0000000-0000-0000-0000-0000000000a1', 'https://hooks.shop.test/a',
   array['booking.ticketed'], 'x'),
  ('a0000000-0000-0000-0000-0000000000e2', 'a0000000-0000-0000-0000-0000000000a1', 'https://hooks.shop.test/b',
   array['booking.ticketed', 'booking.cancelled'], 'x'),
  ('a0000000-0000-0000-0000-0000000000e3', 'a0000000-0000-0000-0000-0000000000a1', 'https://hooks.shop.test/c',
   array['booking.ticketed'], 'x');
update public.webhook_endpoints set status = 'disabled' where id = 'a0000000-0000-0000-0000-0000000000e3';
select throws_ok($$
  insert into public.webhook_endpoints (api_client_id, url, events, secret_enc)
  values ('a0000000-0000-0000-0000-0000000000a1', 'https://x.test', array['booking.anything'], 'x') $$,
  '23514', null, 'only known event types');

insert into public.bookings (id, tenant_id, sales_channel, customer_id, provider_id, provider_code, supplier_offer_ref,
                             currency, total_amount, contact_email, offer_expires_at, partner_id, api_client_id,
                             downstream_reference)
values ('a0000000-0000-0000-0000-0000000000b9', '00000000-0000-0000-0000-000000000001', 'api',
        'a0000000-0000-0000-0000-0000000000c1', '20000000-0000-0000-0000-000000000001', 'mock', 'OFF-1', 'GBP', 250,
        'x@shop.test', now() + interval '20 minutes', '30000000-0000-0000-0000-000000000001',
        'a0000000-0000-0000-0000-0000000000a1', 'SHOP-77');
select is((select count(*)::int from public.webhook_events where booking_id = 'a0000000-0000-0000-0000-0000000000b9'), 0,
  'creating a booking is not an event');
update public.bookings set status = 'payment_authorised' where id = 'a0000000-0000-0000-0000-0000000000b9';
update public.bookings set status = 'supplier_booking' where id = 'a0000000-0000-0000-0000-0000000000b9';
update public.bookings set status = 'confirmed', confirmed_at = now() where id = 'a0000000-0000-0000-0000-0000000000b9';
update public.bookings set status = 'ticketed', ticketed_at = now() where id = 'a0000000-0000-0000-0000-0000000000b9';
select is((select string_agg(event_type || ':' || (payload->'data'->>'client_reference'), ',' order by event_type)
           from public.webhook_events where booking_id = 'a0000000-0000-0000-0000-0000000000b9'),
          'booking.confirmed:SHOP-77,booking.ticketed:SHOP-77', 'status changes become events with the client''s reference');
select is((select array_agg(endpoint_id::text order by endpoint_id) from public.webhook_deliveries d
           join public.webhook_events e on e.id = d.event_id where e.booking_id = 'a0000000-0000-0000-0000-0000000000b9'),
          array['a0000000-0000-0000-0000-0000000000e1', 'a0000000-0000-0000-0000-0000000000e2'],
          'delivered to active endpoints subscribed to the event');
update public.bookings set status = 'cancel_requested' where id = 'a0000000-0000-0000-0000-0000000000b9';
update public.bookings set status = 'cancelled', cancelled_at = now() where id = 'a0000000-0000-0000-0000-0000000000b9';
select is((select count(*)::int from public.webhook_deliveries d join public.webhook_events e on e.id = d.event_id
           where e.booking_id = 'a0000000-0000-0000-0000-0000000000b9' and e.event_type = 'booking.cancelled'), 1,
  'each endpoint gets only its events');

-- -------------------------------------------------------------------- bills --
insert into public.api_bills (id, api_client_id, partner_id, period_from, period_to, due_date, currency,
                              subscription_fee, requests, billable_requests, request_fees, bookings, booking_fees, total)
values ('a0000000-0000-0000-0000-0000000000f1', 'a0000000-0000-0000-0000-0000000000a1',
        '30000000-0000-0000-0000-000000000001', '2026-01-01', '2026-01-31', current_date + 14, 'GBP', 99, 100, 0, 0,
        0, 0, 99);
select throws_ok($$
  update public.api_bills set total = 1, subscription_fee = 1 where id = 'a0000000-0000-0000-0000-0000000000f1' $$,
  '42501', null, 'API bill amounts cannot change');
select throws_ok($$ delete from public.api_bills where id = 'a0000000-0000-0000-0000-0000000000f1' $$,
  '42501', 'api_bills is append-only: DELETE is not allowed', 'API bills cannot be deleted');

-- ---------------------------------------------------------------------- RLS --
select pg_temp.act_as('10000000-0000-0000-0000-000000000007');   -- Skyline owner
select is((select count(*)::int from public.api_clients
            where id = 'a0000000-0000-0000-0000-0000000000a1'
               or partner_id <> '30000000-0000-0000-0000-000000000001'), 1,
  'a partner owner reads their own API clients, and no other partner''s');
select throws_ok($$ select key_hash from public.api_keys $$, '42501', null,
  'key hashes are not readable by signed-in users');
select throws_ok($$ select secret_enc from public.webhook_endpoints $$, '42501', null,
  'webhook secrets are not readable by signed-in users');
select pg_temp.act_as('10000000-0000-0000-0000-000000000008');   -- Skyline travel agent
select is((select count(*)::int from public.api_clients) + (select count(*)::int from public.api_bills), 0,
  'travel agents read no API set-up or bills');

select * from finish();
rollback;
