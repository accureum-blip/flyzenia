# Flyzenia

Unified travel commerce platform: B2C, B2B agencies, wholesalers/resellers, corporate travel,
white-label storefronts and API distribution on one shared booking core.
See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

| Path | What |
|---|---|
| `supabase/` | Postgres schema (SQL migrations = source of truth), RLS policies, dev seed, pgTAP tests |
| `services/api/` | FastAPI backend + Celery workers (Python 3.12, uv) |
| `apps/storefront/` | Next.js B2C + white-label storefront (tenant resolved from host), port 3000 |
| `apps/console/` | Next.js CRM (admin / partner / corporate / agency), served under `/crm` on every website: http://localhost:3000/crm, http://demo.localhost:3000/crm (the app itself runs on port 3001) |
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
# in .env set SUPABASE_SECRET_KEY to SECRET_KEY from `pnpm db:status` (partner invitations and documents)
uv run uvicorn app.main:app --reload --port 8000    # http://127.0.0.1:8000/docs
# With JOBS_MODE=celery (production-like), also run:
uv run celery -A app.workers.celery_app worker -l info
uv run celery -A app.workers.celery_app beat -l info    # expiry, recovery and email sweepers

# each app: copy .env.example to .env.local and set NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY from `pnpm db:status`
pnpm dev:storefront                                 # http://localhost:3000  (demo brand: http://demo.localhost:3000)
pnpm dev:console                                    # the CRM: http://localhost:3000/crm (needs the storefront running)
```

Seeded users (password `Password123!`, local only):

| Email | Account |
|---|---|
| admin@flyzenia.local | Super Admin (platform) |
| ops@flyzenia.local | Operations Admin (platform) |
| customer@flyzenia.local | B2C customer |
| brandadmin@demo.local | Brand admin of the `demo-brand` white-label tenant |
| shopper@demo.local | Customer of `demo-brand` |
| b2b@flyzenia.local | B2B Manager (platform): partner onboarding and approval |
| owner@skyline.local | Partner owner of Skyline Travel (active agency, branches and teams on) |
| branchmgr@skyline.local | Branch manager of Skyline's London HQ branch |
| agent@skyline.local | Travel agent at Skyline (team Leisure) |
| finance@skyline.local | Skyline finance user: wallet, credit, statements, top-ups |
| finance@flyzenia.local | Finance Admin (platform): adjustments, credit limits, settlements, payouts, reconciliation |
| travelmgr@northwind.local | Tara, corporate travel manager at Northwind Industries (corporate, pays on credit) |
| approver@northwind.local | Alex, Northwind approver and Engineering department approver; also travels |
| traveller@northwind.local | Tom, Northwind traveller in Engineering; reports to Alex |
| owner@atlas.local | Owner of Atlas Wholesale (root wholesaler of a reseller network) |
| owner@harbour.local | Owner of Harbour Travel, a sub-reseller under Atlas |
| agent@meridian.local | Travel agent at Meridian Travel, a sub-agent under Harbour (pays on credit) |

There is also an open application from "Bluebird Engineering plc" (corporate) waiting for review.

Studio: http://127.0.0.1:54323 · Mail (booking and invitation emails land here): http://127.0.0.1:54324

### Partner onboarding (Phase 2)

1. A business applies at http://localhost:3000/crm/apply, or staff create the partner at **Partner accounts → New partner**.
2. Staff start the review. The contact is invited as partner owner; the email in Mailpit links to `/auth/accept`.
3. The owner sets a password, completes the company profile and uploads documents (**Company & onboarding**).
4. Staff approve the documents, record the agreement reference and **Activate**. The owner's roles then take effect.
5. Staff enable branches and teams in the partner settings as needed. The owner then builds them and invites
   colleagues; a user can only grant roles whose permissions they hold themselves.

Roles, scopes and the permission matrix are in [docs/PERMISSIONS.md](docs/PERMISSIONS.md).

### Agent desk (Phase 3)

Sign in as `agent@skyline.local` and open **Agent desk**:

1. **Customers**: create a profile and save travellers. Passports are encrypted at rest and only the last four
   characters are shown.
2. **Search & book**: prices are in the agency's currency. Select an offer and pick the customer. Then either:
   - **book**: saved or new passengers; a price change is shown for the agent to accept; or
   - **send a quote**: emailed to the customer, and bookable until it expires, at the price then.
3. **Bookings**: take payment (test tokens below), email the itinerary, cancel (needs `bookings.cancel`).

Who sees what: agents see their own bookings and quotes. Team and branch managers see their team's or branch's,
and owners and admins see everything for the partner. Every booking records partner, branch, team, agent and
customer.

If staff turn on **Require MFA** in the partner settings, agents must set up an authenticator app at
**Account security**, then enter a code at each sign-in.

### Commercials, wallet and credit (Phase 4)

Skyline is seeded on the **Agency Standard** pricing profile. It gives a 1 % negotiated discount, a 3 % platform
markup and 1.5 % commission. Skyline also adds its own 15 GBP per passenger service charge, and has a 5,000 GBP
credit line.

- **Prices.** Agents see the customer total. Below it they see the net the agency owes and the commission it earns:
  - net = supplier fare − discount + markup + fees
  - customer total = net + agency markup
- **Paying a booking.** On the booking page the agent picks one of:
  - **Wallet** or **Credit account**: charged the net. The funds are held before the airline is called, taken
    when it confirms, and released if it fails. Credit is refused if the account is frozen or the booking would go
    over the limit.
  - **Customer card**: charged the customer total. The agency markup is then owed to the agency.
- **Commission.** Earned when the booking is ticketed and reversed if it is cancelled. Finance pays earnings into
  the wallet. Commission on a booking cancelled after a payout is deducted from the next payout.
- **Partner side** (`owner@skyline.local` or `finance@skyline.local`):
  - **Wallet & credit**: balances, card top-up, every movement and the earnings statement.
  - **Agency markup**: the agency's own rules. The owner can add or end them.
- **Staff side:**
  - **Pricing profiles** (`b2b@flyzenia.local`): profile rules (discount, markup, fees, commission), effective
    dates, and assigning a profile on the partner page.
  - Partner page → **Commercials** (`finance@flyzenia.local`): wallet adjustments, the credit limit and freezing,
    settlements and earnings payouts. All are audited.
  - **Ledger reconciliation**: compares every wallet, credit account and earnings balance with the double-entry
    ledger. It runs hourly (Celery beat) and can be run on demand.

### Corporate travel (Phase 5)

Northwind Industries is seeded as follows:
- **Payment:** trips are charged to a 20,000 GBP credit account.
- **Standard policy (company default):**
  - economy, or premium economy for journeys of 8 hours or more;
  - at most 1,500 GBP per traveller;
  - booked at least 7 days ahead.
- **Approval rules:**
  - trips over 2,000 GBP go to any approver;
  - out-of-policy trips go to the traveller's line manager.

To try it:

1. **Book a trip** (`traveller@northwind.local`): search and pick a flight. The policy check shows any breaches,
   whether approval is needed and from whom, and how the trip is paid.
   - Within policy and no rule matches: the trip is charged to credit and booked straight away.
   - Out of policy: a business reason is required, and the booking waits at `pending_approval` until the offer
     expires.
   - The cost can be split across cost centres and project codes (the lines must total 100 %). By default it goes
     to the traveller's cost centre.
2. **Approvals** (`approver@northwind.local`): approve, which pays on account and books, or reject with a note.
   The traveller can withdraw the request until it is decided. Requests still open when the offer expires are
   expired by the `corporate.expire_approvals` sweeper (Celery beat, every minute). Approvers and travellers get
   emails.
3. **Travel manager** (`travelmgr@northwind.local`):
   - **Employees:** travellers, with passports encrypted. Linking an employee to a console user lets them book
     for themselves.
   - **Policies & set-up:** policies, approval rules, departments and cost centres.
   - **Spend by cost centre.**
   - Booking for any employee.

### Reseller network (Phase 6)

The seed has a three-level network, all in GBP:

| Level | Partner | Sells through | Markup it pays upstream |
|---|---|---|---|
| 0 | Atlas Wholesale (wholesaler) | — | — |
| 1 | Harbour Travel (sub-reseller) | Atlas | Atlas: 2 % |
| 2 | Meridian Travel (sub-agent) | Harbour | Harbour: 1 % + 5 GBP per passenger, on top of Atlas's 2 % |

- **Pricing.** When Meridian prices a flight, each upstream markup is added to its net, root first, before
  Meridian's own markup. Meridian sees only its net.
- **Earnings.** When the booking is ticketed, Atlas and Harbour each earn their markup. It is paid into their
  wallets with their other earnings and kept if the booking is later cancelled.
- **Network & terms** (`owner@atlas.local`, `owner@harbour.local`):
  - see the partners above and below you;
  - change the terms for a partner directly below you (versioned; new searches only);
  - set your own account reference for them;
  - refer a new sub-agent or sub-reseller. Staff then verify and activate it as usual.
- **Downstream sales:** bookings by partners below you. You see the seller's net and your markup, but not
  travellers, customers or the seller's own margin. Agents can add **Your reference** when booking, and it shows
  here.
- **Reseller statement:** markup earned in a period, by selling partner.

Staff must turn on **hierarchy** in a partner's settings before it can have partners below it. Staff can also link
existing partners on the partner page. Links follow the same rules: same currency, and at most three levels.

### Finance & reporting (Phase 7)

- **Invoices.** Partners trading on credit are invoiced on the 1st of each month (Celery beat, 02:00 UTC) for the
  previous month's credit activity: bookings charged to the account, less refunds to it. Each movement is billed
  once, and invoices cannot be changed afterwards. Finance can also run billing up to any past date from
  **Invoices & ageing**. The partner is emailed when an invoice is issued.
- **Matching and ageing.** Settlements are applied to the oldest invoice first. Ageing buckets are not yet due,
  1–30, 31–60, 61–90 and 90+ days. Not-yet-invoiced activity is shown too, so outstanding − unapplied +
  not invoiced always equals credit used.
- **Statements.** A statement of account shows the opening balance, invoices and payments with a running balance,
  and the closing balance. Staff open it from the ageing table; partners see it under **Invoices & statement**.
- **Refunds & chargebacks** (staff). This lists refunds. Finance records a chargeback against a booking's card
  payment. Closing it as **lost** posts Dr `chargeback_losses` / Cr `psp_clearing`.
- **Reports.**
  - Staff: sales by channel, partner, supplier, day or month (with platform margin), and supplier performance.
  - Partners: sales by agent, branch, customer, day or month, limited to their reporting scope.
- **CSV.** Every list takes `?format=csv`, including corporate spend and downstream sales. In the console, use the
  **Download CSV** links (`/export/v1/...`). Cells that could run as spreadsheet formulas are neutralised.
- Try it: `finance@flyzenia.local` (staff), `finance@skyline.local` / `owner@skyline.local` (partner).

### White-label brands (Phase 8)

- **Onboarding** (staff, **White-label brands**, `b2b@flyzenia.local`). Create a brand with its code, plan and
  first admin. The brand gets the platform subdomain `<code>.localhost`, and its admin is emailed an invitation.
  The brand starts *pending*. **Activate storefront** is refused until the go-live checklist is complete.
  **Take storefront offline** takes it offline straight away.
- **My brand** (brand admins, `brandadmin@demo.local`).
  - Theme: name, colours, font, logo, hero, footer and support details.
  - Settings: currencies, products, customer sign-up.
  - Custom domains, markup and service fees, users (`tenant_admin` / `tenant_staff`), bookings, sales reports and
    subscription bills.
- **Storefront.** Open <http://demo.localhost:3000>. Each request is themed from its host. Shoppers pick a
  currency when the brand sells in more than one. Unknown or suspended hosts show "storefront unavailable".
- **Custom domains.**
  - The agency asks for its domain once its logo and name are set; staff approve it under Platform → Domain
    requests. The agency then points an A record at `EDGE_IP` (or a CNAME at `EDGE_HOSTNAME`) and publishes the
    TXT record `_flyzenia-verify.<domain>`. A job re-checks pending domains every 5 minutes, and **Check now** checks
    straight away.
  - Locally, `DOMAIN_VERIFICATION=mock` accepts names under `.test` and `.localhost`.
  - At the edge, `infra/Caddyfile.example` issues TLS on demand, only for domains that
    `/v1/edge/tls-allowed` approves.
- **Subscription billing.**
  - Plans (**Subscription plans**; seeded *Starter* and *Growth*) set a monthly fee, included bookings, a fee per
    extra booking, a percentage of sales and a custom-domain limit.
  - Brands are billed on the 1st for the previous month (`SUB-nnnnnn`). The fee is prorated, and trial days are
    free.
  - Finance runs bills and records payments under **Brand subscription bills**. Ledger:
    Dr `tenant_receivable` / Cr `subscription_revenue`.
  - The brand's own markup goes to the brand's books, not the platform's.

### API distribution (Phase 9)

- **Register.** Staff register an API client for an agency or wholesaler under **API clients**
  (`b2b@flyzenia.local`) and choose a plan. Plans are listed under **API plans**; *API Basic* and *API Pro* are
  seeded.
- **Self-service.** The partner's owner or admin manages its clients under **API access** (`owner@skyline.local`):
  - keys with scopes and an optional expiry (the full key is shown once);
  - allowed IP addresses;
  - webhook endpoints;
  - deliveries, with redelivery;
  - daily usage and bills.
- **The API.** It is served under `/api/v1`, and keys go in the `X-API-Key` header. Docs are at
  <http://127.0.0.1:8000/api/docs>, and the OpenAPI document is at `/api/v1/openapi.json`. The flow is: search →
  (re-price) → book with `expected_total` → pay (`wallet`, `credit` or `card`) → tickets.
  - Bookings use the `api` channel and are made for the partner.
  - Pricing is API-channel rules plus the partner's pricing profile.
  - Suppliers must be enabled for the `api` channel under **Flight providers**.
  - Try it with the seeded development key:
    `curl -H 'X-API-Key: fz_live_skyline1_DevOnlyKeyDoNotUseInProduction00000001' http://127.0.0.1:8000/api/v1/me`.
