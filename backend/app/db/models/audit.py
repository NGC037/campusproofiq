"""Append-only audit event models with per-scope cryptographic hash chain."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin

GENESIS_HASH = "0" * 64


class AuditChainHead(Base):
    """Per-scope chain-head lock row preventing concurrent hash-chain forks.

    ``chain_key`` is ``'platform'`` for platform events or ``'tenant:<uuid>'``
    for college-tenant events so tenants can verify independently without
    cross-tenant lock contention or visibility leaks.
    """

    __tablename__ = "audit_chain_heads"
    __table_args__ = (
        CheckConstraint(
            "(chain_key = 'platform' AND tenant_id IS NULL) OR "
            "(tenant_id IS NOT NULL AND chain_key = 'tenant:' || tenant_id::text)",
            name="chain_key_matches_tenant",
        ),
        CheckConstraint("last_seq >= 0", name="last_seq_non_negative"),
        CheckConstraint("char_length(last_hash) = 64", name="last_hash_sha256_len"),
    )

    chain_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"),
        nullable=True,
    )
    last_seq: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    last_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, default=GENESIS_HASH, server_default=GENESIS_HASH
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuditEvent(UUIDPrimaryKeyMixin, Base):
    """Immutable, append-only audit log record (Placement Flight Recorder foundation)."""

    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("chain_key", "chain_seq", name="uq_audit_events_chain_seq"),
        CheckConstraint(
            "(chain_key = 'platform' AND tenant_id IS NULL) OR "
            "(tenant_id IS NOT NULL AND chain_key = 'tenant:' || tenant_id::text)",
            name="chain_key_matches_tenant",
        ),
        CheckConstraint("chain_seq >= 1", name="chain_seq_positive"),
        CheckConstraint("char_length(prev_hash) = 64", name="prev_hash_sha256_len"),
        CheckConstraint("char_length(event_hash) = 64", name="event_hash_sha256_len"),
        Index("ix_audit_events_tenant_occurred", "tenant_id", "occurred_at"),
        Index("ix_audit_events_resource", "resource_type", "resource_id"),
        Index("ix_audit_events_request_id", "request_id"),
    )

    chain_key: Mapped[str] = mapped_column(
        ForeignKey("audit_chain_heads.chain_key", ondelete="RESTRICT"),
        nullable=False,
    )
    chain_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
