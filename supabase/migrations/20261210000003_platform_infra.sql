-- =============================================================================
-- 003 Platform infrastructure: idempotency keys.
-- Backend-only table: no grants to API roles.
-- =============================================================================

create type public.idempotency_state as enum ('in_progress', 'completed');

create table public.idempotency_keys (
  -- e.g. 'user:<uuid>' or 'api_client:<uuid>' – keys are unique per caller.
  owner            text not null,
  -- the operation, e.g. 'POST /v1/bookings'
  scope            text not null,
  key              text not null check (length(key) between 8 and 255),
  request_hash     text not null,
  state            public.idempotency_state not null default 'in_progress',
  response_status  int,
  response_body    jsonb,
  locked_until     timestamptz not null default now() + interval '2 minutes',
  created_at       timestamptz not null default now(),
  completed_at     timestamptz,
  expires_at       timestamptz not null default now() + interval '24 hours',
  primary key (owner, scope, key)
);
create index idempotency_keys_expiry on public.idempotency_keys (expires_at);

alter table public.idempotency_keys enable row level security;
-- No policies: invisible to anon/authenticated. The backend accesses it in its
-- privileged context. Expired rows are purged by a scheduled worker task.
