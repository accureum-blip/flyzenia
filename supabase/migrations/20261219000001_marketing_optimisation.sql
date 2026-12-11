-- Phase 10: marketing integrations & optimisation (blueprint P7, §11).
-- * Marketing channels (metasearch, affiliates) with a master switch and scoped switches per brand and airport.
--   They are configured independently of inventory providers: nothing here references flight_api_providers.
-- * Signed deeplinks / campaign links record clicks; bookings inside the attribution window are credited to the
--   last click, and ticketing / cancellation of attributed bookings are recorded as attribution events with cost.
-- * Provider performance scores computed from health logs drive "performance" routing (pause weak providers,
--   rank the rest).

-- ----------------------------------------------------------------- channels --
create table public.marketing_channels (
  id                  uuid primary key default gen_random_uuid(),
  code                text not null unique check (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name                text not null check (char_length(name) between 2 and 80),
  kind                text not null check (kind in ('metasearch', 'affiliate', 'campaign')),
  is_enabled          boolean not null default false,               -- master switch
  -- configuration (blueprint "marketing_channel_configs")
  feed_token_prefix   text unique check (feed_token_prefix ~ '^mkt_[a-z0-9]{8}$'),
  feed_token_hash     text check (feed_token_hash ~ '^[0-9a-f]{64}$'),
  feed_requests_per_minute int not null default 120 check (feed_requests_per_minute between 1 and 100000),
  max_offers          int not null default 20 check (max_offers between 1 and 100),
  cpa_percent         numeric(5,2) not null default 0 check (cpa_percent between 0 and 50),  -- cost per ticketed booking
  attribution_days    int not null default 30 check (attribution_days between 1 and 90),
  notes               text check (char_length(notes) <= 500),
  created_by          uuid references public.user_profiles(id),
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  check ((feed_token_prefix is null) = (feed_token_hash is null))
);
create trigger marketing_channels_updated_at before update on public.marketing_channels
  for each row execute function app.set_updated_at();

-- Scoped switches. A channel serves a brand only when the brand is switched on explicitly; an airport switched
-- off excludes searches from or to it. Any applicable "off" wins.
create table public.marketing_channel_scopes (
  id           uuid primary key default gen_random_uuid(),
  channel_id   uuid not null references public.marketing_channels(id) on delete cascade,
  scope_type   text not null check (scope_type in ('tenant', 'airport')),
  scope_value  text not null,
  is_enabled   boolean not null,
  created_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  unique (channel_id, scope_type, scope_value),
  check (scope_type <> 'airport' or scope_value ~ '^[A-Z]{3}$'),
  check (scope_type <> 'tenant' or scope_value ~ '^[0-9a-f-]{36}$')
);

create table public.marketing_campaigns (
  id           uuid primary key default gen_random_uuid(),
  channel_id   uuid not null references public.marketing_channels(id) on delete cascade,
  code         text not null check (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name         text not null check (char_length(name) between 2 and 80),
  starts_on    date,
  ends_on      date,
  is_active    boolean not null default true,
  created_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  unique (channel_id, code),
  check (ends_on is null or starts_on is null or ends_on >= starts_on)
);

-- ------------------------------------------------------------- attribution --
create table public.marketing_attribution_events (
  id            uuid primary key default gen_random_uuid(),
  event_type    text not null check (event_type in ('click', 'booking', 'conversion', 'cancellation')),
  channel_id    uuid not null references public.marketing_channels(id),
  campaign_id   uuid references public.marketing_campaigns(id),
  tenant_id     uuid not null references public.tenants(id),
  click_id      uuid references public.marketing_attribution_events(id),   -- the click a later event belongs to
  booking_id    uuid references public.bookings(id),
  offer_id      uuid,
  currency      char(3),
  amount        numeric(18,2),             -- booking total (booking, conversion, cancellation)
  cost          numeric(18,2),             -- channel cost (conversion: CPA at that time)
  landing_path  text check (char_length(landing_path) <= 300),
  ip_hash       text,                      -- sha256 of the visitor address (no raw IPs kept)
  user_agent    text check (char_length(user_agent) <= 300),
  occurred_at   timestamptz not null default now(),
  check ((event_type = 'click') = (click_id is null)),
  check (event_type = 'click' or booking_id is not null)
);
create index marketing_events_channel on public.marketing_attribution_events (channel_id, occurred_at);
create index marketing_events_booking on public.marketing_attribution_events (booking_id) where booking_id is not null;
create trigger marketing_events_immutable before update or delete on public.marketing_attribution_events
  for each row execute function app.prevent_mutation();

alter table public.bookings
  add column marketing_channel_id uuid references public.marketing_channels(id),
  add column marketing_campaign_id uuid references public.marketing_campaigns(id),
  add column marketing_click_id uuid references public.marketing_attribution_events(id);
create index bookings_marketing on public.bookings (marketing_channel_id, created_at) where marketing_channel_id is not null;

alter table public.search_requests add column marketing_channel_id uuid references public.marketing_channels(id);

-- Ticketing and cancellation of attributed bookings become attribution events (cost = CPA % of the total).
create or replace function app.record_marketing_conversion()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  b record;
  kind text;
begin
  kind := case new.to_status::text when 'ticketed' then 'conversion' when 'cancelled' then 'cancellation' end;
  if kind is null then
    return new;
  end if;
  select bk.id, bk.tenant_id, bk.currency, bk.total_amount, bk.marketing_channel_id, bk.marketing_campaign_id,
         bk.marketing_click_id, c.cpa_percent
    into b from public.bookings bk left join public.marketing_channels c on c.id = bk.marketing_channel_id
   where bk.id = new.booking_id;
  if b.marketing_click_id is null then
    return new;
  end if;
  insert into public.marketing_attribution_events
    (event_type, channel_id, campaign_id, tenant_id, click_id, booking_id, currency, amount, cost)
  values (kind, b.marketing_channel_id, b.marketing_campaign_id, b.tenant_id, b.marketing_click_id, b.id, b.currency,
          b.total_amount,
          case when kind = 'conversion' then round(b.total_amount * b.cpa_percent / 100, 2) else 0 end);
  return new;
end $$;
create trigger booking_status_marketing after insert on public.booking_status_history
  for each row execute function app.record_marketing_conversion();

-- ------------------------------------------------------ provider performance --
-- One row: how search and booking choose among eligible providers.
create table public.provider_routing_settings (
  id                  boolean primary key default true check (id),
  mode                text not null default 'priority' check (mode in ('priority', 'performance')),
  window_minutes      int not null default 60 check (window_minutes between 5 and 1440),
  min_calls           int not null default 20 check (min_calls between 1 and 10000),
  pause_below         numeric(4,3) not null default 0.5 check (pause_below between 0 and 1),
  degraded_below      numeric(4,3) not null default 0.9 check (degraded_below between 0 and 1),
  latency_target_ms   int not null default 3000 check (latency_target_ms between 100 and 60000),
  updated_by          uuid references public.user_profiles(id),
  updated_at          timestamptz not null default now(),
  check (pause_below <= degraded_below)
);
insert into public.provider_routing_settings default values;

create table public.provider_scores (
  provider_id      uuid primary key references public.flight_api_providers(id) on delete cascade,
  window_minutes   int not null,
  calls            int not null,
  search_calls     int not null,
  search_success   numeric(5,4),
  book_calls       int not null,
  book_success     numeric(5,4),
  success_rate     numeric(5,4),
  p95_latency_ms   int,
  score            numeric(5,2),                     -- 0..100; null when there is too little data
  status           text not null check (status in ('unknown', 'healthy', 'degraded', 'paused')),
  computed_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------- RLS --
alter table public.marketing_channels enable row level security;
alter table public.marketing_channel_scopes enable row level security;
alter table public.marketing_campaigns enable row level security;
alter table public.marketing_attribution_events enable row level security;
alter table public.provider_routing_settings enable row level security;
alter table public.provider_scores enable row level security;
grant select on public.marketing_channel_scopes, public.marketing_campaigns, public.marketing_attribution_events,
                public.provider_routing_settings, public.provider_scores to authenticated;
-- Channels hold the feed token hash: signed-in users read them through the API only.

create policy marketing_scopes_read on public.marketing_channel_scopes for select to authenticated
  using ((select app.has_permission('marketing.manage')));
create policy marketing_campaigns_read on public.marketing_campaigns for select to authenticated
  using ((select app.has_permission('marketing.manage')));
create policy marketing_events_read on public.marketing_attribution_events for select to authenticated
  using ((select app.has_permission('marketing.manage')) or (select app.has_permission('reports.read')));
create policy provider_routing_settings_read on public.provider_routing_settings for select to authenticated
  using ((select app.has_permission('providers.read')));
create policy provider_scores_read on public.provider_scores for select to authenticated
  using ((select app.has_permission('providers.read')));
