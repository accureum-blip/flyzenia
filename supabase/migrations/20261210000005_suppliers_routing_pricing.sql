-- =============================================================================
-- 005 Suppliers, provider routing, pricing rules, FX rates (blueprint §9.5, §11.1)
--
-- Routing resolution (implemented in the backend, provider_routing module):
--   1. The provider must be globally enabled.
--   2. Collect the settings that apply to the request: channel, tenant,
--      partner type, partner, API client.
--   3. Any applicable setting with is_enabled = false excludes the provider,
--      including for fallback.
--   4. Otherwise the provider needs at least one applicable enabled setting
--      (opt-in per channel); the most specific one supplies the priority.
-- =============================================================================

create type public.provider_scope_type as enum ('channel', 'tenant', 'partner_type', 'partner', 'api_client');

create table public.flight_api_providers (
  id           uuid primary key default gen_random_uuid(),
  code         text not null unique check (code ~ '^[a-z0-9_]{2,40}$'),
  name         text not null,
  adapter      text not null,                       -- backend adapter key, e.g. 'mock'
  product      text not null default 'flight' check (product in ('flight', 'hotel')),
  is_enabled   boolean not null default false,      -- global switch
  timeout_ms   int not null default 8000 check (timeout_ms between 500 and 60000),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create trigger flight_api_providers_updated_at before update on public.flight_api_providers
  for each row execute function app.set_updated_at();

-- Only a reference to a secret-manager entry is stored, never the secret (§14).
create table public.provider_credentials (
  id           uuid primary key default gen_random_uuid(),
  provider_id  uuid not null references public.flight_api_providers(id) on delete cascade,
  environment  text not null check (environment in ('test', 'production')),
  secret_ref   text not null,
  created_at   timestamptz not null default now(),
  rotated_at   timestamptz,
  unique (provider_id, environment)
);

create table public.provider_channel_settings (
  id           uuid primary key default gen_random_uuid(),
  provider_id  uuid not null references public.flight_api_providers(id) on delete cascade,
  scope_type   public.provider_scope_type not null,
  -- channel name / partner type for those scopes, otherwise the uuid as text
  scope_value  text not null,
  is_enabled   boolean not null,
  priority     int not null default 100,            -- lower = preferred
  updated_by   uuid references public.user_profiles(id),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (provider_id, scope_type, scope_value),
  constraint channel_scope_value check (
    scope_type <> 'channel' or scope_value in ('b2c', 'b2b', 'white_label', 'api'))
);
create trigger provider_channel_settings_updated_at before update on public.provider_channel_settings
  for each row execute function app.set_updated_at();

create table public.provider_health_logs (
  id              bigint generated always as identity primary key,
  provider_id     uuid not null references public.flight_api_providers(id) on delete cascade,
  occurred_at     timestamptz not null default now(),
  operation       text not null,                    -- search / price / book / ticket / cancel / retrieve
  success         boolean not null,
  latency_ms      int not null,
  error_code      text,
  correlation_id  text
);
create index provider_health_logs_recent on public.provider_health_logs (provider_id, occurred_at desc);

-- -----------------------------------------------------------------------------
-- Pricing rules (v1: platform/channel/tenant scope; partner scope arrives in Phase 4)
-- For each rule kind the engine picks the single most specific applicable rule:
-- tenant > channel > global, then lowest priority number, then newest.
-- -----------------------------------------------------------------------------
create type public.pricing_rule_kind as enum ('markup', 'service_fee');

create table public.pricing_rules (
  id              uuid primary key default gen_random_uuid(),
  name            text not null,
  kind            public.pricing_rule_kind not null,
  product         text not null default 'flight',
  sales_channel   public.sales_channel,               -- null = any channel
  tenant_id       uuid references public.tenants(id) on delete cascade,  -- null = any tenant
  -- optional matching: {"origin": "LHR", "destination": "JFK", "provider": "mock", "cabin": "economy"}
  conditions      jsonb not null default '{}'::jsonb,
  percent         numeric(7,4) not null default 0 check (percent between -100 and 1000),
  fixed_amount    numeric(18,4) not null default 0,
  currency        char(3) not null default 'USD',     -- currency of fixed_amount
  per_passenger   boolean not null default false,
  priority        int not null default 100,
  effective_from  timestamptz not null default now(),
  effective_to    timestamptz,
  is_active       boolean not null default true,
  created_by      uuid references public.user_profiles(id),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  check (effective_to is null or effective_to > effective_from)
);
create index pricing_rules_lookup on public.pricing_rules (kind, product) where is_active;
create trigger pricing_rules_updated_at before update on public.pricing_rules
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- FX rates: 1 base = rate quote. The rate used is stored on every booking snapshot.
-- -----------------------------------------------------------------------------
create table public.fx_rates (
  base        char(3) not null,
  quote       char(3) not null,
  rate        numeric(20,10) not null check (rate > 0),
  source      text not null,
  valid_from  timestamptz not null default now(),
  primary key (base, quote, valid_from)
);

-- -----------------------------------------------------------------------------
-- RLS
-- -----------------------------------------------------------------------------
alter table public.flight_api_providers      enable row level security;
alter table public.provider_credentials      enable row level security;
alter table public.provider_channel_settings enable row level security;
alter table public.provider_health_logs      enable row level security;
alter table public.pricing_rules             enable row level security;
alter table public.fx_rates                  enable row level security;

grant select on public.flight_api_providers, public.provider_credentials, public.provider_channel_settings,
                public.provider_health_logs, public.pricing_rules, public.fx_rates
  to authenticated;

create policy providers_read on public.flight_api_providers for select to authenticated
  using ((select app.has_permission('providers.read')));
create policy provider_settings_read on public.provider_channel_settings for select to authenticated
  using ((select app.has_permission('providers.read')));
create policy provider_health_read on public.provider_health_logs for select to authenticated
  using ((select app.has_permission('providers.read')));
-- Credential references: supplier managers only. Resellers/partners never (§6.3).
create policy provider_credentials_read on public.provider_credentials for select to authenticated
  using ((select app.has_permission('providers.manage')));

create policy pricing_rules_read on public.pricing_rules for select to authenticated
  using (
    (select app.has_permission('pricing.read'))
    or (tenant_id is not null and app.has_permission('pricing.read', 'tenant', tenant_id))
  );

create policy fx_rates_read on public.fx_rates for select to authenticated using (true);
