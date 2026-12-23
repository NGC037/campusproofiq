"""PostgreSQL-backed atomic fixed-window rate limiting service (DEC-026)."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimitedError


def build_rate_limit_key(namespace: str, identifier: str) -> str:
    """Build a fixed-length hashed bucket key (never stores raw emails/tokens)."""
    digest = hashlib.sha256(identifier.strip().lower().encode("utf-8")).hexdigest()[:32]
    return f"{namespace}:{digest}"


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    attempt_count: int
    retry_after_seconds: int


_UPSERT_SQL = text(
    """
    INSERT INTO rate_limit_buckets (
        bucket_key, window_start, window_seconds, attempt_count, expires_at, updated_at
    )
    VALUES (:bucket_key, :now, :window_seconds, 1, :expires_at, :now)
    ON CONFLICT (bucket_key) DO UPDATE SET
        attempt_count = CASE
            WHEN rate_limit_buckets.expires_at <= :now THEN 1
            ELSE rate_limit_buckets.attempt_count + 1
        END,
        window_start = CASE
            WHEN rate_limit_buckets.expires_at <= :now THEN :now
            ELSE rate_limit_buckets.window_start
        END,
        window_seconds = CASE
            WHEN rate_limit_buckets.expires_at <= :now THEN :window_seconds
            ELSE rate_limit_buckets.window_seconds
        END,
        expires_at = CASE
            WHEN rate_limit_buckets.expires_at <= :now THEN :expires_at
            ELSE rate_limit_buckets.expires_at
        END,
        updated_at = :now
    RETURNING attempt_count, expires_at;
    """
)


async def consume_rate_limit(
    session: AsyncSession,
    *,
    bucket_key: str,
    max_attempts: int,
    window_seconds: int,
    now: datetime | None = None,
) -> RateLimitResult:
    """Atomically increment a PostgreSQL rate-limit bucket and evaluate limit."""
    current = now or datetime.now(UTC)
    window_end = current + timedelta(seconds=window_seconds)
    row = (
        await session.execute(
            _UPSERT_SQL,
            {
                "bucket_key": bucket_key,
                "now": current,
                "window_seconds": window_seconds,
                "expires_at": window_end,
            },
        )
    ).one()
    attempt_count: int = int(row[0])
    expires_at: datetime = row[1]
    remaining = max(0.0, (expires_at - current).total_seconds())
    retry_after = max(1, math.ceil(remaining))
    return RateLimitResult(
        allowed=attempt_count <= max_attempts,
        attempt_count=attempt_count,
        retry_after_seconds=retry_after,
    )


async def enforce_rate_limit(
    session: AsyncSession,
    *,
    namespace: str,
    identifier: str,
    max_attempts: int,
    window_seconds: int,
    enabled: bool = True,
    now: datetime | None = None,
) -> None:
    """Enforce rate limit, raising HTTP 429 with Retry-After when exceeded."""
    if not enabled:
        return
    key = build_rate_limit_key(namespace, identifier)
    result = await consume_rate_limit(
        session,
        bucket_key=key,
        max_attempts=max_attempts,
        window_seconds=window_seconds,
        now=now,
    )
    if not result.allowed:
        raise RateLimitedError(retry_after_seconds=result.retry_after_seconds)


async def cleanup_expired_rate_limits(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Delete expired rate-limit buckets to keep table compact."""
    current = now or datetime.now(UTC)
    result = await session.execute(
        text("DELETE FROM rate_limit_buckets WHERE expires_at <= :now"),
        {"now": current},
    )
    rowcount = getattr(result, "rowcount", 0)
    return int(rowcount or 0)
