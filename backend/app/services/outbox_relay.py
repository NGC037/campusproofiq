"""PostgreSQL transactional outbox relay, handler registry, and DLQ operations.

Reuses Phase 1.2 outbox primitives (``claim_outbox_events``,
``mark_outbox_processed``, ``mark_outbox_failed``, ``recover_stale_claims``)
and decrypts short-lived AES-256-GCM activation delivery secrets only at
dispatch time — never persisting plaintext tokens in outbox payloads or logs.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError
from app.db.models.auth import ActivationToken
from app.db.models.enums import OutboxStatus
from app.db.models.identity import User
from app.db.models.outbox import OutboxEvent
from app.db.models.provisioning import DeliverySecret
from app.db.tenant_context import set_platform_context
from app.services.audit_service import append_audit_event
from app.services.delivery_crypto import decrypt_delivery_secret
from app.services.email_delivery import DeliveryMessage, EmailDeliveryProvider
from app.services.outbox_service import (
    claim_outbox_events,
    mark_outbox_failed,
    mark_outbox_processed,
    recover_stale_claims,
)

logger = logging.getLogger(__name__)

OutboxHandler = Callable[[AsyncSession, OutboxEvent], Awaitable[None]]


class OutboxHandlerRegistry:
    """Maps ``event_type`` strings to idempotent async handlers."""

    def __init__(self) -> None:
        self._handlers: dict[str, OutboxHandler] = {}

    def register(self, event_type: str, handler: OutboxHandler) -> None:
        self._handlers[event_type] = handler

    def get(self, event_type: str) -> OutboxHandler | None:
        return self._handlers.get(event_type)

    @property
    def registered_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers.keys()))


@dataclass(frozen=True, slots=True)
class RelayBatchSummary:
    claimed: int
    processed: int
    failed: int
    recovered_stale: int


def build_default_registry(
    settings: Settings,
    email_provider: EmailDeliveryProvider,
) -> OutboxHandlerRegistry:
    """Create handler registry for Phase 1.4 provisioning and delivery events."""
    registry = OutboxHandlerRegistry()

    async def handle_activation_email(session: AsyncSession, event: OutboxEvent) -> None:
        payload = event.payload_json
        secret_id_raw = payload.get("delivery_envelope_id")
        if not secret_id_raw:
            raise ValueError("Missing delivery_envelope_id in outbox payload.")
        secret_id = UUID(str(secret_id_raw))
        now = datetime.now(UTC)

        secret = (
            await session.execute(
                select(DeliverySecret).where(DeliverySecret.id == secret_id).with_for_update()
            )
        ).scalar_one_or_none()
        if secret is None:
            raise ValueError("Referenced delivery_secret record not found.")
        if secret.consumed_at is not None:
            # Already delivered — idempotent no-op.
            return
        if secret.expires_at <= now:
            raise ValueError("Delivery secret has expired.")

        # Never invalidate a still-valid activation token during retries.
        if secret.activation_token_id is not None:
            tok = (
                await session.execute(
                    select(ActivationToken).where(
                        ActivationToken.id == secret.activation_token_id
                    )
                )
            ).scalar_one_or_none()
            if tok is None or tok.used_at is not None or tok.invalidated_at is not None:
                secret.consumed_at = now
                await session.flush()
                return

        user = (
            await session.execute(select(User).where(User.id == secret.user_id))
        ).scalar_one_or_none()
        if user is None:
            secret.consumed_at = now
            await session.flush()
            return

        raw_token = decrypt_delivery_secret(
            settings,
            nonce_b64=secret.nonce_b64,
            ciphertext_b64=secret.ciphertext_b64,
            purpose=secret.purpose,
            user_id=secret.user_id,
            key_version=secret.key_version,
        )
        remaining_sec = max(1, int((secret.expires_at - now).total_seconds()))
        await email_provider.send_auth_token(
            DeliveryMessage(
                recipient_email=user.email,
                purpose=secret.purpose,
                raw_token=raw_token,
                expires_in_seconds=remaining_sec,
            )
        )
        secret.consumed_at = now
        await session.flush()

    async def handle_informational_event(_session: AsyncSession, event: OutboxEvent) -> None:
        logger.info(
            "outbox_domain_event_dispatched",
            extra={
                "event_id": str(event.id),
                "event_type": event.event_type,
                "aggregate_type": event.aggregate_type,
                "tenant_id": str(event.tenant_id) if event.tenant_id else None,
            },
        )

    registry.register("auth.activation_email.requested", handle_activation_email)
    registry.register("institution.user.provisioned", handle_informational_event)
    registry.register("institution.department.changed", handle_informational_event)
    registry.register("institution.user.suspended", handle_informational_event)
    registry.register("institution.user.active", handle_informational_event)
    registry.register("institution.user.deactivated", handle_informational_event)
    return registry


class OutboxRelay:
    """Bounded and polling PostgreSQL outbox relay (standalone worker)."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        registry: OutboxHandlerRegistry,
        *,
        worker_id: str = "outbox-relay-1",
        batch_size: int = 25,
        stale_after_seconds: int = 300,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._worker_id = worker_id
        self._batch_size = batch_size
        self._stale_after_seconds = stale_after_seconds

    async def run_once(self) -> RelayBatchSummary:
        """Recover stale claims and process one bounded batch of outbox events."""
        async with self._session_factory() as session:
            await set_platform_context(session)
            recovered = await recover_stale_claims(
                session, stale_after_seconds=self._stale_after_seconds
            )
            claimed_events = await claim_outbox_events(
                session, worker_id=self._worker_id, batch_size=self._batch_size
            )
            await session.commit()

        processed = 0
        failed = 0
        for event in claimed_events:
            async with self._session_factory() as ev_session:
                await set_platform_context(ev_session)
                handler = self._registry.get(event.event_type)
                try:
                    if handler is None:
                        raise LookupError(f"No handler registered for '{event.event_type}'.")
                    await handler(ev_session, event)
                    await mark_outbox_processed(ev_session, event.id)
                    await ev_session.commit()
                    processed += 1
                    logger.info(
                        "outbox_event_processed",
                        extra={"event_id": str(event.id), "event_type": event.event_type},
                    )
                except Exception as exc:
                    await ev_session.rollback()
                    async with self._session_factory() as fail_session:
                        await set_platform_context(fail_session)
                        await mark_outbox_failed(
                            fail_session, event.id, error_message=str(exc)
                        )
                        await fail_session.commit()
                    failed += 1
                    logger.warning(
                        "outbox_event_failed",
                        extra={
                            "event_id": str(event.id),
                            "event_type": event.event_type,
                            "error_type": type(exc).__name__,
                        },
                    )

        return RelayBatchSummary(
            claimed=len(claimed_events),
            processed=processed,
            failed=failed,
            recovered_stale=recovered,
        )

    async def run_forever(
        self,
        *,
        poll_interval_seconds: float = 2.0,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        """Continuously poll until ``stop_event`` is set (graceful shutdown)."""
        halt = stop_event or asyncio.Event()
        logger.info("outbox_relay_started", extra={"worker_id": self._worker_id})
        while not halt.is_set():
            summary = await self.run_once()
            if summary.claimed == 0:
                try:
                    await asyncio.wait_for(halt.wait(), timeout=poll_interval_seconds)
                except TimeoutError:
                    continue
        logger.info("outbox_relay_stopped", extra={"worker_id": self._worker_id})


async def get_outbox_status_counts(session: AsyncSession) -> dict[str, int]:
    """Return outbox event counts grouped by status (platform operators only)."""
    rows = (
        await session.execute(
            select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)
        )
    ).all()
    counts = {s.value: 0 for s in OutboxStatus}
    for status_name, cnt in rows:
        counts[str(status_name)] = int(cnt)
    return counts


