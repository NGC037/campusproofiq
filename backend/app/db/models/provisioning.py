"""Institutional bulk import batches, rows, and encrypted delivery secret models."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class InstitutionalImportBatch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable batch record for previewed and confirmed CSV/XLSX user imports."""

    __tablename__ = "institutional_import_batches"
    __table_args__ = (
        CheckConstraint("file_format IN ('csv', 'xlsx')", name="file_format_valid"),
        CheckConstraint(
            "import_mode IN ('all_or_nothing', 'partial_success')",
            name="import_mode_valid",
        ),
        CheckConstraint(
            "status IN ('previewed', 'processing', 'completed', "
            "'completed_with_errors', 'failed', 'expired')",
            name="status_valid",
        ),
        CheckConstraint("char_length(file_checksum_sha256) = 64", name="checksum_sha256_len"),
        CheckConstraint("total_rows >= 0", name="total_rows_non_negative"),
        Index("ix_import_batches_tenant_created", "tenant_id", "created_at"),
        Index("ix_import_batches_tenant_status", "tenant_id", "status"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False)
    file_checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    import_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="partial_success", server_default="partial_success"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="previewed", server_default="previewed"
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    invalid_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rows: Mapped[list[InstitutionalImportRow]] = relationship(
        back_populates="batch",
        cascade="all, delete-orphan",
    )


class InstitutionalImportRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-row validation and execution outcome for an institutional import batch."""

    __tablename__ = "institutional_import_rows"
    __table_args__ = (
        UniqueConstraint("batch_id", "row_number", name="uq_import_rows_batch_row_num"),
        CheckConstraint("row_number >= 2", name="row_number_min"),
        CheckConstraint(
            "status IN ('valid', 'invalid', 'created', 'skipped', 'failed')",
            name="status_valid",
        ),
        Index("ix_import_rows_batch_status", "batch_id", "status"),
        Index("ix_import_rows_tenant_batch", "tenant_id", "batch_id"),
    )

    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey("institutional_import_batches.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    email_normalized: Mapped[str | None] = mapped_column(String(320), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    institutional_identifier: Mapped[str | None] = mapped_column(String(100), nullable=True)
    department_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    account_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    role_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validation_errors_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    execution_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    batch: Mapped[InstitutionalImportBatch] = relationship(back_populates="rows")


class DeliverySecret(UUIDPrimaryKeyMixin, Base):
    """Short-lived AES-256-GCM encrypted token material for async email delivery.

    Plaintext activation tokens are NEVER persisted in PostgreSQL, outbox
    payloads, audit events, or application logs.
    """

    __tablename__ = "delivery_secrets"
    __table_args__ = (
        CheckConstraint("purpose IN ('account_activation')", name="purpose_valid"),
        Index("ix_delivery_secrets_expires_at", "expires_at"),
        Index("ix_delivery_secrets_outbox_event_id", "outbox_event_id"),
        Index("ix_delivery_secrets_activation_token_id", "activation_token_id"),
    )

    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    outbox_event_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("outbox_events.id", ondelete="CASCADE"), nullable=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    activation_token_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("activation_tokens.id", ondelete="CASCADE"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    nonce_b64: Mapped[str] = mapped_column(String(32), nullable=False)
    ciphertext_b64: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def to_metadata(self) -> dict[str, Any]:
        """Safe non-secret summary for logging/audit."""
        return {
            "id": str(self.id),
            "purpose": self.purpose,
            "key_version": self.key_version,
            "consumed": self.consumed_at is not None,
        }
