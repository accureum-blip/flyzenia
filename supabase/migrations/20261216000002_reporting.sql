-- Phase 7 (migration 017): reporting schema. One row per booking with its attribution and commercial
-- snapshot, for sales, supplier and partner reports. Backend only: not granted to API roles, and the
-- report endpoints apply each caller's scope.

create schema if not exists reporting;
revoke all on schema reporting from public, anon, authenticated;

create or replace view reporting.booking_facts as
select
  b.id as booking_id, b.reference, b.tenant_id, b.sales_channel::text as channel, b.status::text as status,
  b.partner_id, p.partner_code, coalesce(p.trading_name, p.legal_name) as partner_name,
  p.partner_type::text as partner_type,
  b.branch_id, br.name as branch_name, b.team_id, b.booked_by_user_id,
  coalesce(u.full_name, u.email::text) as booked_by_name, b.customer_id, c.full_name as customer_name,
  b.corporate_employee_id, b.reseller_path, b.provider_id, b.provider_code,
  b.currency, b.created_at, b.confirmed_at, b.ticketed_at, b.cancelled_at,
  (select count(*) from public.booking_passengers x where x.booking_id = b.id)::int as passengers,
  (select min(i.departure_at) from public.booking_items i where i.booking_id = b.id) as departure_at,
  (select string_agg(i.origin || '-' || i.destination, ' / ' order by i.sequence)
     from public.booking_items i where i.booking_id = b.id) as route,
  s.supplier_currency, s.supplier_amount, s.base_amount, s.discount_amount, s.markup_amount, s.fees_amount,
  s.reseller_markup_amount, s.agency_markup_amount, s.commission_amount, s.total_amount,
  s.total_amount - s.agency_markup_amount as net_amount,
  (select pm.method::text from public.payments pm where pm.booking_id = b.id
     order by pm.created_at desc limit 1) as payment_method,
  coalesce((select sum(r.amount) from public.refunds r where r.booking_id = b.id and r.status = 'succeeded'), 0)
    as refunded_amount
from public.bookings b
join public.booking_commercial_snapshots s on s.booking_id = b.id
left join public.b2b_partners p on p.id = b.partner_id
left join public.b2b_branches br on br.id = b.branch_id
left join public.user_profiles u on u.id = b.booked_by_user_id
left join public.customers c on c.id = b.customer_id;

comment on view reporting.booking_facts is
  'One row per booking with attribution and the commercial snapshot (blueprint §15). Backend only.';
