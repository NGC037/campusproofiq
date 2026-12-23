"""Append-only cryptographic hash-chain audit logging service."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import redact_value, request_id_var
from app.db.models.audit import GENESIS_HASH, AuditChainHead, AuditEvent


def build_chain_key(tenant_id: UUID | None) -> str:
    """Return canonical audit chain key for platform or tenant scope."""
    if tenant_id is None:
        return "platform"
    return f"tenant:{tenant_id}"


def _normalize_timestamp(dt: datetime) -> str:
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return utc_dt.isoformat(timespec="microseconds")


def canonical_audit_payload(
    *,
    event_id: UUID,
    chain_key: str,
    chain_seq: int,
    actor_user_id: UUID | None,
    tenant_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    request_id: str | None,
    metadata_json: dict[str, Any],
    occurred_at: datetime,
    prev_hash: str,
) -> str:
    """Produce deterministic canonical JSON string prior to SHA-256 hashing."""
    payload = {
        "event_id": str(event_id),
        "chain_key": chain_key,
        "chain_seq": chain_seq,
        "actor_user_id": str(actor_user_id) if actor_user_id is not None else None,
        "tenant_id": str(tenant_id) if tenant_id is not None else None,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "request_id": request_id,
        "metadata_json": metadata_json,
        "occurred_at": _normalize_timestamp(occurred_at),
        "prev_hash": prev_hash,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_event_hash(canonical_payload: str) -> str:
    """Compute SHA-256 hex digest of a canonical audit event payload."""
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


async def append_audit_event(
    session: AsyncSession,
    *,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    actor_user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> AuditEvent:
    """Append an immutable, hash-chained audit event within the caller's transaction.

    Uses ``INSERT ... ON CONFLICT DO NOTHING`` followed by ``SELECT ... FOR UPDATE``
    on ``audit_chain_heads`` so concurrent writers serialize cleanly per chain.
    """
    # The caller's transaction-local RLS scope is the authority for choosing a
    # chain when tenant_id is omitted. In particular, tenant scope must never
    # fall through to the platform chain merely because the argument was left
    # at its default. University scope is retained for the explicitly approved
    # platform audit policy from migration 0011.
    scope, context_tenant = (
        await session.execute(
            text(
                "SELECT current_setting('app.scope', true), "
                "NULLIF(current_setting('app.tenant_id', true), '')"
            )
        )
    ).one()
    if tenant_id is None:
        if scope == "tenant" and context_tenant is not None:
            tenant_id = UUID(context_tenant)
        elif scope not in {"platform", "university"}:
            raise ValueError(
                "Platform audit appends require explicit platform or authorized university context."
            )
    elif scope == "tenant" and context_tenant != str(tenant_id):
        raise ValueError("Audit tenant_id must match the active tenant context.")

    chain_key = build_chain_key(tenant_id)
    now_utc = occurred_at.astimezone(UTC) if occurred_at is not None else datetime.now(UTC)
    resolved_request_id = request_id if request_id is not None else request_id_var.get()
    sanitized_metadata: dict[str, Any] = redact_value(dict(metadata or {}))

    # Ensure chain-head row exists safely under concurrency.
    init_stmt = (
        pg_insert(AuditChainHead)
        .values(
            chain_key=chain_key,
            tenant_id=tenant_id,
            last_seq=0,
            last_hash=GENESIS_HASH,
            updated_at=now_utc,
        )
        .on_conflict_do_nothing(index_elements=[AuditChainHead.chain_key])
    )
    await session.execute(init_stmt)

    # Lock chain-head row for the remainder of the transaction.
    head_result = await session.execute(
        select(AuditChainHead).where(AuditChainHead.chain_key == chain_key).with_for_update()
    )
    head = head_result.scalar_one()

    event_id = uuid4()
    next_seq = head.last_seq + 1
    prev_hash = head.last_hash
    canonical = canonical_audit_payload(
        event_id=event_id,
        chain_key=chain_key,
        chain_seq=next_seq,
        actor_user_id=actor_user_id,
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=resolved_request_id,
        metadata_json=sanitized_metadata,
        occurred_at=now_utc,
        prev_hash=prev_hash,
    )
    event_hash = compute_event_hash(canonical)

    event = AuditEvent(
        id=event_id,
        chain_key=chain_key,
        chain_seq=next_seq,
        actor_user_id=actor_user_id,
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=resolved_request_id,
        metadata_json=sanitized_metadata,
        occurred_at=now_utc,
        prev_hash=prev_hash,
        event_hash=event_hash,
    )
    session.add(event)

    head.last_seq = next_seq
    head.last_hash = event_hash
    head.updated_at = now_utc
    await session.flush()
    return event


@dataclass(frozen=True, slots=True)
class AuditChainVerificationResult:
    """Result of verifying a single audit hash chain."""

    chain_key: str
    valid: bool
    checked_count: int
    broken_at_seq: int | None = None
    reason: str | None = None


def verify_event_sequence(
    chain_key: str,
    events: list[AuditEvent],
    *,
    expected_head_seq: int | None = None,
    expected_head_hash: str | None = None,
) -> AuditChainVerificationResult:
    """Verify hash-chain linkage, contiguity, and digest integrity in memory."""
    prev_hash = GENESIS_HASH
    expected_seq = 1

    for event in events:
        if event.chain_seq != expected_seq:
            return AuditChainVerificationResult(
                chain_key=chain_key,
                valid=False,
                checked_count=expected_seq - 1,
                broken_at_seq=event.chain_seq,
                reason=f"Sequence gap or disorder: expected {expected_seq}, got {event.chain_seq}.",
            )
        if event.prev_hash != prev_hash:
            return AuditChainVerificationResult(
                chain_key=chain_key,
                valid=False,
                checked_count=expected_seq - 1,
                broken_at_seq=event.chain_seq,
                reason="Previous hash mismatch.",
            )
        canonical = canonical_audit_payload(
            event_id=event.id,
            chain_key=event.chain_key,
            chain_seq=event.chain_seq,
            actor_user_id=event.actor_user_id,
            tenant_id=event.tenant_id,
            action=event.action,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            request_id=event.request_id,
            metadata_json=event.metadata_json,
            occurred_at=event.occurred_at,
            prev_hash=event.prev_hash,
        )
        computed = compute_event_hash(canonical)
        if event.event_hash != computed:
            return AuditChainVerificationResult(
                chain_key=chain_key,
                valid=False,
                checked_count=expected_seq - 1,
                broken_at_seq=event.chain_seq,
                reason="Event hash digest mismatch (possible tampering).",
            )
        prev_hash = event.event_hash
        expected_seq += 1

    checked = len(events)
    if expected_head_seq is not None and checked != expected_head_seq:
        return AuditChainVerificationResult(
            chain_key=chain_key,
            valid=False,
            checked_count=checked,
            broken_at_seq=expected_head_seq,
            reason=(
                f"Head sequence mismatch: chain has {checked}, head records {expected_head_seq}."
            ),
        )
    if expected_head_hash is not None and prev_hash != expected_head_hash:
        return AuditChainVerificationResult(
            chain_key=chain_key,
            valid=False,
            checked_count=checked,
            broken_at_seq=checked or None,
            reason="Head hash mismatch.",
        )

    return AuditChainVerificationResult(
        chain_key=chain_key,
        valid=True,
        checked_count=checked,
    )


async def verify_audit_chain(
    session: AsyncSession,
    *,
    tenant_id: UUID | None = None,
) -> AuditChainVerificationResult:
    """Load and cryptographically verify the requested scope's audit hash chain."""
    chain_key = build_chain_key(tenant_id)
    head = (
        await session.execute(select(AuditChainHead).where(AuditChainHead.chain_key == chain_key))
    ).scalar_one_or_none()
    events = list(
        (
            await session.execute(
                select(AuditEvent)
                .where(AuditEvent.chain_key == chain_key)
                .order_by(AuditEvent.chain_seq.asc())
            )
        ).scalars()
    )
    if head is None and not events:
        return AuditChainVerificationResult(chain_key=chain_key, valid=True, checked_count=0)
    return verify_event_sequence(
        chain_key,
        events,
        expected_head_seq=head.last_seq if head is not None else None,
        expected_head_hash=head.last_hash if head is not None else None,
    )
