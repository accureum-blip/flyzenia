# Deploying Flyzenia on AWS with hosted Supabase

This guide deploys one environment (staging or production) end to end:

- **Supabase (hosted at supabase.com):** Postgres, Auth and Storage.
- **AWS:** everything else. That is the API, background workers, the console and storefront web apps, the
  white-label edge, Redis, email, DNS, certificates, secrets and logs.

Repeat it for each environment, with separate Supabase projects, AWS resources and secrets. Staging and production
must never share a database, keys or a Redis instance.

Throughout, `<env>` is `staging` or `prod`, and the example domain is `flyzenia.com`. Replace both with your own.

---

## 1. What you are deploying

```
                        Route 53 (flyzenia.com)
                                  │
          ┌───────────────────────┴─────────────────────────────┐
          │                                                     │
  api.flyzenia.com                                www.flyzenia.com, *.brands.flyzenia.com,
          │                                       brand custom domains (A → EDGE_IP or CNAME → edge)
          ▼                                                     ▼
   ┌──── Application Load Balancer ────┐            Network Load Balancer (TCP 80/443)
   │  ACM certificate (api)            │                        │
   └───────┬───────────────────────────┘                        ▼
           │                                     ECS: edge (Caddy, on-demand TLS, EFS /data)
           ▼                                                    │
     ECS: api (FastAPI) ◄──────── API_URL ──────────  ECS: storefront (Next.js)
           ▲          ◄──────── API_URL ──────────       │  /crm/* forwarded (CRM_ORIGIN)
           │                                             ▼
           │                                     ECS: console (Next.js, basePath /crm, no public host)
     ECS: worker (Celery) ◄─── ElastiCache (Redis / Valkey) ───► ECS: beat (Celery, exactly 1 task)
           │
           ▼
   Supabase project: Postgres (Supavisor pooler) · Auth · Storage          Amazon SES (email)
```

**Every website carries its own CRM under `/crm`.** The main website is `www.flyzenia.com`, and the platform's CRM is
`www.flyzenia.com/crm`. An agency's website is `<code>.brands.flyzenia.com` or its own domain, and its CRM is that
address + `/crm`. Each CRM has its own sign-in and accepts only that brand's team. The storefront forwards `/crm/*`
to the console service inside the VPC (`CRM_ORIGIN`), so the console needs no public host name, certificate or ALB
rule.

| Component | Source | Runs as | Count |
|---|---|---|---|
| API | `services/api` (Dockerfile) | ECS Fargate service behind the ALB | 2+ |
| Worker | same image, `celery … worker` | ECS Fargate service, no load balancer | 2+ |
| Beat (scheduler) | same image, `celery … beat` | ECS Fargate service, no load balancer | **exactly 1** |
| Console | `apps/console` (Next.js, `output: standalone`) | ECS Fargate service behind the ALB | 2+ |
| Storefront | `apps/storefront` (Next.js, `output: standalone`) | ECS Fargate service, reached through the edge | 2+ |
| Edge | Caddy (`infra/Caddyfile.example`) | ECS Fargate service behind the NLB, EFS for certificates | 1 (2 with EFS) |
| Redis | ElastiCache Redis or Valkey 7 | managed | 1 primary + 1 replica |
| Database, Auth, Storage | Supabase project | managed | — |
| Email | Amazon SES | managed | — |

**Why a separate edge for the storefront.** White-label brands bring their own domains (Phase 8). An ALB can
only serve certificates that are already in ACM, so it can't issue one when a new brand domain goes live. Caddy
issues Let's Encrypt certificates on demand, and only for hosts the API approves (`GET /v1/edge/tls-allowed`
returns 200 only for verified domains of live brands). All storefront traffic, including the platform's own
storefront, therefore goes through the NLB and Caddy.

---

## 2. Before you start: gaps to close in the code

These are not in the repository yet. Each needs a small change before a production deployment.

