"""Structured logging with request correlation IDs and secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

REDACTED = "[REDACTED]"

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "dsn",
    "database_url",
    "private_key",
    "client_secret",
    "credential",
    "email",
    "phone",
    "aadhaar",
    "pan_number",
    "ssn",
)

_SECRET_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Database / service DSNs containing embedded credentials
    re.compile(
        r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^:/\s]+):([^@/\s]+)@",
        re.IGNORECASE,
    ),
    # Authorization Bearer / Basic schemes
    re.compile(r"(Bearer\s+)[^\s,;\"']+", re.IGNORECASE),
    re.compile(r"(Basic\s+)[A-Za-z0-9+/=]+", re.IGNORECASE),
    # Common key=value or JSON "key":"value" secret fragments
    re.compile(
        r"((?:password|passwd|pwd|secret|token|access_token|refresh_token|"
        r"api_key|apikey|client_secret|authorization|cookie)\s*[:=]\s*['\"]?)"
        r"([^\s,'\"&;}\]]+)",
        re.IGNORECASE,
    ),
)


def is_sensitive_key(key: str) -> bool:
    """Return True if a structured log key may carry secrets or PII."""
    normalized = key.lower().replace("-", "_")
    return any(marker in normalized for marker in _SENSITIVE_KEY_SUBSTRINGS)


def redact_text(value: str) -> str:
    """Mask credential patterns inside free-form log strings."""
    result = _SECRET_TEXT_PATTERNS[0].sub(rf"\1{REDACTED}:{REDACTED}@", value)
    result = _SECRET_TEXT_PATTERNS[1].sub(rf"\1{REDACTED}", result)
    result = _SECRET_TEXT_PATTERNS[2].sub(rf"\1{REDACTED}", result)
    result = _SECRET_TEXT_PATTERNS[3].sub(rf"\1{REDACTED}", result)
    return result


def redact_value(value: Any, key: str | None = None) -> Any:
    """Recursively redact sensitive fields and credential substrings."""
    if key is not None and is_sensitive_key(key):
        return REDACTED
    if isinstance(value, dict):
        return {str(k): redact_value(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


_STANDARD_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


class RequestContextFilter(logging.Filter):
    """Attach the active correlation ``request_id`` to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class RedactingJsonFormatter(logging.Formatter):
    """Render structured JSON logs with automatic secret/PII redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "request_id": getattr(record, "request_id", None),
        }

        for key, val in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key == "request_id" or key.startswith("_"):
                continue
            payload[key] = redact_value(val, key=key)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str, ensure_ascii=False)


class RedactingTextFormatter(logging.Formatter):
    """Render human-readable single-line dev logs with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).isoformat()
        req_id = getattr(record, "request_id", None) or "-"
        msg = redact_text(record.getMessage())
        line = f"{ts} | {record.levelname:<8} | {record.name} | req={req_id} | {msg}"
        if record.exc_info:
            line = f"{line}\n{redact_text(self.formatException(record.exc_info))}"
        return line


def configure_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    """Configure root logger deterministically with redaction and request IDs."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestContextFilter())
    if log_format.lower() == "text":
        handler.setFormatter(RedactingTextFormatter())
    else:
        handler.setFormatter(RedactingJsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level.upper())

    # Align uvicorn loggers with our structured formatter/redaction filter
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
