"""Unit tests for structured JSON logging, request IDs, and secret redaction."""

from __future__ import annotations

import json
import logging

from app.core.logging import (
    REDACTED,
    RedactingJsonFormatter,
    RequestContextFilter,
    request_id_var,
)


def _format_json_record(
    message: str,
    *,
    extra: dict[str, object] | None = None,
    req_id: str | None = None,
) -> dict[str, object]:
    formatter = RedactingJsonFormatter()
    ctx_filter = RequestContextFilter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    if extra:
        for key, value in extra.items():
            setattr(record, key, value)
    token = request_id_var.set(req_id)
    try:
        ctx_filter.filter(record)
    finally:
        request_id_var.reset(token)
    parsed: dict[str, object] = json.loads(formatter.format(record))
    return parsed


def test_json_log_includes_request_id_and_standard_fields() -> None:
    data = _format_json_record("hello world", extra={"status_code": 200}, req_id="req-abc-123")
    assert data["message"] == "hello world"
    assert data["level"] == "INFO"
    assert data["request_id"] == "req-abc-123"
    assert data["status_code"] == 200
    assert "timestamp" in data


def test_sensitive_extra_keys_are_redacted() -> None:
    data = _format_json_record(
        "auth check",
        extra={
            "password": "my-secret-password",
            "access_token": "eyJhbGciOi...",
            "authorization": "Bearer secret-jwt",
            "database_url": "postgresql+psycopg://admin:hunter2@localhost/db",
            "nested": {"api_key": "raw-key-value", "safe": "visible"},
            "student_email": "rahul@example.edu",
        },
    )
    assert data["password"] == REDACTED
    assert data["access_token"] == REDACTED
    assert data["authorization"] == REDACTED
    assert data["database_url"] == REDACTED
    assert data["student_email"] == REDACTED
    assert data["nested"] == {"api_key": REDACTED, "safe": "visible"}


def test_inline_secrets_in_message_are_redacted() -> None:
    raw = (
        "Failed connecting postgresql+psycopg://svc:TopSecret123@db.local:5432/app "
        "with Bearer jwt_abc_xyz and password=plainpw"
    )
    data = _format_json_record(raw)
    msg = str(data["message"])
    assert "TopSecret123" not in msg
    assert "jwt_abc_xyz" not in msg
    assert "plainpw" not in msg
    assert REDACTED in msg
