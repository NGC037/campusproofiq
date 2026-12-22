"""Shared test fixtures for Phase 1.1 backend tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def unconfigured_settings() -> Settings:
    """Test settings with no DATABASE_URL configured (safe for unit/API tests)."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        debug=False,
        database_url=None,
        log_format="json",
        log_level="INFO",
    )


@pytest.fixture
async def async_client(unconfigured_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Async HTTP client bound to a freshly created FastAPI app with lifespan."""
    application = create_app(unconfigured_settings)
    async with application.router.lifespan_context(application):
        transport = ASGITransport(app=application, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client
