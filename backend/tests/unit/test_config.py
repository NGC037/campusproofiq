"""Unit tests for Pydantic Settings validation and environment safety."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_dev_settings_allow_blank_database_url() -> None:
    settings = Settings(_env_file=None, app_env="development", database_url="")  # type: ignore[call-arg]
    assert settings.database_url is None
    assert settings.is_database_configured is False
    assert settings.cors_allowed_origins == ["http://localhost:3000"]


def test_get_database_url_raises_clear_error_when_unconfigured() -> None:
    settings = Settings(_env_file=None, app_env="test", database_url=None)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="DATABASE_URL is not configured"):
        settings.get_database_url()


def test_database_url_requires_psycopg3_scheme() -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg://"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="development",
            database_url="postgresql://user:pass@localhost:5432/db",  # type: ignore[arg-type]
        )


def test_database_url_is_masked_in_repr() -> None:
    secret_url = "postgresql+psycopg://app_user:super_secret_pw@127.0.0.1:5432/campusproof"
    settings = Settings(_env_file=None, app_env="test", database_url=secret_url)  # type: ignore[call-arg]
    assert settings.is_database_configured is True
    assert "super_secret_pw" not in repr(settings)
    assert settings.get_database_url() == secret_url


@pytest.mark.parametrize("env", ["staging", "production"])
def test_staging_and_production_require_database_url(env: str) -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings(_env_file=None, app_env=env, database_url=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("env", ["staging", "production"])
def test_staging_and_production_reject_debug(env: str) -> None:
    with pytest.raises(ValidationError, match="DEBUG cannot be enabled"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env=env,
            debug=True,
            database_url="postgresql+psycopg://u:p@127.0.0.1:5432/db",  # type: ignore[arg-type]
        )


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            cors_allowed_origins="*",  # type: ignore[arg-type]
            database_url="postgresql+psycopg://u:p@127.0.0.1:5432/db",  # type: ignore[arg-type]
        )


def test_cors_comma_separated_parsing() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        cors_allowed_origins="http://localhost:3000, https://app.example.edu ",  # type: ignore[arg-type]
    )
    assert settings.cors_allowed_origins == [
        "http://localhost:3000",
        "https://app.example.edu",
    ]
