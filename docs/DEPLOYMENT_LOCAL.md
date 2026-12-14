# Local deployment against hosted Supabase

Use this guide to rehearse a deployment on your own machine before going to AWS
([DEPLOYMENT_AWS.md](DEPLOYMENT_AWS.md)):

- **Hosted Supabase:** the database, Auth and Storage are a real project on supabase.com.
- **Your machine:** everything else (API, Celery worker and scheduler, Redis, a mail catcher, console and
  storefront), all on `localhost`.

This tests what changes when Supabase is hosted rather than started by the CLI:

- applying migrations to a real project;
- the Auth hook and settings;
- API keys and JWT verification;
- pooler connection strings and Storage;
- the production builds of the web apps and Celery (instead of inline jobs).

This is **not** the setup for everyday development or the automated tests. Those use the local Supabase stack
(`pnpm db:start`; see the README).

---

## 1. What runs where

```
 Browser ─► http://localhost:3000            storefront (next start)     ─┐
         ─► http://demo.localhost:3000       same storefront, demo brand  ├─► http://127.0.0.1:8000  API (uvicorn)
         ─► http://localhost:3000/crm        the CRM: storefront forwards ─┤
                                             /crm to the console (:3001)  ─┘          │
                                                                                    ├─► Redis (Docker, :6379) ◄─ Celery worker + beat
         ─► http://localhost:8025            Mailpit (Docker): emails the API sends │
                                                                                    ▼
                                           Supabase project on supabase.com: Postgres (pooler), Auth, Storage
```

| Piece | Local | On AWS (for comparison) |
|---|---|---|
| Database, Auth, Storage | Supabase project (supabase.com) | the same, a separate project |
| API | `uvicorn` on port 8000 | ECS service behind the ALB |
| Jobs | `celery worker` + `celery beat` | ECS services |
| Redis | `redis:7` container | ElastiCache |
| Email from the API | Mailpit container (catches everything) | Amazon SES |
| Console, storefront | `next build && next start` on 3001 / 3000 | ECS services |
| Brand domains | `*.localhost` (no TLS, mock verification) | Caddy edge with on-demand TLS |

---

## 2. Prerequisites

- Node 22 and pnpm 9 (`corepack enable`), Python 3.12 with `uv`, and Docker Desktop.
- `pnpm install` at the repository root. The Supabase CLI then runs as `pnpm exec supabase`.
- A supabase.com account. The **free plan is fine** for this; free projects pause after a week without use.

Use a **dedicated project for local testing**, e.g. `flyzenia-dev`. Never reuse the staging or production
project: this guide loads the demo seed, which creates users with a known password.

---

## 3. Create and prepare the Supabase project

### 3.1 Project and keys

1. In supabase.com → **New project**: name `flyzenia-dev`, the region nearest to you, and a generated database
   password (save it).
2. Note the **project ref**: the `xxxx` in `https://xxxx.supabase.co`, also shown in Project Settings → General.
3. **Project Settings → API Keys:**
   - copy the **publishable key** (`sb_publishable_…`);
   - create a **secret key** named `local-api` and copy it (`sb_secret_…`).
4. **Project Settings → JWT Keys:** check that the current signing key is an asymmetric key (ECC / RSA). New
   projects use one by default. If it says *Legacy JWT secret*:
   - either rotate to a new asymmetric signing key (recommended; the API verifies tokens against the project's
     JWKS);
   - or copy the legacy secret and set `SUPABASE_JWT_SECRET` in the API's `.env` (§4).

### 3.2 Link the repository and apply the schema and demo data

From the repository root:

```bash
pnpm exec supabase login                               # once, opens the browser
pnpm exec supabase link --project-ref <ref>            # asks for the database password
pnpm exec supabase migration list --remote             # all migrations show as missing on the remote
pnpm exec supabase db push --remote --include-seed     # migrations + supabase/seed.sql
```

**Always pass `--remote`.** The Supabase CLI (v3) targets the **local** stack by default. Without the flag it reports
"Local database is up to date" and nothing reaches supabase.com. Check that the first line of the output says
`Target: … project …`, not `Target: local stack`.

