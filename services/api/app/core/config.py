import ipaddress
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_PII_KEY = "ZGV2LW9ubHktcGlpLWtleS0zMmJ5dGVzLWxvbmctISE="  # base64 of 32 bytes; dev only
DEV_MARKETING_LINK_SECRET = "dev-only-marketing-link-secret-change-me"  # noqa: S105
DEV_STOREFRONT_SECRET = "dev-only-storefront-secret-change-me"  # noqa: S105


class Settings(BaseSettings):
    """Runtime configuration. Values come from environment variables (or .env locally)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    service_name: str = "flyzenia-api"
    log_level: str = "INFO"
    log_json: bool = True

    # Direct Postgres connection used by the backend (owner role; bypasses RLS
    # unless the request context switches to `authenticated`).
    database_url: SecretStr = SecretStr("postgresql+asyncpg://postgres:postgres@127.0.0.1:54322/postgres")
    # Set true when connecting through Supavisor in transaction mode (port 6543).
    database_uses_txn_pooler: bool = False
    database_pool_size: int = 10

    redis_url: str = "redis://127.0.0.1:6379/0"

    supabase_url: str = "http://127.0.0.1:54321"
    # Legacy HS256 JWT secret. Only needed if the project still signs with it;
    # otherwise tokens are verified against the project's JWKS.
    supabase_jwt_secret: SecretStr | None = None
    jwt_audience: str = "authenticated"
    jwt_issuer: str | None = None  # defaults to <supabase_url>/auth/v1
    # Secret (service role) key: GoTrue admin API (partner invitations) and Storage (partner documents).
    supabase_secret_key: SecretStr | None = None

    # The platform's CRM (the console app, served under /crm on the main website). Brands' CRMs are at their own
    # primary domain + /crm. Invitation and report links point here.
    console_url: str = "http://localhost:3000/crm"
    # White-label (Phase 8). Each brand gets <code>.<white_label_base_domain>; custom domains point a CNAME at
    # edge_hostname and prove ownership with a TXT record. "mock" verification (local/test) treats domains under
    # .localhost and .test as correctly configured and every other domain as missing its record.
    white_label_base_domain: str = "localhost"
    edge_hostname: str = "edge.flyzenia.local"
    # The edge's public IPv4 address, shown to agencies as an A record once the platform approves their domain
    # (the CNAME to edge_hostname is offered as the alternative). Empty: only the CNAME is shown.
    edge_ip: str = ""
    # Proxies whose X-Forwarded-For is believed (uvicorn reads the same FORWARDED_ALLOW_IPS variable): addresses or
    # networks, comma-separated, e.g. the VPC CIDR the load balancer sits in. The client is then the rightmost
    # address not in this list, i.e. the one the load balancer itself added. "*" would take the leftmost address,
    # which callers can forge, so it is refused outside local/test.
    forwarded_allow_ips: str = "127.0.0.1"
    domain_verification: Literal["dns", "mock"] = "mock"
    storefront_url: str = "http://localhost:3000"

    # Public partner applications per client IP per hour.
    partner_application_rate_limit: int = 5

    # Privileged (platform staff) routes require an MFA-verified session (aal2).
    require_mfa_for_staff: bool = False

    # "celery": jobs go to the worker queue. "inline": run in-process after commit (tests/local without workers).
    jobs_mode: Literal["celery", "inline"] = "celery"

    # Application-level encryption for passport / ID numbers. The default is a well-known
    # development key and is refused outside local/test.
    pii_encryption_key: SecretStr = SecretStr(DEV_PII_KEY)

    # Signs marketing deeplinks / campaign links and the attribution cookie (Phase 10). Refused outside local/test
    # when left at the development default.
    marketing_link_secret: SecretStr = SecretStr(DEV_MARKETING_LINK_SECRET)
    # Shared with the storefront servers (STOREFRONT_SECRET there too). Their calls carry the shopper's own address
    # in x-shopper-ip with this secret in x-storefront-secret; the API then rate-limits and audits by the shopper,
    # not by the storefront server. Refused outside local/test when left at the development default.
    storefront_secret: SecretStr = SecretStr(DEV_STOREFRONT_SECRET)
    # Clicks recorded per visitor address per minute (POST /v1/marketing/clicks).
    marketing_clicks_per_minute: int = 30
    marketing_visitor_clicks_per_hour: int = 20

    offer_ttl_seconds: int = 1200
    payment_gateway: Literal["mock"] = "mock"
    # Signs the payment provider's webhooks (POST /v1/webhooks/payments/{gateway}); unset disables the endpoint.
    payment_webhook_secret: SecretStr | None = None

    # Malware scanning of uploaded documents: clamd in production, mock (EICAR only) locally.
    document_scanner: Literal["clamd", "mock", "off"] = "mock"
    clamd_host: str = "127.0.0.1"
    clamd_port: int = 3310
    # Exchange rates: the ECB daily reference rates (EUR-based; crosses derived), refreshed by a daily job and
    # on demand from Settings. "off" keeps rates manual. A move larger than fx_feed_max_change_pct is held back.
    # Corporate approvals stay open this long (but close 3 hours before departure); an approval after the
    # airline's offer expired re-prices the same flights. Approvers get one reminder after the reminder delay.
    corporate_approval_hours: int = 24
    corporate_approval_reminder_hours: int = 4
    fx_feed: Literal["ecb", "off"] = "ecb"
    fx_feed_url: str = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
    fx_feed_max_change_pct: float = 15.0
    smtp_enabled: bool = True
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 54325          # Mailpit from `supabase start`
    # A real mail service (Amazon SES: email-smtp.<region>.amazonaws.com:587) needs a login over STARTTLS.
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    mail_from: str = "Flyzenia <bookings@flyzenia.local>"

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:3001",
                                 "http://127.0.0.1:3000", "http://127.0.0.1:3001"]
    )

    @field_validator("edge_ip")
    @classmethod
    def _ipv4(cls, v: str) -> str:
        v = v.strip()
        if v and not isinstance(ipaddress.ip_address(v), ipaddress.IPv4Address):
            raise ValueError("EDGE_IP must be an IPv4 address")
        return v

    @field_validator("forwarded_allow_ips")
    @classmethod
    def _forwarded(cls, v: str) -> str:
        for item in (x.strip() for x in v.split(",")):
            if item and item != "*":
                ipaddress.ip_network(item, strict=False)  # raises for anything that is not an address or network
        return v.strip()

    @model_validator(mode="after")
    def _no_dev_secrets_outside_local(self) -> "Settings":
        if self.environment in ("staging", "production"):
            if self.pii_encryption_key.get_secret_value() == DEV_PII_KEY:
                raise ValueError("PII_ENCRYPTION_KEY must be set outside local/test")
            if self.marketing_link_secret.get_secret_value() == DEV_MARKETING_LINK_SECRET:
                raise ValueError("MARKETING_LINK_SECRET must be set outside local/test")
            if self.storefront_secret.get_secret_value() == DEV_STOREFRONT_SECRET:
                raise ValueError("STOREFRONT_SECRET must be set outside local/test")
            if "*" in (x.strip() for x in self.forwarded_allow_ips.split(",")):
                raise ValueError("FORWARDED_ALLOW_IPS must list the load balancer's network, not '*'")
            if self.jobs_mode != "celery":
                raise ValueError("JOBS_MODE must be 'celery' outside local/test")
            if self.domain_verification != "dns":
                raise ValueError("DOMAIN_VERIFICATION must be 'dns' outside local/test")
        return self

    @property
    def jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def expected_issuer(self) -> str:
        return self.jwt_issuer or f"{self.supabase_url.rstrip('/')}/auth/v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
