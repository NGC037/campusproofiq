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

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            origins = [origin.strip() for origin in value.split(",") if origin.strip()]
            return origins
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("CORS_ALLOWED_ORIGINS must be a comma-separated string or list.")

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

    @field_validator("database_url", mode="before")
    @classmethod
    def _empty_database_url_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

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