`--include-seed` loads the same demo data as local development:

- the users in the README (password `Password123!`);
- the `localhost` and `demo.localhost` storefront domains;
- the mock flight provider;
- the demo partners, API client and marketing channel.

To start again from scratch later, run this. It **erases the remote database** and re-applies migrations and seed;
only ever run it against this dev project:

```bash
pnpm exec supabase db reset --remote
```

> **Without the seed** (to rehearse a clean production-style database), run `db push --remote` without
> `--include-seed`.
> Then follow §4.5 of the AWS guide to create the first admin, and add the storefront domain yourself:
> ```sql
> insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at, status, kind)
> values ('00000000-0000-0000-0000-000000000001', 'localhost', true, now(), 'verified', 'platform');
> ```
> You will also need to enable the mock provider under **Flight providers** before searches return anything.

### 3.3 Auth settings (dashboard)

Under **Authentication**:

| Setting | Value |
|---|---|
| **Hooks → Custom Access Token** | enable, type *Postgres*, function `public.custom_access_token_hook` |
| **URL Configuration → Site URL** | `http://localhost:3000` |
| **URL Configuration → Redirect URLs** | `http://localhost:3000/**`, `http://localhost:3001/**`, `http://demo.localhost:3000/**`, `http://127.0.0.1:3000/**`, `http://127.0.0.1:3001/**` |
| **Multi-Factor → TOTP** | enabled |
| **Sign In / Providers → Email** | enabled |

The Custom Access Token hook is essential. Without it, sign-in works but every console page says you have no
access, because the token carries no tenant or partner claims.

**Emails sent by Supabase itself** (sign-up confirmation, password reset) do not go to Mailpit. Without custom
SMTP, Supabase only delivers them to members of your Supabase organisation, a few per hour. For local testing,
either:

- use the seeded users, which are already confirmed;
- add users in **Authentication → Users → Add user** with *Auto confirm*;
- or set up custom SMTP (§7 of the AWS guide).

Emails sent by the **API** (bookings, invitations, bills, API keys) always go to Mailpit locally.

### 3.4 Database access from your machine

- In **Connect**, copy the **Session pooler** connection string (port 5432). The direct connection
  (`db.<ref>.supabase.co`) is IPv6-only and doesn't work on many home networks.
- If you turned on **Database → Network restrictions**, add your current public IP.

---

## 4. Configure the API

Keep your local-stack settings so you can switch back:

```bash
cd services/api
cp .env .env.local-supabase 2>/dev/null || true       # back up the local-stack settings
cp .env.example .env
uv sync
```

Edit `services/api/.env`:

```dotenv
ENVIRONMENT=local
LOG_JSON=false

# Supabase project (Connect → Session pooler). Note "+asyncpg" and "?ssl=require".
DATABASE_URL=postgresql+asyncpg://postgres.<ref>:<db-password>@aws-0-<region>.pooler.supabase.com:5432/postgres?ssl=require
DATABASE_USES_TXN_POOLER=false
DATABASE_POOL_SIZE=5

SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_SECRET_KEY=sb_secret_...
# Only if the project still signs with the legacy shared secret (§3.1):
# SUPABASE_JWT_SECRET=...

REDIS_URL=redis://127.0.0.1:6379/0

# Production-like jobs: run the Celery worker and beat (§6). Use "inline" for a quick try without workers.
JOBS_MODE=celery

CONSOLE_URL=http://localhost:3000/crm
STOREFRONT_URL=http://localhost:3000
WHITE_LABEL_BASE_DOMAIN=localhost
EDGE_HOSTNAME=edge.flyzenia.local
EDGE_IP=
DOMAIN_VERIFICATION=mock

# Mailpit (§5)
SMTP_ENABLED=true
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
MAIL_FROM=Flyzenia <bookings@flyzenia.local>

REQUIRE_MFA_FOR_STAFF=false
```

Notes:

