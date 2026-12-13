-- Seat and bag extras bought with a flight booking (suppliers that sell them, e.g. Duffel).
-- Extras are sold at the supplier's price converted to the selling currency (no markup): they add to the booking
-- total and to what is owed to the supplier.

alter table public.booking_commercial_snapshots
  add column extras_amount numeric(18,4) not null default 0 check (extras_amount >= 0);
alter table public.booking_commercial_snapshots drop constraint booking_commercial_snapshots_total;
alter table public.booking_commercial_snapshots add constraint booking_commercial_snapshots_total check (
  total_amount = base_amount - discount_amount + markup_amount + fees_amount + reseller_markup_amount
                 + agency_markup_amount + extras_amount);

create table public.booking_extras (
  id                    uuid primary key default gen_random_uuid(),
  booking_id            uuid not null references public.bookings(id) on delete cascade,
  passenger_id          uuid not null references public.booking_passengers(id) on delete cascade,
  kind                  text not null check (kind in ('bag', 'seat')),
  supplier_service_id   text not null check (char_length(supplier_service_id) <= 200),
  description           text not null,
  journey_index         int check (journey_index >= 0),
  segment_index         int check (segment_index >= 0),
  seat                  text check (char_length(seat) <= 8),
  quantity              int not null default 1 check (quantity between 1 and 9),
  supplier_currency     char(3) not null,
  supplier_unit_amount  numeric(18,4) not null check (supplier_unit_amount >= 0),
  currency              char(3) not null,
  unit_amount           numeric(18,4) not null check (unit_amount >= 0),
  amount                numeric(18,4) not null check (amount = unit_amount * quantity),
  created_at            timestamptz not null default now(),
  check (kind <> 'seat' or (seat is not null and quantity = 1 and segment_index is not null)),
  unique (booking_id, supplier_service_id)
);
create index booking_extras_booking on public.booking_extras (booking_id);
-- One seat per passenger per flight, and no seat sold twice on a booking.
create unique index booking_extras_seat_per_passenger on public.booking_extras
  (passenger_id, journey_index, segment_index) where kind = 'seat';
create unique index booking_extras_seat_taken on public.booking_extras
  (booking_id, journey_index, segment_index, seat) where kind = 'seat';

alter table public.booking_extras enable row level security;
grant select on public.booking_extras to authenticated;
create policy booking_extras_read on public.booking_extras for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));

comment on table public.booking_extras is
  'Seats and bags bought with a booking: supplier service id, the agreed supplier price and the selling price.';

-- Reporting: extras are part of the supplier cost. New column appended at the end of the view.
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
    as refunded_amount,
  s.extras_amount
from public.bookings b
join public.booking_commercial_snapshots s on s.booking_id = b.id
left join public.b2b_partners p on p.id = b.partner_id
left join public.b2b_branches br on br.id = b.branch_id
left join public.user_profiles u on u.id = b.booked_by_user_id
left join public.customers c on c.id = b.customer_id;
