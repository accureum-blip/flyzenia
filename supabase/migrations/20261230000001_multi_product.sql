-- =============================================================================
-- Agency CRM part D (docs/AGENCY_CRM.md): one booking pipeline for flights, hotels, cars and cruises.
--
-- Suppliers, pricing rules, searches and bookings carry their product. A hotel, car or cruise booking has one
-- booking item: product_type, the place as a 3-letter location code (origin = destination), start and end in
-- departure_at / arrival_at, and the supplier's description in details. Guests are booking passengers;
-- vouchers are issued through the same step as e-tickets (booking_tickets).
-- =============================================================================

alter table public.flight_api_providers drop constraint flight_api_providers_product_check;
alter table public.flight_api_providers
  add constraint flight_api_providers_product_check check (product in ('flight', 'hotel', 'car', 'cruise'));
alter table public.bookings
  add constraint bookings_product_check check (product in ('flight', 'hotel', 'car', 'cruise'));
alter table public.booking_items
  add constraint booking_items_product_check check (product_type in ('flight', 'hotel', 'car', 'cruise'));
alter table public.pricing_rules
  add constraint pricing_rules_product_check check (product in ('flight', 'hotel', 'car', 'cruise'));
alter table public.search_requests
  add constraint search_requests_product_check check (product in ('flight', 'hotel', 'car', 'cruise'));

create index bookings_product_time on public.bookings (product, created_at desc) where product <> 'flight';

comment on column public.flight_api_providers.product is
  'What the connection sells: flight, hotel, car or cruise (the table keeps its historical name)';

-- Reporting: the product of each booking (new column appended at the end); hotels, cars and cruises show their
-- name and place in the route column.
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
  (select string_agg(case when i.product_type = 'flight' then i.origin || '-' || i.destination
                          else (i.details ->> 'name') || ' (' || i.origin || ')' end, ' / ' order by i.sequence)
     from public.booking_items i where i.booking_id = b.id) as route,
  s.supplier_currency, s.supplier_amount, s.base_amount, s.discount_amount, s.markup_amount, s.fees_amount,
  s.reseller_markup_amount, s.agency_markup_amount, s.commission_amount, s.total_amount,
  s.total_amount - s.agency_markup_amount as net_amount,
  (select pm.method::text from public.payments pm where pm.booking_id = b.id
     order by pm.created_at desc limit 1) as payment_method,
  coalesce((select sum(r.amount) from public.refunds r where r.booking_id = b.id and r.status = 'succeeded'), 0)
    as refunded_amount,
  s.extras_amount,
  b.product
from public.bookings b
join public.booking_commercial_snapshots s on s.booking_id = b.id
left join public.b2b_partners p on p.id = b.partner_id
left join public.b2b_branches br on br.id = b.branch_id
left join public.user_profiles u on u.id = b.booked_by_user_id
left join public.customers c on c.id = b.customer_id;
