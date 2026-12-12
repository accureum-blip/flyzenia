-- Known gaps for Phases 6–10 (see docs/IMPLEMENTATION_PLAN.md).

-- Phase 6: route- and carrier-specific reseller margins. Each override is
-- {carrier?, origin?, destination?, markup_percent, markup_fixed}; the most specific match wins over the base terms.
alter table public.b2b_reseller_terms
  add column overrides jsonb not null default '[]'
    check (jsonb_typeof(overrides) = 'array' and jsonb_array_length(overrides) <= 50);

-- Phase 7: credit notes. Finance credit (part of) an invoice, or void what is left of it. A credit note reduces
-- the partner's credit used and is applied to its own invoice before payments; like invoices it is immutable.
alter type public.b2b_funds_kind add value if not exists 'credit_note';
create sequence public.credit_note_number_seq;
create table public.credit_notes (
  id                    uuid primary key default gen_random_uuid(),
  credit_note_number    text not null unique default ('CN-' || lpad(nextval('public.credit_note_number_seq')::text, 6, '0')),
  tenant_id             uuid not null references public.tenants(id),
  partner_id            uuid not null references public.b2b_partners(id),
  invoice_id            uuid not null references public.invoices(id),
  currency              char(3) not null,
  amount                numeric(18,4) not null check (amount > 0),
  reason                text not null check (char_length(reason) between 5 and 500),
  voids_invoice         boolean not null default false,
  funds_transaction_id  uuid unique references public.b2b_funds_transactions(id),
  created_by            uuid references public.user_profiles(id),
  created_at            timestamptz not null default now()
);
create index credit_notes_invoice on public.credit_notes (invoice_id);
create index credit_notes_partner on public.credit_notes (partner_id, created_at);
create trigger credit_notes_immutable before update or delete on public.credit_notes
  for each row execute function app.prevent_mutation();
alter table public.credit_notes enable row level security;   -- API only

