# Deploying on one AWS Lightsail server

The low-cost way to run Flyzenia: one Lightsail server runs the API, background jobs, Redis, the website and the
console in Docker. Supabase stays hosted (database, sign-in, file storage). For the larger, scalable setup see
[DEPLOYMENT_AWS.md](DEPLOYMENT_AWS.md).

```
            internet ──► Caddy (80/443, Let's Encrypt certificates)
                           ├─ api.<domain>                  ──► api (FastAPI)
                           ├─ www.<domain>, agency domains  ──► storefront ──/crm──► console
                           └─ <domain>                      ──► redirect to www
   api, worker, beat (Celery) ──► redis          everything ──► Supabase (hosted)
```

Files: `infra/lightsail/` (compose file, Caddyfile, `env.example`, `bootstrap.sh`, `deploy.sh`) and
`.github/workflows/deploy.yml`.

## Cost

| Item | Monthly |
|---|---|
| Lightsail 4 GB / 2 vCPU (Linux, includes a static IP and 4 TB transfer) | about $24 |
| Lightsail 8 GB, if you turn on virus scanning (ClamAV needs ~1.5 GB) | about $44 instead |
| Supabase | Free tier, or Pro at $25 for production (backups, no pausing) |
| GitHub Actions and image registry | free within the included minutes and storage |
| Amazon SES email | about $0.10 per 1,000 emails |

## How a deploy works

1. A push to `main` runs CI (tests).
2. When CI passes, **Deploy** builds the API, console and storefront images and pushes them to GitHub's
   container registry, tagged with the commit.
3. It copies `infra/lightsail/*` to the server over SSH and runs `deploy.sh <commit>`, which pulls the images,
   restarts the containers and waits for the API's `/readyz`. If the API does not become ready, it goes back
   to the previous version and the job fails.

The pipeline has no AWS keys: it only holds the server's SSH key. Database migrations are not run by the deploy:
run **DB migrate** (`db-migrate.yml`) first for a change that needs one. You can also start **Deploy** by hand
from the Actions tab.

## One-time setup

### 1. The server (AWS console, or the CLI with your own profile)

- Lightsail > Create instance > Linux, **Ubuntu 24.04**, 4 GB plan, same region as Supabase (us-east-1).
- Networking: attach a **static IP**; in the IPv4 firewall allow **22, 80, 443** (TCP) and **443 (UDP)**.
  Limit 22 to your own IP if you can (GitHub's runners need it too, so in practice leave it open and rely on
  key-only SSH, which is Ubuntu's default).
- Make a dedicated deploy key on your machine: `ssh-keygen -t ed25519 -f ~/.ssh/flyzenia-deploy -N ""`, and add
  the `.pub` line to `/home/ubuntu/.ssh/authorized_keys` on the server.

### 2. DNS (wherever the domain is registered)

| Record | Value |
|---|---|
| `A <domain>` | static IP |
| `A www.<domain>` | static IP |
| `A api.<domain>` | static IP |
| `A edge.<domain>` | static IP (agencies point their own domains here with a CNAME) |
| `A *.brands.<domain>` | static IP (agency sites `<code>.brands.<domain>`) |

### 3. Prepare the server

```bash
scp infra/lightsail/* ubuntu@<ip>:/tmp/
ssh ubuntu@<ip> 'sudo mkdir -p /opt/flyzenia && sudo chown ubuntu /opt/flyzenia && cp /tmp/{docker-compose.yml,Caddyfile,env.example,deploy.sh,bootstrap.sh} /opt/flyzenia/ && bash /opt/flyzenia/bootstrap.sh'
```

`bootstrap.sh` installs Docker, adds 2 GB swap, turns on automatic security updates and writes
`/opt/flyzenia/env/{api,web,edge}.env` with new random secrets. Then on the server fill every `<...>` value in
those three files (`nano /opt/flyzenia/env/api.env`). For passwords and keys use the helper, which asks for
the value without showing it or keeping it in shell history, and writes it to every file that needs it:
`ssh -t ubuntu@<ip> bash /opt/flyzenia/set-env.sh SUPABASE_SECRET_KEY` (`DATABASE_URL` may be pasted as
Supabase shows it). **Save `PII_ENCRYPTION_KEY` in your password manager**:
without it, encrypted customer data cannot be read. `deploy.sh` refuses to run while placeholders remain.

### 4. The database

- Production should be its own Supabase project (the current hosted project has demo users and data; keep it as
  staging). Run **DB migrate** against it.
- Register the website's address as the platform brand's domain (the website picks the brand from the address):

  ```sql
  insert into public.tenant_domains (tenant_id, domain, is_primary, verified_at, status, kind)
  values ('00000000-0000-0000-0000-000000000001', 'www.<domain>', true, now(), 'verified', 'platform');
  ```

- Supabase > Authentication > URL configuration: Site URL `https://www.<domain>`, and add
  `https://www.<domain>/**` to the redirect URLs.

### 5. Email

Amazon SES: verify the domain (SES adds DKIM records to your DNS), ask AWS to move the account out of the sandbox,
create SMTP credentials and put them in `env/api.env` (`SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS=true`,
port 587). Any other SMTP provider works the same way.

### 6. GitHub (repository > Settings)

- **Environments > New environment `production`**, with these secrets. Add yourself as a required reviewer if
  you want to approve each deploy.

  | Secret | Value |
  |---|---|
  | `LIGHTSAIL_HOST` | the static IP |
  | `LIGHTSAIL_SSH_KEY` | contents of `~/.ssh/flyzenia-deploy` (the private key) |
  | `LIGHTSAIL_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 <ip>`, after checking the fingerprint matches the one Lightsail shows |

- **Secrets and variables > Actions > Variables**: `NEXT_PUBLIC_SUPABASE_URL` and
  `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (public values, baked into the browser code), and `DEPLOY_ENABLED` =
  `true` (deploys do nothing until it is set).
- For **DB migrate**: `SUPABASE_ACCESS_TOKEN`, `SUPABASE_PROJECT_REF`, `SUPABASE_DB_PASSWORD` in the
  `production` environment.

### 7. First deploy

Actions > Deploy > Run workflow. Then open `https://www.<domain>`, `https://www.<domain>/crm` and
`https://api.<domain>/readyz`. The first visit to each address takes a few seconds while its certificate is
issued.

## Running it

```bash
ssh ubuntu@<ip>
cd /opt/flyzenia
docker compose ps                     # state of each service
docker compose logs -f --tail 100 api # logs (also worker, beat, storefront, console, edge)
cat .deployed-tag                     # commit that is live
TAG=$(cat .deployed-tag) IMAGE_OWNER=<github owner, lowercase> docker compose restart api
```

- **Roll back**: Actions > Deploy > Run workflow on an older commit, or on the server
  `bash deploy.sh <older commit> <owner>` (log in to ghcr.io first if the repository is private).
- **Change a setting**: edit `env/*.env`, then re-run the last deploy (or `docker compose up -d` with `TAG` and
  `IMAGE_OWNER` set).
- **Virus scanning**: on an 8 GB server set `DOCUMENT_SCANNER=clamd` in `env/api.env`; `deploy.sh` then starts
  the `clamav` service too.
- **Backups**: the database is Supabase's (daily backups on Pro). The server holds only Redis (queued jobs and
  caches) and certificates, so a lost server is rebuilt with steps 1, 3 and 7. Turn on Lightsail automatic
  snapshots if you want a faster rebuild.

## Before taking real customers

Payments still use the mock gateway (`PAYMENT_GATEWAY=mock`); a real payment provider has to be connected first.
Also set supplier accounts to production credentials in the console under Providers.
