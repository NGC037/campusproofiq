"""PostgreSQL transactional outbox service (DEC-017, DEC-025).

Provides atomic enqueueing, concurrent ``FOR UPDATE SKIP LOCKED`` claiming,
bounded exponential backoff retries, dead-letter transitions, and stale
processing-claim recovery. Does NOT run a background worker daemon.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import redact_text, redact_value
from app.db.models.enums import OutboxStatus
from app.db.models.outbox import OutboxEvent

_MAX_ERROR_LENGTH = 500


def compute_backoff_delay(
    attempt_count: int,
    *,
    base_seconds: int = 10,
    max_seconds: int = 3600,
) -> timedelta:
    """Compute bounded exponential retry delay in seconds."""
    exponent = max(attempt_count - 1, 0)
    seconds = min(base_seconds * (2**exponent), max_seconds)
    return timedelta(seconds=seconds)


def sanitize_error_summary(error: str) -> str:
    """Redact credential patterns and truncate stored failure summaries."""
    cleaned = redact_text(error).strip()
    if len(cleaned) > _MAX_ERROR_LENGTH:
        return cleaned[: _MAX_ERROR_LENGTH - 3] + "..."
    return cleaned


async def enqueue_outbox_event(
    session: AsyncSession,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    idempotency_key: str,
    payload: dict[str, Any] | None = None,
    tenant_id: UUID | None = None,
    event_version: int = 1,
    max_attempts: int = 5,
    next_retry_at: datetime | None = None,
) -> tuple[OutboxEvent, bool]:
    """Persist an outbox event atomically inside the caller's DB transaction.

    Returns ``(event, created)``. When ``idempotency_key`` already exists, no
    duplicate row is inserted and ``(existing_event, False)`` is returned.
    """
    now_utc = datetime.now(UTC)
    sanitized_payload: dict[str, Any] = redact_value(dict(payload or {}))
    event_id = uuid4()

    stmt = (
        pg_insert(OutboxEvent)
        .values(
            id=event_id,
            event_type=event_type,
            event_version=event_version,
            tenant_id=tenant_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload_json=sanitized_payload,
            idempotency_key=idempotency_key,
            status=OutboxStatus.PENDING.value,
            attempt_count=0,
            max_attempts=max_attempts,
            next_retry_at=next_retry_at or now_utc,
            created_at=now_utc,
            updated_at=now_utc,
        )
        .on_conflict_do_nothing(index_elements=[OutboxEvent.idempotency_key])
        .returning(OutboxEvent)
    )
    inserted = (await session.execute(stmt)).scalar_one_or_none()
    if inserted is not None:
        return inserted, True

    existing = (
        await session.execute(
            select(OutboxEvent).where(OutboxEvent.idempotency_key == idempotency_key)
        )
    ).scalar_one()
    return existing, False


async def claim_outbox_events(
    session: AsyncSession,
    *,
    worker_id: str,
    batch_size: int = 10,
    now: datetime | None = None,
) -> list[OutboxEvent]:
    """Atomically claim due events using PostgreSQL ``FOR UPDATE SKIP LOCKED``."""
    current_time = now or datetime.now(UTC)
    claim_sql = text(
        """
        WITH claimable AS (
            SELECT id
            FROM outbox_events
            WHERE status IN ('pending', 'failed')
              AND next_retry_at <= :now
            ORDER BY next_retry_at ASC, created_at ASC
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
        )
        UPDATE outbox_events AS o
        SET status = 'processing',
            attempt_count = o.attempt_count + 1,
            locked_at = :now,
            locked_by = :worker_id,
            updated_at = :now
        FROM claimable
        WHERE o.id = claimable.id
        RETURNING o.id
        """
    )
    claimed_ids = list(
        (
            await session.execute(
                claim_sql,
                {"now": current_time, "batch_size": batch_size, "worker_id": worker_id},
            )
        ).scalars()
    )
    if not claimed_ids:
        return []

    rows = (
        await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id.in_(claimed_ids))
            .order_by(OutboxEvent.next_retry_at.asc(), OutboxEvent.created_at.asc())
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return list(rows)


async def mark_outbox_processed(
    session: AsyncSession,
    event_id: UUID,
    *,
    now: datetime | None = None,
) -> OutboxEvent | None:
    """Mark a claimed event as successfully processed."""
    current_time = now or datetime.now(UTC)
    stmt = (
        update(OutboxEvent)
        .where(OutboxEvent.id == event_id)
        .values(
            status=OutboxStatus.PROCESSED.value,
            processed_at=current_time,
            locked_at=None,
            locked_by=None,
            last_error=None,
            updated_at=current_time,
        )
        .returning(OutboxEvent)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def mark_outbox_failed(
    session: AsyncSession,
    event_id: UUID,
    *,
    error_message: str,
    base_backoff_seconds: int = 10,
    max_backoff_seconds: int = 3600,
    now: datetime | None = None,
) -> OutboxEvent | None:
    """Record delivery failure, scheduling retry backoff or dead-letter transition."""
    current_time = now or datetime.now(UTC)
    event = (
        await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if event is None:
        return None

    sanitized_error = sanitize_error_summary(error_message)
    event.locked_at = None
    event.locked_by = None
    event.last_error = sanitized_error
    event.updated_at = current_time

    if event.attempt_count >= event.max_attempts:
        event.status = OutboxStatus.DEAD_LETTER.value
    else:
        delay = compute_backoff_delay(
            event.attempt_count,
            base_seconds=base_backoff_seconds,
            max_seconds=max_backoff_seconds,
        )
        event.status = OutboxStatus.FAILED.value
        event.next_retry_at = current_time + delay

    await session.flush()
    return event


async def recover_stale_claims(
    session: AsyncSession,
    *,
    stale_after_seconds: int = 300,
    now: datetime | None = None,
) -> int:
    """Reclaim stuck ``processing`` events past the lock timeout."""
    current_time = now or datetime.now(UTC)
    cutoff = current_time - timedelta(seconds=stale_after_seconds)
    sql = text(
        """
        UPDATE outbox_events
        SET status = CASE
                WHEN attempt_count >= max_attempts THEN 'dead_letter'
                ELSE 'failed'
            END,
            locked_at = NULL,
            locked_by = NULL,
            next_retry_at = :now,
            last_error = COALESCE(last_error, 'Recovered from stale processing claim.'),
            updated_at = :now
        WHERE status = 'processing'
          AND locked_at IS NOT NULL
          AND locked_at <= :cutoff
        """
    )
    result = await session.execute(sql, {"now": current_time, "cutoff": cutoff})
    rowcount = getattr(result, "rowcount", 0)
    return int(rowcount or 0)
