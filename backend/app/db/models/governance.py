"""Persistent, versioned platform configuration and governance records."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ConfigurationDefinition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Allow-listed typed configuration contract; definitions are platform owned."""

    __tablename__ = "configuration_definitions"
    __table_args__ = (
        CheckConstraint(
            "data_type IN ('string','integer','number','boolean','object','array')",
            name="data_type_valid",
        ),
    )

    key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_scopes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    default_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    validation_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    tenant_overrides_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    restart_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deprecated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ConfigurationValue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Current value pointer; history is append-only in configuration_versions."""

    __tablename__ = "configuration_values"
    __table_args__ = (
        UniqueConstraint(
            "definition_id",
            "scope_type",
            "scope_id",
            name="uq_config_scope",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
        Index("ix_config_scope_lookup", "scope_type", "scope_id", "definition_id"),
    )
    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey("configuration_definitions.id", ondelete="RESTRICT"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ConfigurationVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "configuration_versions"
    __table_args__ = (
        UniqueConstraint("configuration_value_id", "version", name="uq_config_version"),
    )
    configuration_value_id: Mapped[UUID] = mapped_column(
        ForeignKey("configuration_values.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    value_json: Mapped[Any] = mapped_column(JSONB, nullable=True)
    changed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ConfigurationChangeRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Reviewable proposal for registry entries requiring explicit approval."""

    __tablename__ = "configuration_change_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','approved','rejected','applied')", name="status_valid"
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
    )
    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey("configuration_definitions.id", ondelete="RESTRICT"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    proposed_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    expected_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(Text)


class FeatureFlag(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "feature_flags"
    __table_args__ = (
        UniqueConstraint(
            "key",
            "scope_type",
            "scope_id",
            name="uq_feature_flag_scope",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
        CheckConstraint(
            "ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at", name="window_valid"
        ),
    )
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    kill_switch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    environments: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    dependencies: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class MasterDataCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "master_data_categories"
    code: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class MasterDataEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "master_data_entries"
    __table_args__ = (
        UniqueConstraint(
            "category_id",
            "scope_type",
            "scope_id",
            "code",
            name="uq_master_entry_code_scope",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
    )
    category_id: Mapped[UUID] = mapped_column(
        ForeignKey("master_data_categories.id", ondelete="RESTRICT"), nullable=False
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("master_data_entries.id", ondelete="RESTRICT")
    )
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyDefinition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "policy_definitions"
    key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class PolicyVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint(
            "definition_id",
            "scope_type",
            "scope_id",
            "version",
            name="uq_policy_version_scope",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "status IN ('draft','pending_approval','approved','rejected','active','retired')",
            name="status_valid",
        ),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
        Index(
            "uq_policy_active_scope",
            "definition_id",
            "scope_type",
            "scope_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey("policy_definitions.id", ondelete="RESTRICT"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(Text)


class NotificationTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint(
            "key",
            "channel",
            "locale",
            "scope_type",
            "scope_id",
            "version",
            name="uq_notification_template_version",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("channel IN ('email','in_app','push')", name="channel_valid"),
        CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR "
            "(scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="scope_id_matches_type",
        ),
        CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')", name="scope_valid"
        ),
    )
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    locale: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True)
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    variables_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class IntegrationRegistry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integration_registry"
    __table_args__ = (
        UniqueConstraint(
            "key",
            "tenant_id",
            name="uq_integration_key_tenant",
            postgresql_nulls_not_distinct=True,
        ),
    )
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="unconfigured"
    )
    health_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown")
    environment: Mapped[str] = mapped_column(String(24), nullable=False)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("colleges.id", ondelete="RESTRICT"))
    required_fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_error_summary: Mapped[str | None] = mapped_column(String(500))


class MaintenanceJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "maintenance_jobs"
    key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)


class MaintenanceJobRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "maintenance_job_runs"
    __table_args__ = (Index("ix_maintenance_runs_job_created", "job_id", "created_at"),)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("maintenance_jobs.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    records_affected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    safe_error_summary: Mapped[str | None] = mapped_column(String(500))