| # | Gap | What to do |
|---|---|---|
| G1 | **The SMTP sender has no login or TLS.** `app/modules/notifications/service.py` connects with plain `smtplib.SMTP(host, port)`, which works for Mailpit but not for Amazon SES. | Add `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_STARTTLS` settings. Call `starttls()` and `login()` when they are set. |
| G2 | **No Dockerfiles for the web apps.** | Add the two Dockerfiles from [Appendix A](#appendix-a-dockerfiles-for-the-web-apps). |
| G3 | **No deploy workflow.** CI only tests, and `db-migrate.yml` only applies migrations. | Add the workflow from [Appendix B](#appendix-b-github-actions-deploy-workflow), or use your own pipeline. |
| G4 | **The console's `PUBLIC_API_URL`** (the link to the API docs) is read at runtime but not documented in an example file. | Set it in the console task definition (§8.4). |

Until G1 is fixed you can still deploy and use the system, but booking confirmations, invitations and bills are
not emailed. Set `SMTP_ENABLED=false` in that case.

---

## 3. Accounts, tools and naming

You need:

- An AWS account with admin access for the initial setup. Use a dedicated account per environment if you can
  (AWS Organizations).
- A supabase.com organisation on the **Pro plan or higher** for production. That gives daily backups,
  point-in-time recovery as an add-on, no project pausing, and custom SMTP.
- The domain in Route 53, or the ability to delegate a subdomain to it.
- Locally: AWS CLI v2, Docker, Node 22 with pnpm, and the Supabase CLI (`pnpm exec supabase`).

Naming used in this guide:

| Thing | Name |
|---|---|
| AWS region | `eu-west-2` (pick one close to your Supabase region) |
| ECS cluster | `flyzenia-<env>` |
| ECR repositories | `flyzenia/api`, `flyzenia/console`, `flyzenia/storefront`, `flyzenia/edge` |
| Secrets Manager prefix | `flyzenia/<env>/` |
| Log groups | `/flyzenia/<env>/<service>` |

**Put Supabase and AWS in the same geographic region.** The API makes several database round trips per request,
so cross-continent latency adds up quickly.

---

## 4. Supabase project

### 4.1 Create the project

1. In supabase.com, create a project `flyzenia-<env>` in the region closest to your AWS region. Use a long
   generated database password and save it in your password manager. It becomes `SUPABASE_DB_PASSWORD`.
2. Note the **project ref** (the `xxxx` in `https://xxxx.supabase.co`).
3. **Project Settings → API Keys.** Create:
   - a **publishable key** (`sb_publishable_…`) for the console and storefront;
   - a **secret key** (`sb_secret_…`) named `flyzenia-api`, for the API only.

   Don't use the legacy `anon` / `service_role` JWT keys.

### 4.2 Apply the schema

Migrations live in `supabase/migrations`. Never run `supabase/seed.sql` against staging or production: it creates
demo users with known passwords and development keys.

From GitHub (recommended):

1. In **Settings → Environments**, create `staging` and `production`. Give `production` required reviewers.
2. Add these environment secrets to each:

   | Secret | Value |
   |---|---|
   | `SUPABASE_ACCESS_TOKEN` | supabase.com → Account → Access Tokens (give it an expiry date) |
   | `SUPABASE_PROJECT_REF` | the project ref |
   | `SUPABASE_DB_PASSWORD` | the database password |

3. Run **Actions → Database migrations → Run workflow → `<env>`**. It lists pending migrations, then runs
   `supabase db push --remote`.

From a workstation (first time, or in an emergency):

```bash
pnpm exec supabase link --project-ref <ref>      # asks for the database password
pnpm exec supabase migration list --remote
pnpm exec supabase db push --remote      # --remote is required: the CLI targets the local stack by default
```

The migrations also create the reference data every environment needs: roles and permissions, the platform
tenant, ledger accounts, routing settings and the Storage buckets `partner-documents` (private) and `branding`
(public).

### 4.3 Auth settings

In **Authentication**:

1. **Hooks → Custom Access Token:** enable it with the Postgres function `public.custom_access_token_hook`.
   Without it, tokens carry no tenant, actor or partner claims, and every console page returns 403.
2. **Sign In / Providers → Email:** enabled. Keep "Confirm email" on.
3. **Multi-Factor → TOTP:** enabled. The API requires an MFA-verified session for staff when
   `REQUIRE_MFA_FOR_STAFF=true`.
4. **URL Configuration:**
   - Site URL: `https://www.flyzenia.com`
   - Redirect URLs: `https://www.flyzenia.com/**` (the CRM is under `/crm`), and
     `https://*.brands.flyzenia.com/**` for platform subdomains of brands. Brand custom domains that need
     sign-in links must be added too.
5. **SMTP Settings:** use Amazon SES (§7) so Supabase's own emails (sign-up confirmation, password reset) come
   from your domain. Sender: `no-reply@flyzenia.com`.
6. **Rate limits:** review the defaults for sign-ups and OTPs before launch.

### 4.4 Database connection for the API

In **Connect**, copy one of the pooler connection strings:

| Pooler | Port | Settings |
|---|---|---|
| **Session pooler** (recommended to start) | 5432 | `DATABASE_USES_TXN_POOLER=false` |
| Transaction pooler (more API/worker tasks) | 6543 | `DATABASE_USES_TXN_POOLER=true` (turns off prepared statements) |

Change the scheme for SQLAlchemy and add TLS:

```
postgresql+asyncpg://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?ssl=require
```

Each API and worker task opens up to `DATABASE_POOL_SIZE` (default 10) connections. Keep
`tasks × pool size` below your plan's pooler limit.

### 4.5 Create the first staff user

The database starts with no users.

1. In **Authentication → Users → Add user**, add yourself with "Auto confirm".
2. In the **SQL editor**, make that user a platform super admin:

   ```sql
   update public.user_profiles
      set actor_type = 'platform_staff', tenant_id = '00000000-0000-0000-0000-000000000001'
    where id = (select id from auth.users where email = 'you@flyzenia.com');

   insert into public.user_role_assignments (user_id, role_id, scope_type, scope_id)
   select u.id, r.id, 'platform', null
     from auth.users u, public.roles r
    where u.email = 'you@flyzenia.com' and r.code = 'super_admin' and r.tenant_id is null;
   ```

3. Sign in to the console, enrol TOTP under **Account**, and invite everyone else from the console.

### 4.6 Supabase hardening checklist

- **Database → Network restrictions:** once you have NAT gateways (§5), allow only their Elastic IPs.
- **Database → SSL enforcement:** on.
- **Backups:** daily backups are included. Enable point-in-time recovery for production.
- **Project roles:** only a few people should be Owner. Use read-only roles for others.
- **Advisors (Security, Performance):** review them after every migration.

---

## 5. AWS network

Create a VPC `flyzenia-<env>` (for example 10.20.0.0/16) across **two availability zones** with:

| Subnet type | Holds |
|---|---|
| Public (×2) | ALB, NLB, NAT gateways |
| Private (×2) | all ECS tasks, ElastiCache, EFS mount targets |

- **NAT gateways:** one per AZ for production, one shared for staging. Give each an Elastic IP. These are the
  addresses Supabase, suppliers and payment providers see, so put them in Supabase's network restrictions and any
  supplier IP allowlists.
- **VPC endpoints** (they reduce NAT cost): `ecr.api`, `ecr.dkr`, `s3` (gateway), `logs` and `secretsmanager`.

Security groups:

| SG | Inbound |
|---|---|
| `alb` | 443 and 80 from 0.0.0.0/0 |
| `edge` | 443 and 80 from 0.0.0.0/0 (the NLB preserves client IPs) |
| `api` | 8000 from `alb`, `edge`, `console`, `storefront` |
| `console` | 3000 from `alb` |
| `storefront` | 3000 from `edge` |
| `worker`, `beat` | none |
| `redis` | 6379 from `api`, `worker`, `beat` |
| `efs` | 2049 from `edge` |

All outbound traffic is allowed (Supabase, suppliers, SES, Let's Encrypt).

---

## 6. Redis (ElastiCache)

The platform uses Redis for:

- the Celery broker and results;
- the offer cache (20 minutes);
- circuit breakers;
- rate limits;
- API usage counters, flushed to Postgres every 5 minutes.

Create the cluster:

1. Create an **ElastiCache for Redis OSS or Valkey 7** replication group `flyzenia-<env>`:
   - production: `cache.t4g.small` or larger, 1 primary and 1 replica, Multi-AZ with automatic failover;
   - staging: `cache.t4g.micro` with no replica.
2. Turn on **encryption in transit** and **at rest**. Set an AUTH token, or use RBAC with a user, and store it in
   Secrets Manager.
3. Use the primary endpoint with TLS:

   ```
   rediss://:<auth-token>@master.flyzenia-<env>.xxxxxx.euw2.cache.amazonaws.com:6379/0?ssl_cert_reqs=required
   ```

   Celery needs `ssl_cert_reqs` in the URL when the scheme is `rediss://`.

Don't use cluster mode: Celery and the code expect a single logical database.

---

## 7. Email (Amazon SES)

1. **SES → Identities:** verify the domain `flyzenia.com`. Publish the DKIM CNAMEs and a custom MAIL FROM domain
   (`mail.flyzenia.com`) in Route 53, and add SPF and DMARC records.
2. **Request production access** so you can send to any address. A new SES account is in the sandbox and only
   sends to verified addresses.
3. **SMTP settings → Create SMTP credentials.** This gives you an IAM user and an SMTP password. Store both in
   Secrets Manager.
   - The API uses `email-smtp.<region>.amazonaws.com:587` with STARTTLS. This needs code gap G1 fixed.
   - Supabase Auth's own SMTP (§4.3) uses the same credentials.
4. Set up a configuration set with bounce and complaint notifications (SNS), and watch the reputation dashboard.

---

## 8. Container images and ECS

### 8.1 ECR

Create the four repositories, with scan on push and immutable tags:

```bash
for r in api console storefront edge; do
  aws ecr create-repository --repository-name flyzenia/$r --image-scanning-configuration scanOnPush=true \
    --image-tag-mutability IMMUTABLE
done
```

Add a lifecycle policy that keeps the last 30 images.

### 8.2 Build and push

Tag every image with the git SHA.

```bash
ACCOUNT=<aws-account-id>; REGION=eu-west-2; TAG=$(git rev-parse --short HEAD)
REG=$ACCOUNT.dkr.ecr.$REGION.amazonaws.com
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $REG

# API (also used by the worker and beat)
docker build --platform linux/arm64 -t $REG/flyzenia/api:$TAG services/api

# Web apps: build from the repository root (pnpm workspace). The NEXT_PUBLIC_* values are compiled into the
# browser bundle, so build once per environment.
docker build --platform linux/arm64 -f apps/console/Dockerfile \
  --build-arg NEXT_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co \
  --build-arg NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_... \
  -t $REG/flyzenia/console:$TAG-<env> .
docker build --platform linux/arm64 -f apps/storefront/Dockerfile \
  --build-arg NEXT_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co \
  --build-arg NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_... \
  -t $REG/flyzenia/storefront:$TAG-<env> .

# Edge: Caddy with the production Caddyfile (Appendix C)
docker build --platform linux/arm64 -f infra/edge.Dockerfile -t $REG/flyzenia/edge:$TAG infra

docker push --all-tags $REG/flyzenia/api   # likewise for console, storefront, edge
```

ARM64 (Graviton) Fargate is cheaper. If you build on x86 CI runners, use `docker buildx` with QEMU, or build for
`linux/amd64` and set the task's CPU architecture to match.

### 8.3 Secrets Manager

Create one secret per value under `flyzenia/<env>/`. ECS injects them as environment variables, so nothing secret
goes in a task definition or an image.

| Secret | Used by | How to generate |
|---|---|---|
| `DATABASE_URL` | api, worker, beat | §4.4 |
| `REDIS_URL` | api, worker, beat | §6 |
| `SUPABASE_SECRET_KEY` | api, worker | §4.1 |
| `PII_ENCRYPTION_KEY` | api, worker | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `MARKETING_LINK_SECRET` | api, worker | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `FORWARDED_ALLOW_IPS` | api | not secret: the VPC CIDR, e.g. `10.20.0.0/16` (the load balancer's network; see the ECS services step below) |
| `STOREFRONT_SECRET` | api, storefront (same value) | `python -c "import secrets; print(secrets.token_urlsafe(48))"`. The storefront sends it with the shopper's address (last `X-Forwarded-For` entry, added by the edge), so rate limits such as Find my booking and the contact form count per shopper rather than per storefront task |
| `PAYMENT_WEBHOOK_SECRET` | api | shared with the payment provider; signs `/v1/webhooks/payments/{gateway}` (endpoint is off while unset) |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | api, worker | §7 (after gap G1) |

**`PII_ENCRYPTION_KEY` encrypts passport numbers. If you lose it, that data is unreadable.** Keep a copy in a
second, access-controlled place (an offline vault). If you ever rotate it, existing rows need re-encrypting first.

The API refuses to start in `staging` or `production` while `PII_ENCRYPTION_KEY`, `MARKETING_LINK_SECRET` or
`STOREFRONT_SECRET` is left at its development default, or while `JOBS_MODE` is not `celery` or `DOMAIN_VERIFICATION` is not `dns`.

### 8.4 Environment variables (not secret)

**API, worker and beat** (same image):

| Variable | Value |
|---|---|
| `ENVIRONMENT` | `staging` / `production` |
| `LOG_JSON` | `true` |
| `LOG_LEVEL` | `INFO` |
| `SUPABASE_URL` | `https://<ref>.supabase.co` |
| `DATABASE_USES_TXN_POOLER` | `false` (session pooler) or `true` |
| `DATABASE_POOL_SIZE` | `10` |
| `JOBS_MODE` | `celery` |
| `REQUIRE_MFA_FOR_STAFF` | `true` |
| `CONSOLE_URL` | `https://www.flyzenia.com/crm` (the platform's CRM, for invitation and report links; agencies' links use their own website + `/crm`) |
| `STOREFRONT_URL` | `https://www.flyzenia.com` (the scheme and port are reused for brand domains) |
| `WHITE_LABEL_BASE_DOMAIN` | `brands.flyzenia.com` (brands get `<code>.brands.flyzenia.com`) |
| `EDGE_HOSTNAME` | `edge.flyzenia.com` (brands CNAME their domains here) |
| `EDGE_IP` | the edge's public IPv4, e.g. an Elastic IP (agencies point an A record here once their domain is approved) |
| `DOMAIN_VERIFICATION` | `dns` |
| `CORS_ORIGINS` | `["https://www.flyzenia.com"]` |
| `SMTP_ENABLED` | `true` (or `false` until G1 is done) |
| `SMTP_HOST` / `SMTP_PORT` | `email-smtp.<region>.amazonaws.com` / `587` |
| `MAIL_FROM` | `Flyzenia <bookings@flyzenia.com>` |
| `OFFER_TTL_SECONDS` | `1200` |
| `DOCUMENT_SCANNER` / `CLAMD_HOST` / `CLAMD_PORT` | `clamd` / the ClamAV daemon's host / `3310` (run `clamav/clamav` as a sidecar or small service, reachable only from the API) |
| `FX_FEED` | `ecb` (daily reference rates; the worker's beat runs `fx.refresh`; the API needs outbound HTTPS to `www.ecb.europa.eu`) |

Also in the Supabase dashboard, under Authentication → Sign In / Providers, turn on **Anonymous sign-ins** for
guest checkout. Consider enabling CAPTCHA there as well.

`JWT_ISSUER` is not needed: it defaults to `<SUPABASE_URL>/auth/v1`, and tokens are verified against the
project's JWKS.

**Console:**

| Variable | Value |
|---|---|
| `API_URL` | the internal API address, e.g. `http://api.flyzenia-<env>.local:8000` (Service Connect) |
| `PUBLIC_API_URL` | `https://api.flyzenia.com` (shown to partners as the docs link) |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | as at build time |
| `PORT`, `HOSTNAME` | `3000`, `0.0.0.0` |

**Storefront:** `API_URL`, `STOREFRONT_SECRET` (from Secrets Manager, same as the API's), the two `NEXT_PUBLIC_*` values, `PORT=3000`, `HOSTNAME=0.0.0.0`, and `CRM_ORIGIN`, the
internal console address (e.g. `http://console.flyzenia-<env>.local:3000`) that `/crm/*` is forwarded to. Give the
console a Service Connect name for it.

### 8.5 ECS cluster and services

1. Create the cluster `flyzenia-<env>` (Fargate) with **Container Insights** on and a **Service Connect**
   namespace `flyzenia-<env>.local`. The console, storefront and edge reach the API inside the VPC as
   `api.flyzenia-<env>.local:8000` without going through the load balancer.
2. Create two IAM roles:
   - **Execution role:** `AmazonECSTaskExecutionRolePolicy`, plus `secretsmanager:GetSecretValue` on
     `flyzenia/<env>/*`.
   - **Task role:** no AWS permissions needed by the application today. Add `elasticfilesystem:Client*` for the
     edge.
3. Create the task definitions (CPU / memory are starting points):

| Service | Image | Command | CPU / MiB | Port | Health check |
|---|---|---|---|---|---|
| `api` | `flyzenia/api` | image default (uvicorn) | 512 / 1024 | 8000 | ALB `GET /readyz` |
| `worker` | `flyzenia/api` | `celery -A app.workers.celery_app worker -l info --concurrency 4` | 512 / 1024 | — | container: `celery -A app.workers.celery_app inspect ping -d celery@$HOSTNAME` |
| `beat` | `flyzenia/api` | `celery -A app.workers.celery_app beat -l info -s /tmp/celerybeat-schedule` | 256 / 512 | — | — |
| `console` | `flyzenia/console` | image default | 512 / 1024 | 3000 | container: `GET /crm/login`; reached only through the storefront |
| `storefront` | `flyzenia/storefront` | image default | 512 / 1024 | 3000 | NLB TCP; Caddy proxies |
| `edge` | `flyzenia/edge` | image default | 256 / 512 | 80, 443 | NLB TCP 443 |

   The API image runs `uvicorn --proxy-headers` and believes `X-Forwarded-For` only from `FORWARDED_ALLOW_IPS`.
   Set it on the `api` service to the VPC CIDR (for example `10.20.0.0/16`), where the ALB's nodes live. The client
   address is then the one the ALB appended, so a caller cannot pick its own address by sending the header. Rate
   limits and audit logs depend on that. `*` would believe the caller and is refused in staging and production.

4. Create the services in the private subnets with no public IP:

   | Service | Settings |
   |---|---|
   | `api`, `console` | rolling deployment with the circuit breaker and rollback on; minimum 100% healthy, maximum 200% |
   | `worker` | Celery tasks are idempotent and acknowledged late, so rolling replacement is safe |
   | `beat` | **desired count 1, maximum 100% during deploys** (minimum 0%, maximum 100%), so two schedulers never run together and jobs never run twice |
   | `edge` | mount the EFS file system (§9) at `/data` |

5. **Auto scaling** (target tracking):

   | Service | Target | Minimum tasks |
   |---|---|---|
   | api, console, storefront | 60% CPU | 2 |
   | worker | 70% CPU, or a step policy on queue length (published as a custom metric) | 2 |

---

## 9. Load balancers, DNS and TLS

### 9.1 Certificates (ACM, same region)

One certificate for `api.flyzenia.com`, validated by DNS in Route 53. (The CRM is served on each website's own address, so it needs no certificate of its own.)

### 9.2 Application Load Balancer (`flyzenia-<env>-alb`)

- Listener 80 redirects to 443. The 443 listener uses the ACM certificate and the
  `ELBSecurityPolicy-TLS13-1-2-2021-06` policy.
- Host-based rules:

  | Host | Target group |
  |---|---|
  | `api.flyzenia.com` | `api` (port 8000, health `/readyz`) |

- Idle timeout: 120 s. Supplier calls can take a while, and console uploads go up to 11 MB.
- Optional: attach **AWS WAF** with the managed common rule set and a rate-based rule. Exclude the API's
  `/api/v1/*` and `/meta/v1/*` paths from bot-control rules, because partners call them from servers.

### 9.3 Network Load Balancer (`flyzenia-<env>-edge`)

- TCP listeners on 80 and 443 to the `edge` target group (IP targets), with **client IP preservation** on.
- Caddy terminates TLS: it gets a Let's Encrypt certificate per host the first time someone visits it, after the
  API approves the host.
- EFS file system `flyzenia-<env>-edge` (encrypted) mounted at `/data`, so certificates survive restarts. With EFS
  you can run two edge tasks; Caddy coordinates through the shared storage.

### 9.4 Route 53 records

| Record | Type | Target |
|---|---|---|
| `api.flyzenia.com` | A (alias) | ALB |
| `edge.flyzenia.com` | A (alias) | NLB |
| `www.flyzenia.com` | CNAME | `edge.flyzenia.com` |
| `*.brands.flyzenia.com` | CNAME | `edge.flyzenia.com` |
| `flyzenia.com` (apex) | A (alias) | NLB (needs its own `tenant_domains` row, below) |

The platform storefront's domain must also be a row in `tenant_domains`, or the storefront won't know which
brand it is serving. On a fresh database:

```sql
insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at, status, kind)
values ('00000000-0000-0000-0000-000000000001', 'www.flyzenia.com', true, now(), 'verified', 'platform'),
       ('00000000-0000-0000-0000-000000000001', 'flyzenia.com', false, now(), 'verified', 'platform');
```

The edge requests a certificate only for hosts in this table, so the apex needs its own row. It then serves the
same storefront as `www`.

Brands added later get `<code>.brands.flyzenia.com` automatically. A custom domain goes live after the brand
publishes the CNAME (to `edge.flyzenia.com`) and the TXT record shown in the console, and the
`tenants.verify_domains` job (every 5 minutes) confirms them.

---

## 10. First deployment, in order

1. Supabase project created, migrations applied, Auth configured (§4.1–4.3).
2. Network, Redis, SES and secrets in place (§5–7, §8.3).
3. Images built and pushed (§8.2).
4. Create the `api` service and wait for it to be healthy:
   `curl https://api.flyzenia.com/readyz` returns 200 (database and Redis reachable).
5. Create `worker` and `beat`. Check their logs for `celery@… ready` and the beat schedule.
6. Create `console`, then `storefront` and `edge`.
7. Add the platform domain row (§9.4) and the first super admin (§4.5).
8. Smoke test:
   - Sign in at `https://www.flyzenia.com/crm` and enrol TOTP. `https://api.flyzenia.com/readyz` returns 200.
   - **Flight providers:** enable the real supplier adapters for each channel. The `mock` adapter must stay off in
     production.
   - Search and book a test fare on `https://www.flyzenia.com` with a test payment method. Check that the
     booking reaches *ticketed* (this proves the worker runs) and that the confirmation email arrives.
   - **Finance → reconciliation** shows no differences.
   - `https://api.flyzenia.com/api/docs` loads.

---

## 11. Routine deployments

The order matters, because migrations must be backward compatible:

1. **Database first.** Run *Database migrations* for the environment. Write migrations as
   expand → deploy → contract: add columns or tables first, and only remove them in a later release once no
   running code uses them.
2. **Then the images:**
   - API, worker and beat, together and from the same SHA;
   - then console and storefront;
   - then edge, rarely (only when the Caddyfile changes).
3. Watch the ECS deployment circuit breakers and the alarms (§12) for 15 minutes.
4. **Rolling back:**
   - Code: redeploy the previous task definition revision (ECS *Update service → revision*).
   - Database: migrations are not rolled back automatically. Write a forward fix, or restore with point-in-time
     recovery for data errors.

If you regenerate the TypeScript client (`pnpm gen:api-client`), deploy the API before the web apps that use it.

---

## 12. Monitoring and alarms

- **Logs:** all services log JSON to CloudWatch Logs (`awslogs` driver, 30 days for staging, 90+ for
  production). Every line has a `correlation_id` that follows a request from the API into Celery jobs.
- **CloudWatch alarms** (send to SNS, then email or chat):

| Alarm | Threshold |
|---|---|
| ALB 5xx (target) | > 1% for 5 min |
| ALB target response time p95 | > 3 s for 10 min |
| ECS running tasks below desired (api, worker, console, storefront, edge) | 5 min |
| `beat` running tasks ≠ 1 | 5 min |
| ElastiCache CPU, memory, evictions | > 80% / any evictions |
| Log metric filter `circuit_opened` | ≥ 1 in 5 min (a supplier is failing) |
| Log metric filter `providers_underperforming` | ≥ 1 (a provider was paused or degraded) |
| Log metric filter `ledger reconciliation mismatch` (from `finance.reconcile`) | ≥ 1 |
| Log metric filter `unhandled_error` (API) | ≥ 5 in 10 min |
| Log metric filter `notification_failed` or `webhook_delivery_failed` | ≥ 10 in 30 min |
| Log metric filter: Celery task failures (`level` ERROR in the worker log group) | ≥ 5 in 10 min |
| SES bounce rate | > 4% |

- **Supabase:** watch database CPU, connections and disk in the dashboard (Reports), and the Advisors.
- **Uptime checks:** Route 53 health checks or CloudWatch Synthetics on `https://api.flyzenia.com/healthz`,
  `https://www.flyzenia.com/crm/login` and `https://www.flyzenia.com/`.

---

## 13. Security checklist

- [ ] Staging and production use separate Supabase projects, AWS accounts or VPCs, secrets and Redis.
- [ ] `ENVIRONMENT=production`. Dev secrets are refused at start-up; confirm the API started.
- [ ] `REQUIRE_MFA_FOR_STAFF=true`, and every staff user has TOTP enrolled.
- [ ] `seed.sql` has never been run against this database (no `@flyzenia.local` users exist).
- [ ] The `mock` supplier and `mock` payment gateway are not used in production (§14).
- [ ] The Supabase secret key and `DATABASE_URL` exist only in Secrets Manager and in the api, worker and beat
      tasks.
- [ ] The Supabase database accepts connections only from the NAT gateway IPs (network restrictions).
- [ ] ElastiCache has TLS and AUTH. EFS is encrypted. ECR scans on push.
- [ ] ALB uses TLS 1.2+ only, and HTTP redirects to HTTPS.
- [ ] Copies of `PII_ENCRYPTION_KEY` and `MARKETING_LINK_SECRET` are kept somewhere other than AWS.
- [ ] CloudTrail is on, and the root account has MFA with no access keys.
- [ ] Point-in-time recovery is enabled for the production Supabase project, and you have tested a restore.
- [ ] GitHub `production` environment requires reviewers for migrations and deploys.

---

## 14. Things that are still development-only

These parts of the code are placeholders that must be replaced or configured before taking real money:

| Area | Today | Before going live |
|---|---|---|
| Payments | `PAYMENT_GATEWAY=mock` is the only option | Implement a real gateway in `app/modules/payments/gateway.py` (e.g. Stripe or Adyen) and add its keys to Secrets Manager |
| Suppliers | Only the `mock` adapter exists (`app/suppliers/`) | Implement the real GDS / NDC / aggregator adapters, add them in **Flight providers**, and keep supplier credentials in Secrets Manager (the database stores only a reference) |
| Email | Plain SMTP without login (gap G1) | Add STARTTLS and login, then use SES |
| Tax, invoicing PDFs | Not built | Add them if your market requires them |

---

## 15. Rough monthly cost (production, eu-west-2, light traffic)

| Item | Approx. USD / month |
|---|---|
| Fargate (2 api, 2 worker, 1 beat, 2 console, 2 storefront, 1 edge; ARM) | 150–200 |
| ALB + NLB | 40–50 |
| NAT gateways (2) + data | 70–100 |
| ElastiCache t4g.small × 2 | 50 |
| EFS, ECR, CloudWatch, Secrets Manager, Route 53 | 20–40 |
| SES | < 5 at low volume |
| Supabase Pro + compute add-on + PITR | 25 + compute (from ~10) + PITR (~100) |
| **Total** | **≈ 470–550** |

Staging can run at roughly a third of that: single tasks, one NAT gateway, no replica, no PITR.

---

## Appendix A: Dockerfiles for the web apps

Both apps use `output: "standalone"` and import workspace packages, so build from the repository root.

`apps/console/Dockerfile` (the storefront is identical, with `console` replaced by `storefront`):

```dockerfile
FROM node:22-alpine AS base
RUN corepack enable
WORKDIR /repo

FROM base AS build
ARG NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
ENV NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL \
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY \
    NEXT_TELEMETRY_DISABLED=1
COPY pnpm-lock.yaml pnpm-workspace.yaml package.json ./
COPY packages ./packages
COPY apps/console ./apps/console
RUN pnpm install --frozen-lockfile --filter @flyzenia/console...
RUN pnpm --filter @flyzenia/console build && mkdir -p apps/console/public

FROM node:22-alpine AS run
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup -S app && adduser -S app -G app
COPY --from=build --chown=app:app /repo/apps/console/.next/standalone ./
COPY --from=build --chown=app:app /repo/apps/console/.next/static ./apps/console/.next/static
COPY --from=build --chown=app:app /repo/apps/console/public ./apps/console/public
USER app
EXPOSE 3000
CMD ["node", "apps/console/server.js"]
```

The `mkdir -p …/public` keeps the `COPY` working: the apps' `public/` folders are empty and not tracked by git. Add a `.dockerignore` at the root that excludes
`**/node_modules`, `**/.next`, `services/`, `.git` and every `.env*` file.

## Appendix B: GitHub Actions deploy workflow

Use GitHub's OIDC to assume an AWS role instead of storing AWS keys. Trust policy subject:
`repo:accureum-blip/flyzenia:environment:<env>`. Permissions: ECR push, `ecs:RegisterTaskDefinition`,
`ecs:UpdateService`, `ecs:DescribeServices`, and `iam:PassRole` for the two task roles.

`.github/workflows/deploy.yml`:

```yaml
name: Deploy
on:
  workflow_dispatch:
    inputs:
      environment: { type: choice, options: [staging, production], required: true }
permissions: { id-token: write, contents: read }
jobs:
  deploy:
    runs-on: ubuntu-24.04-arm
    environment: ${{ inputs.environment }}
    env:
      REGION: eu-west-2
      CLUSTER: flyzenia-${{ inputs.environment == 'production' && 'prod' || 'staging' }}
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with: { role-to-assume: "${{ secrets.AWS_DEPLOY_ROLE_ARN }}", aws-region: "${{ env.REGION }}" }
      - id: ecr
        uses: aws-actions/amazon-ecr-login@v2
      - name: Build and push
        env:
          REG: ${{ steps.ecr.outputs.registry }}
          TAG: ${{ github.sha }}
        run: |
          docker build -t $REG/flyzenia/api:$TAG services/api
          for app in console storefront; do
            docker build -f apps/$app/Dockerfile \
              --build-arg NEXT_PUBLIC_SUPABASE_URL=${{ vars.NEXT_PUBLIC_SUPABASE_URL }} \
              --build-arg NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=${{ vars.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY }} \
              -t $REG/flyzenia/$app:$TAG .
          done
          for r in api console storefront; do docker push $REG/flyzenia/$r:$TAG; done
      - name: Roll out (API, worker and beat first, then the web apps)
        env:
          IMAGE_PREFIX: ${{ steps.ecr.outputs.registry }}/flyzenia
          TAG: ${{ github.sha }}
        run: |
          deploy() {  # $1 service, $2 image repository
            def=$(aws ecs describe-services --cluster $CLUSTER --services $1 --query 'services[0].taskDefinition' --output text)
            aws ecs describe-task-definition --task-definition $def --query taskDefinition > td.json
            jq --arg img "$IMAGE_PREFIX/$2:$TAG" '.containerDefinitions[0].image=$img
              | del(.taskDefinitionArn,.revision,.status,.requiresAttributes,.compatibilities,.registeredAt,.registeredBy)' td.json > new.json
            arn=$(aws ecs register-task-definition --cli-input-json file://new.json --query taskDefinition.taskDefinitionArn --output text)
            aws ecs update-service --cluster $CLUSTER --service $1 --task-definition $arn > /dev/null
          }
          deploy api api; deploy worker api; deploy beat api
          aws ecs wait services-stable --cluster $CLUSTER --services api worker beat
          deploy console console; deploy storefront storefront
          aws ecs wait services-stable --cluster $CLUSTER --services console storefront
```

Store `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` as environment **variables** (they are
public). Run *Database migrations* before *Deploy*.

## Appendix C: production edge image

`infra/edge.Dockerfile`:

```dockerfile
FROM caddy:2-alpine
COPY Caddyfile.prod /etc/caddy/Caddyfile
```

`infra/Caddyfile.prod`:

```
{
	email ops@flyzenia.com
	storage file_system /data/caddy
	on_demand_tls {
		ask http://api.flyzenia-<env>.local:8000/v1/edge/tls-allowed
	}
}

http:// {
	redir https://{host}{uri} permanent
}

https:// {
	tls {
		on_demand
	}
	encode zstd gzip
	header Strict-Transport-Security "max-age=31536000; includeSubDomains"
	reverse_proxy storefront.flyzenia-<env>.local:3000 {
		header_up X-Forwarded-Proto https
	}
}
```

The `ask` endpoint also approves `www.flyzenia.com`, because it is a verified domain of the active platform
tenant (§9.4). Let's Encrypt allows 50 certificates per registered domain per week; brand custom domains each
count against their own domain.

## Appendix D: environment variable reference (API)

All settings are in `services/api/app/core/config.py`; names are case-insensitive environment variables.

| Variable | Default | Notes |
|---|---|---|
| `ENVIRONMENT` | `local` | `staging` / `production` turn on the start-up checks |
| `DATABASE_URL` | local Postgres | secret |
| `DATABASE_USES_TXN_POOLER` | `false` | `true` for Supavisor port 6543 |
| `DATABASE_POOL_SIZE` | `10` | per task |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | secret in AWS (contains the AUTH token) |
| `SUPABASE_URL` | `http://127.0.0.1:54321` | |
| `SUPABASE_SECRET_KEY` | — | secret; invitations and Storage |
| `SUPABASE_JWT_SECRET` | — | only for legacy HS256 projects; leave unset |
| `JWT_AUDIENCE` / `JWT_ISSUER` | `authenticated` / derived | leave as is |
| `CONSOLE_URL`, `STOREFRONT_URL` | localhost | public URLs |
| `WHITE_LABEL_BASE_DOMAIN`, `EDGE_HOSTNAME`, `DOMAIN_VERIFICATION` | `localhost`, `edge.flyzenia.local`, `mock` | `dns` outside local/test |
| `EDGE_IP` | empty | IPv4 of the edge; empty shows agencies only the CNAME |
| `PARTNER_APPLICATION_RATE_LIMIT` | `5` | per IP per hour |
| `REQUIRE_MFA_FOR_STAFF` | `false` | `true` in production |
| `JOBS_MODE` | `celery` | must be `celery` outside local/test |
| `PII_ENCRYPTION_KEY` | dev key | secret; required outside local/test |
| `MARKETING_LINK_SECRET` | dev value | secret; required outside local/test |
| `STOREFRONT_SECRET` | dev value | secret shared with the storefront; required outside local/test |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxies whose `X-Forwarded-For` is believed (VPC CIDR on AWS); `*` refused outside local/test |
| `MARKETING_CLICKS_PER_MINUTE` | `30` | per link |
| `MARKETING_VISITOR_CLICKS_PER_HOUR` | `20` | per visitor and channel |
| `PAYMENT_WEBHOOK_SECRET` | unset | secret; enables the chargeback webhook |
| `OFFER_TTL_SECONDS` | `1200` | |
| `PAYMENT_GATEWAY` | `mock` | only `mock` exists today (§14) |
| `DOCUMENT_SCANNER`, `CLAMD_HOST`, `CLAMD_PORT` | `mock`, `127.0.0.1`, `3310` | `clamd` in production; `mock` only rejects the EICAR test file |
| `FX_FEED`, `FX_FEED_MAX_CHANGE_PCT` | `ecb`, `15` | `off` keeps exchange rates manual |
| `CORPORATE_APPROVAL_HOURS`, `CORPORATE_APPROVAL_REMINDER_HOURS` | `24`, `4` | how long a trip waits for approval (never later than 3 h before departure) and when the one reminder goes |
| `SMTP_ENABLED`, `SMTP_HOST`, `SMTP_PORT`, `MAIL_FROM` | Mailpit | see gap G1 |
| `CORS_ORIGINS` | localhost list | JSON list of the console and storefront origins |
| `LOG_LEVEL`, `LOG_JSON` | `INFO`, `true` | |
