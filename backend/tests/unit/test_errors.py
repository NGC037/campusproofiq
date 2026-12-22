"""Unit tests for centralized exception handling and safe error envelopes."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.main import create_app


class _SamplePayload(BaseModel):
    password: str
    age: int


@pytest.fixture
def error_test_app() -> object:
    settings = Settings(_env_file=None, app_env="test", database_url=None)  # type: ignore[call-arg]
    application = create_app(settings)

    @application.get("/_test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError("Item not found.")

    @application.post("/_test/validate")
    async def validate_payload(payload: _SamplePayload) -> dict[str, int]:
        return {"age": payload.age}

    @application.get("/_test/db-error")
    async def raise_db_error() -> None:
        raise OperationalError(
            "SELECT * FROM users WHERE password='secret'",
            {},
            Exception("connection refused"),
        )

    @application.get("/_test/crash")
    async def raise_crash() -> None:
        raise RuntimeError("internal secret traceback detail")

    return application


async def test_domain_error_envelope(error_test_app: object) -> None:
    transport = ASGITransport(app=error_test_app, raise_app_exceptions=False)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/_test/not-found", headers={"X-Request-ID": "req-err-1"})
    assert resp.status_code == 404
    body = resp.json()["error"]
    assert body["code"] == "NOT_FOUND"
    assert body["message"] == "Item not found."
    assert body["request_id"] == "req-err-1"


async def test_validation_error_does_not_echo_sensitive_input(error_test_app: object) -> None:
    transport = ASGITransport(app=error_test_app, raise_app_exceptions=False)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/_test/validate",
            json={"password": "do-not-leak-password", "age": "not-a-number"},
        )
    assert resp.status_code == 422
    assert "do-not-leak-password" not in resp.text
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_database_error_does_not_leak_sql_or_credentials(error_test_app: object) -> None:
    transport = ASGITransport(app=error_test_app, raise_app_exceptions=False)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/_test/db-error")
    assert resp.status_code == 503
    assert "SELECT" not in resp.text
    assert "secret" not in resp.text
    assert resp.json()["error"]["code"] == "DATABASE_ERROR"


async def test_unhandled_exception_hides_stack_trace(error_test_app: object) -> None:
    transport = ASGITransport(app=error_test_app, raise_app_exceptions=False)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/_test/crash")
    assert resp.status_code == 500
    assert "internal secret traceback detail" not in resp.text
    assert resp.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
