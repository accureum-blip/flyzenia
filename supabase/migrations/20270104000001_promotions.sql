-- Promo codes and offers for the platform's own website (Flyzenia B2C). Managed in the console under
-- Commercials > Promotions. Never applied to agents: partner (B2B) bookings, agency desks, white-label agency
-- websites and API clients do not see or use them.
--
-- A promotion with a code is a promo code the customer types at checkout. Without a code it is an offer, applied
-- automatically when the trip matches. Either way the discount comes off the trip price (fare, taxes and fees;
-- not extra seats or bags) and is booked as a promotional discount, so supplier cost and markup are unchanged.
create table public.promotions (
  id                  uuid primary key default gen_random_uuid(),
  tenant_id           uuid not null references public.tenants(id),
  code                text unique check (code ~ '^[A-Z0-9][A-Z0-9-]{2,29}$'),
  name                text not null check (char_length(name) between 2 and 80),
  description         text check (char_length(description) <= 300),
  kind                text not null check (kind in ('percent', 'fixed')),
  value               numeric(18, 4) not null check (value > 0),
  -- Fixed amounts, minimum spend and the cap are in this currency (converted at today's rate for other currencies).
  currency            char(3),
  max_discount        numeric(18, 4) check (max_discount > 0),
  min_spend           numeric(18, 4) check (min_spend > 0),
  products            text[] not null default '{flight,hotel,car,cruise}'
                        check (products <@ array['flight', 'hotel', 'car', 'cruise'] and cardinality(products) > 0),
  origins             text[] not null default '{}',
  destinations        text[] not null default '{}',
  travel_from         date,
  travel_to           date,
  starts_at           timestamptz not null default now(),
  ends_at             timestamptz,
  max_redemptions     int check (max_redemptions > 0),
  per_customer_limit  int default 1 check (per_customer_limit > 0),
  first_booking_only  boolean not null default false,
  featured            boolean not null default false,
  status              text not null default 'active' check (status in ('active', 'paused')),
  created_by          uuid references public.user_profiles(id),
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  check (kind <> 'percent' or value <= 100),
  check (kind <> 'fixed' or currency is not null),
  check ((min_spend is null and max_discount is null) or currency is not null),
  check (ends_at is null or ends_at > starts_at),
  check (travel_to is null or travel_from is null or travel_to >= travel_from)
);
create trigger promotions_updated_at before update on public.promotions
  for each row execute function app.set_updated_at();
create index promotions_live on public.promotions (tenant_id, status) where status = 'active';

-- One row per booking that used a promotion. A booking that expired or could not be confirmed frees its use.
create table public.promotion_redemptions (
  id            uuid primary key default gen_random_uuid(),
  promotion_id  uuid not null references public.promotions(id),
  booking_id    uuid not null unique references public.bookings(id) on delete cascade,
  tenant_id     uuid not null references public.tenants(id),
  user_id       uuid references public.user_profiles(id),
  email         text not null,
  amount        numeric(18, 4) not null check (amount > 0),
  currency      char(3) not null,
  created_at    timestamptz not null default now()
);
create index promotion_redemptions_promotion on public.promotion_redemptions (promotion_id);
create index promotion_redemptions_customer on public.promotion_redemptions (promotion_id, lower(email));

alter table public.booking_commercial_snapshots
  add column promo_discount_amount numeric(18, 4) not null default 0 check (promo_discount_amount >= 0),
  add column promotion_code text;
-- The total the customer pays is the price less the promotion.
alter table public.booking_commercial_snapshots drop constraint booking_commercial_snapshots_total;
alter table public.booking_commercial_snapshots add constraint booking_commercial_snapshots_total check (
  total_amount = base_amount - discount_amount + markup_amount + fees_amount + reseller_markup_amount
                 + agency_markup_amount + extras_amount - promo_discount_amount);

alter table public.promotions enable row level security;
alter table public.promotion_redemptions enable row level security;
grant select on public.promotions, public.promotion_redemptions to authenticated;
create policy promotions_read on public.promotions for select to authenticated
  using ((select app.has_permission('pricing.read')));
create policy promotion_redemptions_read on public.promotion_redemptions for select to authenticated
  using ((select app.has_permission('pricing.read')));

-- Reports: promotional discounts (platform website) reduce the platform margin.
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
  b.product,
  s.promo_discount_amount
from public.bookings b
join public.booking_commercial_snapshots s on s.booking_id = b.id
left join public.b2b_partners p on p.id = b.partner_id
left join public.b2b_branches br on br.id = b.branch_id
left join public.user_profiles u on u.id = b.booked_by_user_id
left join public.customers c on c.id = b.customer_id;