- **Limits.** Each client has a per-minute rate limit, shared by all its keys. Responses carry the
  `X-RateLimit-*` headers, and an over-limit request gets `429` with `Retry-After`. A plan can also cap searches per
  day.
- **Webhooks.** Booking status changes are sent as JSON, signed with
  `Flyzenia-Signature: t=…,v1=HMAC-SHA256(secret, "t.body")`.
  - Failed deliveries are retried with backoff for about 2 days (8 attempts).
  - Outside local/test, endpoints must use https on public addresses.
- **Billing.**
  - Usage is counted in Redis and saved to `api_usage_daily` every 5 minutes.
  - On the 1st, each client is billed for the plan fee, requests above the allowance and a fee per ticketed
    booking (`API-nnnnnn`). Bills are prorated across plan changes.
  - Finance records payments under **API usage bills**. Ledger: Dr `api_receivable` / Cr `api_revenue`.

### Marketing and optimisation (Phase 10)

- **Channels.** Staff with `marketing.manage` (`marketing@flyzenia.local`) manage metasearch partners, affiliates
  and campaigns under **Marketing**.
  - Each channel has a master switch and must be switched on for each brand it may advertise; airports can be
    excluded. Channels never touch supplier routing, and suppliers never touch channels.
  - *Demo Metasearch* is seeded, on for the platform storefront and the demo brand, with a *Winter sale* campaign.