- With the `+asyncpg` driver, the TLS option is `ssl=require`, not `sslmode=require`.
- The password in the URL must be URL-encoded if it contains `@ : / ? #`.
- `PII_ENCRYPTION_KEY`, `MARKETING_LINK_SECRET` and `STOREFRONT_SECRET` can stay at their development defaults while
  `ENVIRONMENT=local`. Passport numbers in this dev project are then encrypted with the well-known dev key, which is
  fine for test data only.
- `DATABASE_POOL_SIZE=5` keeps the API, worker and beat together well under the free plan's pooler limit.

---

## 5. Start Redis and Mailpit

```bash
docker compose -f infra/docker-compose.yml up -d redis
docker run -d --name flyzenia-mailpit -p 1025:1025 -p 8025:8025 axllent/mailpit
```

- Mailpit's inbox is at <http://localhost:8025>.
- When the local Supabase stack is running, it has its own Mailpit on 54324/54325. This guide uses a separate one
  because that stack is not running.

---

## 6. Start the API and the workers

Three terminals, each in `services/api`:

```bash
uv run uvicorn app.main:app --port 8000 --proxy-headers
uv run celery -A app.workers.celery_app worker -l info --concurrency 4
uv run celery -A app.workers.celery_app beat -l info -s /tmp/flyzenia-celerybeat
```

Check:

```bash
curl -s http://127.0.0.1:8000/healthz        # {"status":"ok"}
curl -s http://127.0.0.1:8000/readyz         # 200: the Supabase database and Redis are reachable
```

- The worker log ends with `celery@<host> ready` and lists the registered tasks.
- Beat logs the schedule (expire unpaid bookings, deliver webhooks, score providers, and so on).

If `/readyz` fails, see §11.

---

## 7. Build and start the web apps

Production builds behave like AWS (caching, server actions, no dev overlay). Back up and edit each app's
`.env.local`:

```bash
for app in console storefront; do
  cp apps/$app/.env.local apps/$app/.env.local.local-supabase 2>/dev/null || true
done
```

`apps/console/.env.local` and `apps/storefront/.env.local`:

```dotenv
NEXT_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_...
API_URL=http://127.0.0.1:8000
```

The console can also take `PUBLIC_API_URL=http://127.0.0.1:8000` (the API docs link shown to partners).

`NEXT_PUBLIC_*` values are compiled into the browser bundle, so **rebuild after changing them**:

```bash
pnpm --filter @flyzenia/console build && pnpm --filter @flyzenia/console start          # CRM at http://localhost:3000/crm (via the storefront)
pnpm --filter @flyzenia/storefront build && pnpm --filter @flyzenia/storefront start    # http://localhost:3000
```

For quicker iteration you can use `pnpm dev:console` / `pnpm dev:storefront` instead. Run the builds once before
you deploy anyway: that is what AWS runs.

**Brand storefronts on localhost.** The storefront picks the brand from the host name:

- `http://localhost:3000` is the platform storefront;
- `http://demo.localhost:3000` is the white-label demo brand.

Chrome, Edge and Firefox resolve any `*.localhost` name to your machine. Safari and some tools may not. If
`demo.localhost` doesn't load, add `127.0.0.1 demo.localhost` to `/etc/hosts`.

---

## 8. Smoke test

Work through these in order. Each step proves one piece of the hosted-Supabase setup.

