"""API startup, health endpoints, and request-ID behavior tests.

NOTE: Database unavailability test uses a test double; these tests do NOT
claim a live PostgreSQL integration test.
"""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import DatabaseManager, ReadinessState, get_db_manager
from app.main import create_app


class _UnavailableDbStub(DatabaseManager):
    """Test double simulating an unreachable PostgreSQL server."""

    async def check_readiness(self) -> ReadinessState:
        return "unavailable"


class _ReadyDbStub(DatabaseManager):
    """Test double simulating a reachable PostgreSQL server."""

    async def check_readiness(self) -> ReadinessState:
        return "ok"


async def test_liveness_returns_ok_and_generates_request_id(async_client: AsyncClient) -> None:
    resp = await async_client.get("/api/v1/health/live")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "service": "CampusProof IQ",
        "environment": "test",
    }
    req_id = resp.headers.get("X-Request-ID")
    assert req_id is not None and len(req_id) > 0


async def test_valid_incoming_request_id_is_echoed(async_client: AsyncClient) -> None:
    resp = await async_client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "trace-1234.ok"},
    )
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "trace-1234.ok"


async def test_invalid_incoming_request_id_is_replaced(async_client: AsyncClient) -> None:
    unsafe_id = "bad header\r\ninjected"
    resp = await async_client.get("/api/v1/health/live", headers={"X-Request-ID": unsafe_id})
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] != unsafe_id


async def test_readiness_returns_503_when_database_unconfigured(
    async_client: AsyncClient,
) -> None:
    resp = await async_client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {"database": "unconfigured"},
    }


async def test_readiness_returns_503_when_database_unavailable_stub(
    unconfigured_settings: Settings,
) -> None:
    application = create_app(unconfigured_settings)
    stub = _UnavailableDbStub(unconfigured_settings)
    application.dependency_overrides[get_db_manager] = lambda: stub
    async with application.router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable"},
    }


async def test_readiness_returns_200_when_database_ready_stub(
    unconfigured_settings: Settings,
) -> None:
    application = create_app(unconfigured_settings)
    stub = _ReadyDbStub(unconfigured_settings)
    application.dependency_overrides[get_db_manager] = lambda: stub
    async with application.router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ready",
        "checks": {"database": "ok"},
    }
