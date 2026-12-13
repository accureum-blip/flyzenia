-- Airline schedule changes reported by suppliers (Duffel webhooks; the mock supplier in development).

-- Every verified supplier webhook, once (a repeat is answered "duplicate"). Backend only.
create table public.supplier_webhook_events (
  id           uuid primary key default gen_random_uuid(),
  provider_id  uuid not null references public.flight_api_providers(id) on delete cascade,
  event_id     text not null check (char_length(event_id) <= 200),
  event_type   text not null check (char_length(event_type) <= 120),
  payload      jsonb not null,
  outcome      text check (outcome in ('processed', 'ignored', 'failed')),
  detail       text,
  received_at  timestamptz not null default now(),
  unique (provider_id, event_id)
);
create index supplier_webhook_events_received on public.supplier_webhook_events (received_at desc);
alter table public.supplier_webhook_events enable row level security;

-- A change to a booked itinerary: what the airline removed and what it put in its place, and what was decided.
create table public.booking_schedule_changes (
  id                  uuid primary key default gen_random_uuid(),
  booking_id          uuid not null references public.bookings(id) on delete cascade,
  provider_id         uuid not null references public.flight_api_providers(id),
  supplier_change_id  text not null check (char_length(supplier_change_id) <= 2000),
  status              text not null default 'pending' check (status in ('pending', 'accepted', 'cancelled', 'changed')),
  removed             jsonb not null,
  added               jsonb not null,
  available_actions   text[] not null default '{}',
  detected_at         timestamptz not null default now(),
  resolved_at         timestamptz,
  resolved_by         uuid references public.user_profiles(id) on delete set null,
  customer_notified_at timestamptz,
  unique (provider_id, supplier_change_id),
  check ((status = 'pending') = (resolved_at is null))
);
create index booking_schedule_changes_booking on public.booking_schedule_changes (booking_id);
create index booking_schedule_changes_pending on public.booking_schedule_changes (detected_at) where status = 'pending';

alter table public.booking_schedule_changes enable row level security;
grant select on public.booking_schedule_changes to authenticated;
create policy booking_schedule_changes_read on public.booking_schedule_changes for select to authenticated
  using (exists (select 1 from public.bookings b where b.id = booking_id));

comment on table public.booking_schedule_changes is
  'Airline-initiated itinerary changes from suppliers; accepting one updates the booking items.';