- **Feed.** Metasearch partners call `GET /meta/v1/flights` with their feed token in `X-Feed-Token`:
  `curl -H 'X-Feed-Token: mkt_demometa_DevOnlyFeedTokenDoNotUseInProduction000001'
  'http://127.0.0.1:8000/meta/v1/flights?origin=LHR&destination=JFK&departure_date=2027-03-01&site=demo.localhost'`.
  Offers are priced as on that storefront and carry signed deeplinks.
- **Clicks and attribution.** A deeplink or campaign link opens the storefront's `/r/<token>` route, which records
  the click and redirects to the offer (or a fresh search if it has expired). A booking on the same brand inside
  the attribution window is credited to the last click. Ticketing records a conversion with the channel's CPA cost.
  See **Marketing report** (also open to finance staff).
- **Provider performance.** Under **Flight providers → Provider performance** (`admin@flyzenia.local`), each
  provider is scored from its recent health logs. In *performance* mode, weak providers are paused and the rest
  ranked by score. Search always shows an itinerary sold by several providers once, at the best price.
- **Config.** `MARKETING_LINK_SECRET` signs links and the attribution cookie; it must be set outside local/test.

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

Rehearse locally against a hosted Supabase project first: [docs/DEPLOYMENT_LOCAL.md](docs/DEPLOYMENT_LOCAL.md). The full
AWS + hosted Supabase guide is [docs/DEPLOYMENT_AWS.md](docs/DEPLOYMENT_AWS.md). In short:


1. Create a Supabase project (staging, production). In Auth → Hooks, enable the **Custom Access Token** hook
   → `public.custom_access_token_hook`. Enable TOTP MFA.
2. Add GitHub Environment secrets `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF`, `SUPABASE_DB_PASSWORD`;
   run the *Database migrations* workflow.
3. Deploy `services/api` (Docker image) and the two Next.js apps (`output: standalone`) to the chosen cloud.
   API env: `DATABASE_URL`, `REDIS_URL`, `SUPABASE_URL`, `ENVIRONMENT`, `REQUIRE_MFA_FOR_STAFF=true`,
   `WHITE_LABEL_BASE_DOMAIN`, `EDGE_HOSTNAME`, `DOMAIN_VERIFICATION=dns`, `STOREFRONT_URL`, `MARKETING_LINK_SECRET`,
   `PII_ENCRYPTION_KEY`. Put an edge proxy
   with on-demand TLS in front of the storefront (see `infra/Caddyfile.example`).