| # | Do | Expect | Proves |
|---|---|---|---|
| 1 | Open <http://localhost:3000/crm>, sign in as `admin@flyzenia.local` / `Password123!` | Console with the full staff menu | Supabase Auth, publishable key, JWKS verification, the Custom Access Token hook |
| 2 | **Account security** → enrol TOTP with an authenticator app | Factor active | Auth MFA on the hosted project |
| 3 | **Flight providers** | *Mock Flights (dev)* with 24 h stats | Reads through RLS as the signed-in user |
| 4 | Open <http://localhost:3000>, search LHR → JFK about 30 days ahead | Six offers | Anonymous search, Redis offer cache, the storefront domain row |
| 5 | Sign in as `customer@flyzenia.local`, book a *Saver* fare, card `tok_visa` | Booking reaches **Ticketed** within a few seconds | Celery worker (fulfilment runs as a job) |
| 6 | <http://localhost:8025> | Booking confirmation email | API → Mailpit |
| 7 | <http://demo.localhost:3000>, sign in as `shopper@demo.local`, book | Prices in EUR, booking ticketed | White-label brand resolution |
| 8 | Console as `owner@skyline.local` → **Colleagues** → invite a new user | Invitation email in Mailpit; its link signs the user in | Supabase admin API with the secret key, `CONSOLE_URL` |
| 9 | Console as `owner@skyline.local` → **Company & onboarding** → upload a PDF document | Upload listed | Supabase Storage (`partner-documents` bucket) |
| 10 | `curl -H 'X-API-Key: fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001' http://127.0.0.1:8000/api/v1/me` | JSON for *Skyline Booking API* | Distribution API |
| 11 | `curl -H 'X-Feed-Token: mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001' 'http://127.0.0.1:8000/meta/v1/flights?origin=LHR&destination=JFK&departure_date=<date>&site=demo.localhost'`, then open one `deeplink` in the browser | Lands on the booking page of the demo brand | Metasearch feed, `/r/` click route |
| 12 | Console as `finance@flyzenia.local` → **Ledger reconciliation** → run | No differences | Ledger integrity on the hosted database |
| 13 | Wait 5 minutes, then console as `admin@flyzenia.local` → **Provider performance** | Scores filled in, *computed* a few minutes ago | Celery beat schedule |
| 14 | Supabase dashboard → **Advisors** (Security and Performance) | No errors | RLS and grants as applied by the migrations |

---

## 9. Optional: rehearse the production start-up checks

The API refuses to start in staging or production with development secrets. To try those checks locally, set in
`services/api/.env`:

```dotenv
ENVIRONMENT=staging
JOBS_MODE=celery
DOMAIN_VERIFICATION=dns
PII_ENCRYPTION_KEY=<python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
MARKETING_LINK_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">
STOREFRONT_SECRET=<python -c "import secrets; print(secrets.token_urlsafe(48))">   # same value in the storefront
REQUIRE_MFA_FOR_STAFF=true
```

Then restart the API, worker and beat.

- If you leave out one of the values, the API stops at start-up and names the missing setting.
- With `REQUIRE_MFA_FOR_STAFF=true`, staff pages need an MFA-verified session: sign out and back in with TOTP.
- With `DOMAIN_VERIFICATION=dns`, newly added brand domains are checked against real DNS. The seeded
  `localhost` domains are already verified and keep working.
- **Changing `PII_ENCRYPTION_KEY` makes passport numbers stored under the old key unreadable.** In this dev project,
  reset the database afterwards (`supabase db reset --remote`), or switch the key back.

---

## 10. Optional: run the API containers (as on AWS)

This runs the same image ECS will run, against the hosted project. Create `infra/docker-compose.cloud.yml`:

```yaml
# Override for infra/docker-compose.yml: API, worker and beat containers against a hosted Supabase project.
services:
  api: &cloud
    environment:
      ENVIRONMENT: ${ENVIRONMENT:-local}
      DATABASE_URL: ${DATABASE_URL}
      DATABASE_POOL_SIZE: "5"
      SUPABASE_URL: ${SUPABASE_URL}
      SUPABASE_SECRET_KEY: ${SUPABASE_SECRET_KEY}
      JWT_ISSUER: ${SUPABASE_URL}/auth/v1
      JOBS_MODE: celery
      CONSOLE_URL: http://localhost:3000/crm
      STOREFRONT_URL: http://localhost:3000
      DOMAIN_VERIFICATION: mock
      SMTP_HOST: host.docker.internal
      SMTP_PORT: "1025"
  worker: *cloud
  beat: *cloud
```

Then stop the `uvicorn` / `celery` processes from §6 and run:

```bash
docker compose --env-file services/api/.env \
  -f infra/docker-compose.yml -f infra/docker-compose.cloud.yml --profile app up --build
```