-- Phase 7: chargebacks from the payment provider's webhook (each event processed once), and recovery of a lost
-- chargeback from the partner whose customer it was (debited from the partner's wallet).
create table public.payment_webhook_events (
  id            uuid primary key default gen_random_uuid(),
  gateway       text not null,
  event_id      text not null check (char_length(event_id) between 1 and 200),
  event_type    text not null,
  payload       jsonb not null,
  outcome       text not null default 'processed' check (outcome in ('processed', 'ignored', 'failed')),
  detail        text,
  received_at   timestamptz not null default now(),
  unique (gateway, event_id)
);
alter table public.payment_webhook_events enable row level security;   -- API only
alter table public.payment_disputes
  add column source text not null default 'manual' check (source in ('manual', 'webhook')),
  add column recovered_at timestamptz,
  add column recovered_by uuid references public.user_profiles(id),
  add column recovery_funds_transaction_id uuid references public.b2b_funds_transactions(id),
  add constraint payment_disputes_recovery check (recovered_at is null or status = 'lost');

-- Phase 7: saved reports, optionally emailed to their owner every week (Monday) or month (1st). A report runs
-- with its owner's current permissions; one the owner can no longer run is skipped and its error kept.
create table public.saved_reports (
  id             uuid primary key default gen_random_uuid(),
  owner_user_id  uuid not null references public.user_profiles(id) on delete cascade,
  name           text not null check (char_length(name) between 2 and 120),
  report         text not null check (report in ('sales', 'suppliers', 'partner_sales', 'brand_sales')),
  params         jsonb not null default '{}' check (jsonb_typeof(params) = 'object'),
  date_range     text not null default 'last_month'
                   check (date_range in ('last_7_days', 'last_30_days', 'month_to_date', 'last_month')),
  schedule       text not null default 'none' check (schedule in ('none', 'weekly', 'monthly')),
  last_sent_at   timestamptz,
  last_scheduled_for date,          -- the day the schedule last sent it (at most once per day)
  last_error     text,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index saved_reports_owner on public.saved_reports (owner_user_id, created_at);
create index saved_reports_scheduled on public.saved_reports (schedule) where schedule <> 'none';
create trigger saved_reports_updated_at before update on public.saved_reports
  for each row execute function app.set_updated_at();
alter table public.saved_reports enable row level security;   -- API only

-- ------------------------------------------------------------------ Phase 8: certificate status --
-- The edge asks the API before issuing a certificate (tls_requested_at); a daily job connects to the domain and
-- records the certificate's expiry, or why the handshake failed, so brands can see their storefront is secure.
alter table public.tenant_domains
  add column if not exists tls_requested_at timestamptz,
  add column if not exists cert_checked_at timestamptz,
  add column if not exists cert_expires_at timestamptz,
  add column if not exists cert_issuer text check (char_length(cert_issuer) <= 200),
  add column if not exists cert_error text check (char_length(cert_error) <= 300);

-- ------------------------------------------------------------- Phase 8: brand supplier choice --
-- Brand admins may switch platform-approved suppliers off (or re-order them) for their own storefront. Their rows
-- are marked brand_managed; a tenant row set by platform staff stays locked to the brand.
alter table public.provider_channel_settings
  add column if not exists brand_managed boolean not null default false,
  add constraint provider_channel_settings_brand_scope check (not brand_managed or scope_type = 'tenant');

-- ------------------------------------------------------------------ Phase 9: sandbox (test) keys --
-- Test keys (fz_test_…) search the mock supplier only and book into a separate sandbox: nothing is paid, ticketed
-- with an airline, metered or billed. Sandbox bookings still raise webhooks (livemode false).
alter table public.api_keys
  add column if not exists environment text not null default 'live' check (environment in ('live', 'test'));
alter table public.api_keys drop constraint if exists api_keys_prefix_check;
alter table public.api_keys add constraint api_keys_prefix_check check (prefix ~ ('^fz_' || environment || '_[a-z0-9]{8}$'));

create sequence if not exists public.api_sandbox_booking_seq;
create table public.api_sandbox_bookings (
  id                  uuid primary key default gen_random_uuid(),
  api_client_id       uuid not null references public.api_clients(id) on delete cascade,
  reference           text not null unique default 'TEST' || lpad(nextval('public.api_sandbox_booking_seq')::text, 6, '0'),
  client_reference    text check (char_length(client_reference) <= 60),
  status              text not null default 'pending_payment'
                        check (status in ('pending_payment', 'payment_failed', 'ticketed', 'cancelled', 'expired')),
  currency            char(3) not null,
  total_amount        numeric(14,2) not null check (total_amount > 0),
  contact_email       text not null check (char_length(contact_email) <= 254),
  items               jsonb not null,
  passengers          jsonb not null,
  payment_method      text check (payment_method in ('wallet', 'credit', 'card')),
  payment_deadline    timestamptz not null,
  created_at          timestamptz not null default now(),
  ticketed_at         timestamptz,
  cancelled_at        timestamptz,
  cancellation_reason text check (char_length(cancellation_reason) <= 300)
);
create index api_sandbox_bookings_client on public.api_sandbox_bookings (api_client_id, created_at desc);
alter table public.api_sandbox_bookings enable row level security;

-- --------------------------------------------------------- Phase 9: webhook ordering and auto-disable --
-- Every event gets a global sequence number (in the payload, so receivers can order). A delivery waits while an
-- earlier event for the same booking is still pending for the same endpoint. Endpoints whose deliveries keep
-- failing for good are disabled automatically, and the client is told.
create sequence if not exists public.webhook_event_seq;
alter table public.webhook_events
  add column if not exists sequence bigint not null default nextval('public.webhook_event_seq'),
  add column if not exists livemode boolean not null default true,
  add column if not exists sandbox_booking_id uuid references public.api_sandbox_bookings(id) on delete cascade;
create index if not exists webhook_events_booking_seq
  on public.webhook_events (coalesce(booking_id, sandbox_booking_id), sequence);
alter table public.webhook_endpoints
  add column if not exists consecutive_failures int not null default 0 check (consecutive_failures >= 0),
  add column if not exists disabled_reason text check (char_length(disabled_reason) <= 300),
  add column if not exists disabled_at timestamptz;

create or replace function app.queue_api_webhooks()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  b record;
  ev text;
  eid uuid := gen_random_uuid();
  seq bigint := nextval('public.webhook_event_seq');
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
  insert into public.webhook_events (id, api_client_id, event_type, booking_id, sequence, payload)
  values (eid, b.api_client_id, ev, b.id, seq, jsonb_build_object(
    'id', eid, 'type', ev, 'created_at', now(), 'sequence', seq, 'livemode', true,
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

-- ------------------------------------------------------------ Phase 9: partner API access requests --
-- Partner admins ask for a new API client or a plan change; platform staff approve (which creates the client or
-- changes the plan) or decline with a note.
create table public.api_access_requests (
  id              uuid primary key default gen_random_uuid(),
  tenant_id       uuid not null references public.tenants(id),
  partner_id      uuid not null references public.b2b_partners(id) on delete cascade,
  kind            text not null check (kind in ('new_client', 'plan_change')),
  api_client_id   uuid references public.api_clients(id) on delete cascade,
  plan_code       text not null check (plan_code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  client_name     text check (char_length(client_name) between 2 and 80),
  contact_email   text check (char_length(contact_email) <= 254),
  note            text check (char_length(note) <= 1000),
  status          text not null default 'pending' check (status in ('pending', 'approved', 'declined', 'withdrawn')),
  decision_note   text check (char_length(decision_note) <= 500),
  decided_by      uuid references public.user_profiles(id),
  decided_at      timestamptz,
  requested_by    uuid references public.user_profiles(id),
  created_at      timestamptz not null default now(),
  check ((kind = 'new_client') = (api_client_id is null)),
  check (kind <> 'new_client' or (client_name is not null and contact_email is not null)),
  check ((status = 'pending') = (decided_at is null))
);
create index api_access_requests_pending on public.api_access_requests (created_at) where status = 'pending';
create unique index api_access_requests_one_open_change on public.api_access_requests (api_client_id)
  where status = 'pending' and kind = 'plan_change';
alter table public.api_access_requests enable row level security;

-- --------------------------------------------------------- Phase 10: brands opt in and out of channels --
-- Staff may open a channel to brands (brand_self_serve): a brand can then switch it on for itself. A brand can always
-- switch a channel off for itself, even one staff switched on for it. Staff switching a brand off always wins.
alter table public.marketing_channels
  add column if not exists brand_self_serve boolean not null default false;
create table public.marketing_brand_choices (
  channel_id  uuid not null references public.marketing_channels(id) on delete cascade,
  tenant_id   uuid not null references public.tenants(id) on delete cascade,
  opted_in    boolean not null,
  updated_by  uuid references public.user_profiles(id),
  updated_at  timestamptz not null default now(),
  primary key (channel_id, tenant_id)
);
alter table public.marketing_brand_choices enable row level security;

-- --------------------------------------------------------------- Phase 10: marketing cost in the ledger --
-- Conversion costs (CPA) are accrued daily to the platform ledger: Dr marketing_expense / Cr marketing_payable.
create table public.marketing_cost_postings (
  event_id               uuid primary key references public.marketing_attribution_events(id),
  ledger_transaction_id  uuid not null references public.ledger_transactions(id),
  posted_at              timestamptz not null default now()
);
alter table public.marketing_cost_postings enable row level security;

-- ------------------------------------------------- Phase 10: price competitiveness and look-to-book --
alter table public.provider_scores
  add column if not exists contested_offers int not null default 0,
  add column if not exists price_wins int not null default 0,
  add column if not exists price_win_rate numeric(5,4),
  add column if not exists bookings int not null default 0,
  add column if not exists look_to_book numeric(12,1);
