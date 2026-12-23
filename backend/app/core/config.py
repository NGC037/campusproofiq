"""Validated application configuration powered by Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnvironment = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["json", "text"]

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_ROOT.parent
_DEFAULT_ENV_FILES = (_REPO_ROOT / ".env", _BACKEND_ROOT / ".env")


class Settings(BaseSettings):
    """Typed, validated runtime configuration.

    Secrets are stored as ``SecretStr`` so they are masked in ``repr()`` and
    never emitted accidentally in logs or error payloads.
    """

    model_config = SettingsConfigDict(
        env_file=_DEFAULT_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = Field(default="CampusProof IQ", min_length=1, max_length=100)
    app_env: AppEnvironment = "development"
    debug: bool = False
    api_v1_prefix: str = Field(default="/api/v1", pattern=r"^/[a-zA-Z0-9/_-]+$")
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # Logging
    log_level: LogLevel = "INFO"
    log_format: LogFormat = "json"

    # Database (PostgreSQL + Psycopg 3)
    database_url: SecretStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)
    db_echo: bool = False
    db_readiness_timeout_seconds: float = Field(default=3.0, gt=0.1, le=30.0)

    # Authentication & Session Lifetimes (opaque hashed tokens; no MFA)
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_ttl_days: int = Field(default=14, ge=1, le=90)
    activation_token_ttl_hours: int = Field(default=48, ge=1, le=168)
    password_reset_token_ttl_minutes: int = Field(default=30, ge=5, le=120)
    auth_cookie_secure: bool = True
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_refresh_cookie_name: str = Field(default="cpq_refresh", min_length=1, max_length=64)

    # Argon2id Password Hashing Parameters
    argon2_time_cost: int = Field(default=3, ge=1, le=10)
    argon2_memory_cost_kib: int = Field(default=65536, ge=8192, le=524288)
    argon2_parallelism: int = Field(default=4, ge=1, le=16)

    # Password Policy
    password_min_length: int = Field(default=10, ge=8, le=128)
    password_max_length: int = Field(default=128, ge=32, le=256)

    # PostgreSQL-Backed Rate Limiting (DEC-026 — no Redis)
    rate_limit_enabled: bool = True
    rate_limit_login_max: int = Field(default=10, ge=1, le=1000)
    rate_limit_login_window_seconds: int = Field(default=300, ge=10, le=86400)
    rate_limit_activate_max: int = Field(default=10, ge=1, le=1000)
    rate_limit_activate_window_seconds: int = Field(default=900, ge=10, le=86400)
    rate_limit_forgot_max: int = Field(default=5, ge=1, le=1000)
    rate_limit_forgot_window_seconds: int = Field(default=900, ge=10, le=86400)
    rate_limit_reset_max: int = Field(default=10, ge=1, le=1000)
    rate_limit_reset_window_seconds: int = Field(default=900, ge=10, le=86400)
    rate_limit_refresh_max: int = Field(default=30, ge=1, le=2000)
    rate_limit_refresh_window_seconds: int = Field(default=300, ge=10, le=86400)

    # Proxy Trust (only trust X-Forwarded-For when immediate peer is trusted)
    trust_proxy_headers: bool = False
    trusted_proxy_ips: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Authenticated encryption key for short-lived outbox delivery secrets (AES-256-GCM)
    # Must be a base64-encoded 32-byte key supplied via runtime env. NEVER commit keys.
    delivery_encryption_key: SecretStr | None = None
    delivery_encryption_key_version: str = Field(default="v1", min_length=1, max_length=32)

    # Bulk institutional import safety limits
    import_max_file_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    import_max_rows: int = Field(default=2000, ge=1, le=20000)
    import_max_uncompressed_bytes: int = Field(
        default=25 * 1024 * 1024, ge=1024 * 1024, le=200 * 1024 * 1024
    )
    import_preview_ttl_hours: int = Field(default=24, ge=1, le=168)

    # Outbox relay defaults (standalone CLI worker, NOT auto-started in FastAPI)
    outbox_batch_size: int = Field(default=25, ge=1, le=200)
    outbox_poll_interval_seconds: float = Field(default=2.0, gt=0.1, le=300.0)
    outbox_stale_after_seconds: int = Field(default=300, ge=30, le=86400)

    @field_validator("cors_allowed_origins", "trusted_proxy_ips", mode="before")
    @classmethod
    def _parse_comma_list(cls, value: object) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("Value must be a comma-separated string or list.")

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.upper()
        return value

    @field_validator("log_format", mode="before")
    @classmethod
    def _normalize_log_format(cls, value: object) -> object:
        if isinstance(value, str):
            return value.lower()
        return value

    @field_validator("database_url", "delivery_encryption_key", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("delivery_encryption_key")
    @classmethod
    def _validate_delivery_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        import base64
        import binascii

        raw = value.get_secret_value().strip()
        try:
            decoded = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("DELIVERY_ENCRYPTION_KEY must be valid base64.") from exc
        if len(decoded) != 32:
            raise ValueError(
                "DELIVERY_ENCRYPTION_KEY must decode to exactly 32 bytes (AES-256)."
            )
        return SecretStr(raw)

    @field_validator("database_url")
    @classmethod
    def _validate_database_url_scheme(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw.startswith("postgresql+psycopg://"):
            raise ValueError(
                "DATABASE_URL must use the Psycopg 3 driver scheme: 'postgresql+psycopg://...'."
            )
        return SecretStr(raw)

    @model_validator(mode="after")
    def _enforce_environment_safety(self) -> Settings:
        if self.app_env in {"staging", "production"}:
            if self.debug:
                raise ValueError(f"DEBUG cannot be enabled in '{self.app_env}' environment.")
            if self.database_url is None:
                raise ValueError(
                    f"DATABASE_URL is required in '{self.app_env}' environment."
                )
            if "*" in self.cors_allowed_origins:
                raise ValueError(
                    f"Wildcard CORS origin '*' is not permitted in '{self.app_env}' environment."
                )
            if not self.auth_cookie_secure:
                raise ValueError(
                    f"AUTH_COOKIE_SECURE must be true in '{self.app_env}' environment."
                )
        if self.auth_cookie_samesite == "none" and not self.auth_cookie_secure:
            raise ValueError("AUTH_COOKIE_SECURE must be true when SameSite='none'.")
        if self.password_min_length > self.password_max_length:
            raise ValueError("PASSWORD_MIN_LENGTH cannot exceed PASSWORD_MAX_LENGTH.")
        return self

    @property
    def is_database_configured(self) -> bool:
        """Return True when a validated database URL is configured."""
        return self.database_url is not None

    def get_database_url(self) -> str:
        """Return the Psycopg 3 URL for SQLAlchemy (async or sync).

        Raises ``ValueError`` with a clear non-secret message if unconfigured.
        """
        if self.database_url is None:
            raise ValueError(
                "DATABASE_URL is not configured. Set it in '.env' or process environment."
            )
        return self.database_url.get_secret_value()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance for dependency injection."""
    return Settings()
