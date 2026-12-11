-- Marketing & optimisation (Phase 10): channel and scope constraints, attribution events are append-only and
-- recorded for ticketing/cancellation of attributed bookings only (with CPA cost), feed token hashes are not
-- readable by signed-in users, and routing settings / scores are staff-only.
begin;
create extension if not exists pgtap with schema extensions;
select plan(15);

create function pg_temp.act_as(p_id uuid) returns void language plpgsql as $$
begin
  reset role;
  perform set_config('request.jwt.claims', json_build_object('sub', p_id, 'role', 'authenticated')::text, true);
  set local role authenticated;
end $$;

-- ---------------------------------------------------------------- channels --
select is((select feed_token_hash from public.marketing_channels where code = 'demo-meta'),
          encode(extensions.digest('mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001', 'sha256'), 'hex'),
          'feed tokens are stored as SHA-256 hashes');
select throws_ok($$ insert into public.marketing_channels (code, name, kind) values ('Bad Code', 'Bad', 'metasearch') $$,
  '23514', null, 'channel codes are lowercase slugs');
select throws_ok($$ insert into public.marketing_channels (code, name, kind, feed_token_prefix)
                    values ('half-token', 'Half', 'metasearch', 'mkt_abcdefgh') $$,
  '23514', null, 'a token prefix needs its hash');
select throws_ok($$ insert into public.marketing_channels (code, name, kind, cpa_percent)
                    values ('greedy', 'Greedy', 'affiliate', 80) $$,
  '23514', null, 'CPA is capped at 50%');
select throws_ok($$ insert into public.marketing_channel_scopes (channel_id, scope_type, scope_value, is_enabled)
                    values ('b0000000-0000-0000-0000-000000000001', 'airport', 'london', false) $$,
  '23514', null, 'airport scopes are IATA codes');
select throws_ok($$ insert into public.marketing_channel_scopes (channel_id, scope_type, scope_value, is_enabled)
                    values ('b0000000-0000-0000-0000-000000000001', 'tenant', '00000000-0000-0000-0000-000000000001',
                            false) $$,
  '23505', null, 'one switch per channel and scope');

-- ------------------------------------------------------------- attribution --
insert into public.marketing_attribution_events (id, event_type, channel_id, campaign_id, tenant_id)
values ('b0000000-0000-0000-0000-0000000000e1', 'click', 'b0000000-0000-0000-0000-000000000001',
        'b0000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-000000000001');
select throws_ok($$ update public.marketing_attribution_events set cost = 1
                    where id = 'b0000000-0000-0000-0000-0000000000e1' $$,
  null, null, 'attribution events are append-only');
select throws_ok($$ insert into public.marketing_attribution_events (event_type, channel_id, tenant_id)
                    values ('conversion', 'b0000000-0000-0000-0000-000000000001',
                            '00000000-0000-0000-0000-000000000001') $$,
  '23514', null, 'non-click events belong to a click and a booking');

insert into public.bookings (id, tenant_id, sales_channel, customer_id, provider_id, provider_code, supplier_offer_ref,
                             currency, total_amount, contact_email, offer_expires_at, marketing_channel_id,
                             marketing_campaign_id, marketing_click_id)
values ('b0000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-000000000001', 'b2c',
        'a0000000-0000-0000-0000-0000000000c1', '20000000-0000-0000-0000-000000000001', 'mock', 'OFF-M1', 'GBP', 333.33,
        'x@shop.test', now() + interval '20 minutes', 'b0000000-0000-0000-0000-000000000001',
        'b0000000-0000-0000-0000-0000000000c1', 'b0000000-0000-0000-0000-0000000000e1'),
       ('b0000000-0000-0000-0000-0000000000b2', '00000000-0000-0000-0000-000000000001', 'b2c',
        'a0000000-0000-0000-0000-0000000000c1', '20000000-0000-0000-0000-000000000001', 'mock', 'OFF-M2', 'GBP', 100,
        'x@shop.test', now() + interval '20 minutes', null, null, null);
update public.bookings set status = 'payment_authorised'
 where id in ('b0000000-0000-0000-0000-0000000000b1', 'b0000000-0000-0000-0000-0000000000b2');
update public.bookings set status = 'supplier_booking'
 where id in ('b0000000-0000-0000-0000-0000000000b1', 'b0000000-0000-0000-0000-0000000000b2');
update public.bookings set status = 'confirmed', confirmed_at = now()
 where id in ('b0000000-0000-0000-0000-0000000000b1', 'b0000000-0000-0000-0000-0000000000b2');
update public.bookings set status = 'ticketed', ticketed_at = now()
 where id in ('b0000000-0000-0000-0000-0000000000b1', 'b0000000-0000-0000-0000-0000000000b2');
select results_eq(
  $$ select event_type, amount, cost, click_id::text from public.marketing_attribution_events
     where booking_id = 'b0000000-0000-0000-0000-0000000000b1' $$,
  $$ values ('conversion'::text, 333.33::numeric(18,2), 6.67::numeric(18,2),
             'b0000000-0000-0000-0000-0000000000e1'::text) $$,
  'ticketing an attributed booking records a conversion with the CPA cost (2%)');
select is((select count(*)::int from public.marketing_attribution_events
           where booking_id = 'b0000000-0000-0000-0000-0000000000b2'), 0,
  'unattributed bookings record nothing');
update public.bookings set status = 'cancel_requested' where id = 'b0000000-0000-0000-0000-0000000000b1';
update public.bookings set status = 'cancelled', cancelled_at = now() where id = 'b0000000-0000-0000-0000-0000000000b1';
select is((select cost from public.marketing_attribution_events
           where booking_id = 'b0000000-0000-0000-0000-0000000000b1' and event_type = 'cancellation'), 0::numeric(18,2),
  'cancellation is recorded without cost');

-- ----------------------------------------------------------------- access --
select pg_temp.act_as('10000000-0000-0000-0000-000000000004');   -- brand admin
select throws_ok($$ select feed_token_hash from public.marketing_channels $$, '42501', null,
  'signed-in users cannot read channels (feed token hashes)');
select is((select count(*)::int from public.marketing_attribution_events), 0,
  'brand staff do not see platform attribution events');
select is((select count(*)::int from public.provider_scores) + (select count(*)::int from public.provider_routing_settings),
  0, 'brand staff do not see routing settings or scores');
select pg_temp.act_as('10000000-0000-0000-0000-000000000018');   -- marketing admin
select ok((select count(*) from public.marketing_attribution_events) >= 3, 'marketing staff see attribution events');

reset role;
select * from finish();
rollback;
