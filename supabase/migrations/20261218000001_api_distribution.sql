-- Phase 9: API distribution (blueprint §4.6, §12).
-- API clients are issued to a B2B partner. Their keys are stored only as SHA-256 hashes, carry scopes and may
-- expire or be revoked. Plans set rate limits and prices; usage is metered per day and billed monthly. Booking
-- status changes of API bookings become signed webhook deliveries.

-- -------------------------------------------------------------------- plans --
create table public.api_plans (
  id                  uuid primary key default gen_random_uuid(),
  code                text not null unique check (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name                text not null check (char_length(name) between 2 and 80),
  description         text check (char_length(description) <= 500),
  currency            char(3) not null check (currency ~ '^[A-Z]{3}$'),
  monthly_fee         numeric(18,2) not null check (monthly_fee >= 0),
  included_requests   int not null default 0 check (included_requests >= 0),       -- per month
  overage_per_1000    numeric(18,2) not null default 0 check (overage_per_1000 >= 0),
  booking_fee         numeric(18,2) not null default 0 check (booking_fee >= 0),   -- per ticketed booking
  requests_per_minute int not null check (requests_per_minute between 1 and 100000),
  searches_per_day    int check (searches_per_day between 1 and 10000000),         -- look-to-book cap; null = none
  is_active           boolean not null default true,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
create trigger api_plans_updated_at before update on public.api_plans
  for each row execute function app.set_updated_at();

-- ------------------------------------------------------------------ clients --
create table public.api_clients (
  id             uuid primary key default gen_random_uuid(),
  tenant_id      uuid not null references public.tenants(id),
  partner_id     uuid not null references public.b2b_partners(id),
  customer_id    uuid not null references public.customers(id),   -- the house customer API bookings belong to
  name           text not null check (char_length(name) between 2 and 80),
  contact_email  extensions.citext not null,
  status         text not null default 'active' check (status in ('active', 'suspended')),
  status_reason  text check (char_length(status_reason) <= 300),
  allowed_ips    cidr[],                                           -- null or empty: any address
  created_by     uuid references public.user_profiles(id),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  unique (partner_id, name),
  check (status = 'active' or status_reason is not null)
);
create index api_clients_partner on public.api_clients (partner_id);
create trigger api_clients_updated_at before update on public.api_clients
  for each row execute function app.set_updated_at();

-- Terms are copied from the plan; one open row per client.
create table public.api_subscriptions (
  id                  uuid primary key default gen_random_uuid(),
  api_client_id       uuid not null references public.api_clients(id) on delete cascade,
  plan_id             uuid not null references public.api_plans(id),
  currency            char(3) not null,
  monthly_fee         numeric(18,2) not null check (monthly_fee >= 0),
  included_requests   int not null check (included_requests >= 0),
  overage_per_1000    numeric(18,2) not null check (overage_per_1000 >= 0),
  booking_fee         numeric(18,2) not null check (booking_fee >= 0),
  requests_per_minute int not null check (requests_per_minute >= 1),
  searches_per_day    int,
  starts_on           date not null,
  ends_on             date,
  created_by          uuid references public.user_profiles(id),
  created_at          timestamptz not null default now(),
  check (ends_on is null or ends_on >= starts_on - 1)
);
create unique index api_subscriptions_current on public.api_subscriptions (api_client_id) where ends_on is null;

create table public.api_keys (
  id             uuid primary key default gen_random_uuid(),
  api_client_id  uuid not null references public.api_clients(id) on delete cascade,
  name           text not null check (char_length(name) between 2 and 60),
  prefix         text not null unique check (prefix ~ '^fz_live_[a-z0-9]{8}$'),   -- shown to identify the key
  key_hash       text not null unique check (key_hash ~ '^[0-9a-f]{64}$'),        -- sha256 of the whole key
  scopes         text[] not null check (cardinality(scopes) >= 1
                   and scopes <@ array['search', 'bookings.read', 'bookings.write', 'bookings.cancel']),
  expires_at     timestamptz,
  last_used_at   timestamptz,
  last_used_ip   inet,
  revoked_at     timestamptz,
  revoked_by     uuid references public.user_profiles(id),
  created_by     uuid references public.user_profiles(id),
  created_at     timestamptz not null default now()
);
create index api_keys_client on public.api_keys (api_client_id);

-- Metered usage per client and UTC day (flushed from Redis counters).
create table public.api_usage_daily (
  api_client_id  uuid not null references public.api_clients(id) on delete cascade,
  day            date not null,
  requests       bigint not null default 0 check (requests >= 0),
  searches       bigint not null default 0 check (searches >= 0),
  bookings       bigint not null default 0 check (bookings >= 0),
  rejected       bigint not null default 0 check (rejected >= 0),   -- rate limited or over quota
  updated_at     timestamptz not null default now(),
  primary key (api_client_id, day)
);

alter table public.bookings
  add constraint bookings_api_client_fkey foreign key (api_client_id) references public.api_clients(id);
create index bookings_api_client on public.bookings (api_client_id, created_at desc) where api_client_id is not null;

-- ----------------------------------------------------------------- webhooks --
create table public.webhook_endpoints (
  id             uuid primary key default gen_random_uuid(),
  api_client_id  uuid not null references public.api_clients(id) on delete cascade,
  url            text not null check (url ~ '^https?://[^\s]+$' and char_length(url) <= 500),
  description    text check (char_length(description) <= 200),
  events         text[] not null check (cardinality(events) >= 1 and events <@ array[
                   'booking.confirmed', 'booking.ticketed', 'booking.cancelled', 'booking.failed',
                   'booking.payment_failed', 'booking.expired']),
  secret_enc     text not null,                 -- signing secret, encrypted with the application key
  status         text not null default 'active' check (status in ('active', 'disabled')),
  created_by     uuid references public.user_profiles(id),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index webhook_endpoints_client on public.webhook_endpoints (api_client_id);
create trigger webhook_endpoints_updated_at before update on public.webhook_endpoints
  for each row execute function app.set_updated_at();

create table public.webhook_events (
  id             uuid primary key default gen_random_uuid(),
  api_client_id  uuid not null references public.api_clients(id) on delete cascade,
  event_type     text not null,
  booking_id     uuid references public.bookings(id),
  payload        jsonb not null,
  created_at     timestamptz not null default now()
);
create index webhook_events_client on public.webhook_events (api_client_id, created_at desc);

create table public.webhook_deliveries (
  id               uuid primary key default gen_random_uuid(),
  event_id         uuid not null references public.webhook_events(id) on delete cascade,
  endpoint_id      uuid not null references public.webhook_endpoints(id) on delete cascade,
  status           text not null default 'pending' check (status in ('pending', 'delivered', 'failed')),
  attempts         int not null default 0 check (attempts >= 0),
  next_attempt_at  timestamptz not null default now(),
  locked_until     timestamptz,
  last_status_code int,
  last_error       text check (char_length(last_error) <= 300),
  delivered_at     timestamptz,
  created_at       timestamptz not null default now(),
  unique (event_id, endpoint_id),
  check ((status = 'delivered') = (delivered_at is not null))
);
create index webhook_deliveries_due on public.webhook_deliveries (next_attempt_at) where status = 'pending';

-- Booking status changes of API bookings become events, with one delivery per subscribed active endpoint.
create or replace function app.queue_api_webhooks()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  b record;
  ev text;
  eid uuid := gen_random_uuid();
begin
  ev := case new.to_status::text
          when 'confirmed' then 'booking.confirmed'
          when 'ticketed' then 'booking.ticketed'
          when 'cancelled' then 'booking.cancelled'
          when 'supplier_failed' then 'booking.failed'
          when 'payment_failed' then 'booking.payment_failed'
          when 'expired' then 'booking.expired'
        end;
  if ev is null then
    return new;
  end if;
  select id, reference, api_client_id, currency, total_amount, downstream_reference, supplier_reference
    into b from public.bookings where id = new.booking_id;
  if b.api_client_id is null then
    return new;
  end if;
  insert into public.webhook_events (id, api_client_id, event_type, booking_id, payload)
  values (eid, b.api_client_id, ev, b.id, jsonb_build_object(
    'id', eid, 'type', ev, 'created_at', now(),
    'data', jsonb_build_object(
      'booking_id', b.id, 'reference', b.reference, 'client_reference', b.downstream_reference,
      'status', new.to_status::text, 'previous_status', new.from_status::text, 'reason', new.reason,
      'currency', trim(b.currency), 'total_amount', b.total_amount::text,
      'supplier_reference', b.supplier_reference)));
  insert into public.webhook_deliveries (event_id, endpoint_id)
  select eid, e.id from public.webhook_endpoints e
  where e.api_client_id = b.api_client_id and e.status = 'active' and ev = any(e.events);
  return new;
end $$;
create trigger booking_status_api_webhooks after insert on public.booking_status_history
  for each row execute function app.queue_api_webhooks();

-- -------------------------------------------------------------------- bills --
create sequence public.api_bill_seq start 1001;
create table public.api_bills (
  id                 uuid primary key default gen_random_uuid(),
  bill_number        text not null unique default ('API-' || lpad(nextval('public.api_bill_seq')::text, 6, '0')),
  api_client_id      uuid not null references public.api_clients(id),
  partner_id         uuid not null references public.b2b_partners(id),
  period_from        date not null,
  period_to          date not null,
  issue_date         date not null default (now() at time zone 'utc')::date,
  due_date           date not null,
  currency           char(3) not null,
  subscription_fee   numeric(18,2) not null check (subscription_fee >= 0),
  requests           bigint not null check (requests >= 0),
  billable_requests  bigint not null check (billable_requests between 0 and requests),
  request_fees       numeric(18,2) not null check (request_fees >= 0),
  bookings           int not null check (bookings >= 0),
  booking_fees       numeric(18,2) not null check (booking_fees >= 0),
  total              numeric(18,2) not null,
  details            jsonb not null default '{}',
  status             text not null default 'open' check (status in ('open', 'paid')),
  paid_at            timestamptz,
  paid_reference     text check (char_length(paid_reference) <= 100),
  paid_by            uuid references public.user_profiles(id),
  ledger_transaction_id uuid references public.ledger_transactions(id),
  created_by         uuid references public.user_profiles(id),
  created_at         timestamptz not null default now(),
  unique (api_client_id, period_from),
  check (period_from <= period_to and due_date >= issue_date),
  check (total = subscription_fee + request_fees + booking_fees),
  check ((status = 'paid') = (paid_at is not null))
);
create index api_bills_status on public.api_bills (status, due_date);
create index api_bills_partner on public.api_bills (partner_id, issue_date desc);

-- Same rule as brand bills: append-only, and only open -> paid, once. The guard now names the table it protects.
create or replace function app.tenant_bills_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception '% is append-only: DELETE is not allowed', tg_table_name using errcode = 'insufficient_privilege';
  end if;
  if old.status <> 'open' or new.status <> 'paid'
     or (to_jsonb(new) - array['status', 'paid_at', 'paid_reference', 'paid_by', 'ledger_transaction_id'])
        is distinct from (to_jsonb(old) - array['status', 'paid_at', 'paid_reference', 'paid_by', 'ledger_transaction_id']) then
    raise exception 'a bill can only be marked paid, once' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger api_bills_guard before update or delete on public.api_bills
  for each row execute function app.tenant_bills_guard();

-- ------------------------------------------------------------- permissions --
-- Platform: b2b_manager registers clients. Partner owners and admins manage their own clients' keys and webhooks.
insert into public.role_permissions (role_id, permission_code)
select r.id, x.perm
from (values ('b2b_manager', 'api_clients.manage'), ('partner_owner', 'api_clients.manage'),
             ('partner_admin', 'api_clients.manage')) as x(role_code, perm)
join public.roles r on r.code = x.role_code and r.tenant_id is null
on conflict do nothing;

-- ---------------------------------------------------------------------- RLS --
-- The backend reads these tables as the owner after its own checks. Signed-in users may read the non-secret
-- tables for clients they manage; keys (hashes) and webhook endpoints (secrets) are never readable directly.
alter table public.api_plans enable row level security;
alter table public.api_clients enable row level security;
alter table public.api_subscriptions enable row level security;
alter table public.api_keys enable row level security;
alter table public.api_usage_daily enable row level security;
alter table public.webhook_endpoints enable row level security;
alter table public.webhook_events enable row level security;
alter table public.webhook_deliveries enable row level security;
alter table public.api_bills enable row level security;
grant select on public.api_plans, public.api_clients, public.api_subscriptions, public.api_usage_daily,
                public.api_bills to authenticated;

create or replace function app.can_manage_api_client(p_client uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select app.has_permission('api_clients.manage')
      or exists (select 1 from public.api_clients c where c.id = p_client
                 and app.has_permission('api_clients.manage', 'partner', c.partner_id));
$$;

create policy api_plans_read on public.api_plans for select to authenticated
  using ((select app.has_permission('api_clients.manage')));
create policy api_clients_read on public.api_clients for select to authenticated
  using ((select app.has_permission('api_clients.manage'))
         or app.has_permission('api_clients.manage', 'partner', partner_id));
create policy api_subscriptions_read on public.api_subscriptions for select to authenticated
  using (app.can_manage_api_client(api_client_id));
create policy api_usage_daily_read on public.api_usage_daily for select to authenticated
  using (app.can_manage_api_client(api_client_id));
create policy api_bills_read on public.api_bills for select to authenticated
  using ((select app.has_permission('invoices.read')) or app.can_manage_api_client(api_client_id)
         or app.has_permission('invoices.read', 'partner', partner_id));