async def list_dead_letter_events(
    session: AsyncSession,
    *,
    limit: int = 50,
) -> list[OutboxEvent]:
    return list(
        (
            await session.execute(
                select(OutboxEvent)
                .where(OutboxEvent.status == OutboxStatus.DEAD_LETTER.value)
                .order_by(OutboxEvent.updated_at.desc())
                .limit(limit)
            )
        ).scalars()
    )


async def replay_dead_letter_event(
    session: AsyncSession,
    *,
    event_id: UUID,
    actor_user_id: UUID,
) -> OutboxEvent:
    """Reset a dead-lettered event safely back to ``pending`` for retry."""
    event = (
        await session.execute(
            select(OutboxEvent).where(OutboxEvent.id == event_id).with_for_update()
        )
    ).scalar_one_or_none()
    if event is None:
        raise NotFoundError("Outbox event not found.")
    if event.status != OutboxStatus.DEAD_LETTER.value:
        raise BadRequestError("Only dead_letter events can be replayed.")

    now = datetime.now(UTC)
    event.status = OutboxStatus.PENDING.value
    event.attempt_count = 0
    event.locked_at = None
    event.locked_by = None
    event.next_retry_at = now
    event.updated_at = now
    await session.flush()

    await append_audit_event(
        session,
        action="ops.outbox_dead_letter_replayed",
        resource_type="outbox_event",
        resource_id=str(event.id),
        actor_user_id=actor_user_id,
        tenant_id=event.tenant_id,
        metadata={"event_type": event.event_type},
    )
    return event
