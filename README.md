# Flyzenia

Unified travel commerce platform: B2C, B2B agencies, wholesalers/resellers, corporate travel,
white-label storefronts and API distribution on one shared booking core.
See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

| Path | What |
|---|---|
| `supabase/` | Postgres schema (SQL migrations = source of truth), RLS policies, dev seed, pgTAP tests |
| `services/api/` | FastAPI backend + Celery workers (Python 3.12, uv) |
| `apps/storefront/` | Next.js B2C + white-label storefront (tenant resolved from host), port 3000 |
| `apps/console/` | Next.js admin / partner / corporate console, port 3001 |
| `packages/api-client/` | TypeScript client generated from the API's OpenAPI document |
| `packages/web-core/` | Shared Supabase session + API helpers for the Next.js apps |
| `infra/` | Docker Compose for local Redis / API / workers |

## Prerequisites

Docker, Node 22+, pnpm 9 (`npm i -g pnpm@9`), uv (`brew install uv`). The Supabase CLI is a dev dependency.

## Run locally

```bash
pnpm install
pnpm db:start                                       # Supabase: migrations + seed; prints URLs and keys
docker compose -f infra/docker-compose.yml up -d redis

cd services/api && cp .env.example .env && uv sync
uv run uvicorn app.main:app --reload --port 8000    # http://127.0.0.1:8000/docs
# With JOBS_MODE=celery (production-like), also run:
uv run celery -A app.workers.celery_app worker -l info
uv run celery -A app.workers.celery_app beat -l info    # expiry, recovery and email sweepers

# each app: copy .env.example to .env.local and set NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY from `pnpm db:status`
pnpm dev:storefront                                 # http://localhost:3000  (demo brand: http://demo.localhost:3000)
pnpm dev:console                                    # http://localhost:3001
```

Seeded users (password `Password123!`, local only):

| Email | Account |
|---|---|
| admin@flyzenia.local | Super Admin (platform) |
| ops@flyzenia.local | Operations Admin (platform) |
| customer@flyzenia.local | B2C customer |
| brandadmin@demo.local | Brand admin of the `demo-brand` white-label tenant |
| shopper@demo.local | Customer of `demo-brand` |

Studio: http://127.0.0.1:54323 · Mail (booking emails land here): http://127.0.0.1:54324

### Development supplier and payments

Flights come from a deterministic **mock supplier** (any 3-letter codes; fictional carriers) and payments
from a **mock gateway**. Both sit behind interfaces (`app/suppliers/base.py`, `app/modules/payments/gateway.py`)
that real providers implement.

| Input | Effect |
|---|---|
| card token `tok_visa` / `tok_decline` / `tok_insufficient_funds` | approved / declined / declined |
| origin or destination `DRF` | price rises 7% on re-validation (price-change flow) |
| destination `ERR` | supplier unavailable (5 in a row opens the circuit breaker for 30 s) |
| passenger family name `Soldout` | supplier rejects the booking; payment is voided |
| passenger family name `Flaky` | first supplier attempt fails transiently; the job retries |
| fare brand `Saver` / `Flex` | cancellation refunds taxes only / total minus 50 USD per passenger |

## Tests

```bash
pnpm db:test                                  # pgTAP: RLS / tenant isolation
cd services/api && uv run pytest              # unit + integration (needs db:start and Redis)
pnpm -r typecheck && pnpm -r lint
```

## Conventions

- **Schema changes**: `pnpm exec supabase migration new <name>`, write SQL, `pnpm db:reset`. Enable RLS on every new
  table and add pgTAP tests for its policies. Reference data every environment needs goes in migrations, not `seed.sql`.
- **Writes** go through the API only. The API checks permissions, then writes in its system context (`uow.system()`)
  and records an audit entry. Reads for signed-in users run as `authenticated` so RLS applies.
- **State-changing endpoints** that clients may retry take an `Idempotency-Key` header (`run_idempotent`).
- **API contract changes**: run `pnpm gen:api-client` and commit the result (CI checks for drift).

## Cloud setup (per environment)

1. Create a Supabase project (staging, production). In Auth → Hooks, enable the **Custom Access Token** hook
   → `public.custom_access_token_hook`. Enable TOTP MFA.
2. Add GitHub Environment secrets `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF`, `SUPABASE_DB_PASSWORD`;
   run the *Database migrations* workflow.
3. Deploy `services/api` (Docker image) and the two Next.js apps (`output: standalone`) to the chosen cloud.
   API env: `DATABASE_URL`, `REDIS_URL`, `SUPABASE_URL`, `ENVIRONMENT`, `REQUIRE_MFA_FOR_STAFF=true`.
