from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # Privileged (platform staff) routes require an MFA-verified session (aal2).
    require_mfa_for_staff: bool = False

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:3001",
                                 "http://127.0.0.1:3000", "http://127.0.0.1:3001"]
    )

    @property
    def jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def expected_issuer(self) -> str:
        return self.jwt_issuer or f"{self.supabase_url.rstrip('/')}/auth/v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