- The web apps keep calling `http://127.0.0.1:8000`, which is now the container.
- `--env-file` only feeds the `${…}` values. The override replaces the base file's local-Supabase settings.

---

## 11. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `/readyz` fails; `connection refused` or timeout to `db.<ref>.supabase.co` | Use the **pooler** host from *Connect* (IPv4), not the direct host. |
| `password authentication failed` | The pooler user is `postgres.<ref>`, not `postgres`. URL-encode special characters in the password. |
| `ssl` / `sslmode` errors | With `postgresql+asyncpg://` use `?ssl=require`. |
| `prepared statement … does not exist` | You used the transaction pooler (6543): set `DATABASE_USES_TXN_POOLER=true`, or use the session pooler (5432). |
| `remaining connection slots are reserved` / pool timeouts | Too many processes × `DATABASE_POOL_SIZE`. Lower it, or stop extra servers. |
| Sign-in works, console says "You do not have access" everywhere | The Custom Access Token hook is off (§3.3). Sign out and in again after enabling it. |
| API answers 401 to every signed-in request | The project still signs tokens with the legacy secret: rotate to an asymmetric key or set `SUPABASE_JWT_SECRET` (§3.1). Also check `SUPABASE_URL` has no trailing path. |
| Login redirects to the wrong place, or the invitation link fails | Add the URL to Auth → Redirect URLs (§3.3); check `CONSOLE_URL`. |
| Storefront says "This storefront is not available" | No verified `tenant_domains` row for that host (seed not loaded, or you used `127.0.0.1` instead of `localhost`). |
| Searches return no offers | The mock provider is disabled for that channel (**Flight providers**), or the circuit breaker is open after `ERR` searches (wait 30 s). |
| Bookings stay at *Payment authorised* | The Celery worker is not running, or it uses a different `REDIS_URL` from the API. |
| No emails in Mailpit | Mailpit not running on 1025, `SMTP_PORT` still 54325, or `SMTP_ENABLED=false`. Password-reset emails come from Supabase, not Mailpit (§3.3). |
| Document upload fails with 401/403 | `SUPABASE_SECRET_KEY` missing or from another project. |
| `db push` says "Local database is up to date" but the project is empty | You left out `--remote`: the CLI targeted the local stack. |
| `supabase db push --remote` says migrations already applied, but tables are missing | You linked a different project: `pnpm exec supabase projects list`, then re-link. |
| Free project is "paused" | Restore it in the dashboard (free projects pause after a week idle). |
| Everything is slow | Each API request makes several database round trips to the Supabase region. Choose the nearest region; on AWS the API runs next to the database. |

---

## 12. Switching back to the local Supabase stack

```bash
cp services/api/.env.local-supabase services/api/.env
for app in console storefront; do cp apps/$app/.env.local.local-supabase apps/$app/.env.local; done
docker rm -f flyzenia-mailpit
pnpm db:start                         # local Supabase: Studio :54323, Mailpit :54324
pnpm exec supabase unlink             # optional: forget the linked project
```

Rebuild the web apps if you used production builds, because their `NEXT_PUBLIC_*` values changed.

**Run the automated tests (`pytest`, `supabase test db`) only against the local stack, never against the hosted
project.** They expect the seed exactly as `db reset` leaves it and the local Mailpit, and they create and change
data.

---

## 13. From here to AWS

When the smoke test passes locally, the same steps carry over to [DEPLOYMENT_AWS.md](DEPLOYMENT_AWS.md):

- **New project per environment.** Create a separate Supabase project for staging and for production, and apply
  migrations **without** the seed.
- **Secrets.** Move every `.env` value into Secrets Manager or the task definitions, with real `PII_ENCRYPTION_KEY`
  and `MARKETING_LINK_SECRET` values.
- **Email.** Replace Mailpit with Amazon SES (after the SMTP login change, gap G1 in the AWS guide).
- **Domains.** Replace `*.localhost` with your domains and the Caddy edge.
