"""Create institutional import batches, rows, and encrypted delivery_secrets.

Revision ID: 0007_provisioning_and_delivery
Revises: 0006_auth_sessions_rate_limits
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_provisioning_and_delivery"
down_revision: str | Sequence[str] | None = "0006_auth_sessions_rate_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RLS_TABLES = (
    "institutional_import_batches",
    "institutional_import_rows",
    "delivery_secrets",
)


def upgrade() -> None:
    op.create_table(
        "institutional_import_batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("confirmed_by_user_id", sa.UUID(), nullable=True),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column("file_format", sa.String(length=16), nullable=False),
        sa.Column("file_checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column(
            "import_mode",
            sa.String(length=32),
            server_default="partial_success",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), server_default="previewed", nullable=False),
        sa.Column("total_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("valid_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_rows", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "file_format IN ('csv', 'xlsx')",
            name=op.f("ck_institutional_import_batches_file_format_valid"),
        ),
        sa.CheckConstraint(
            "import_mode IN ('all_or_nothing', 'partial_success')",
            name=op.f("ck_institutional_import_batches_import_mode_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('previewed', 'processing', 'completed', "
            "'completed_with_errors', 'failed', 'expired')",
            name=op.f("ck_institutional_import_batches_status_valid"),
        ),
        sa.CheckConstraint(
            "char_length(file_checksum_sha256) = 64",
            name=op.f("ck_institutional_import_batches_checksum_sha256_len"),
        ),
        sa.CheckConstraint(
            "total_rows >= 0",
            name=op.f("ck_institutional_import_batches_total_rows_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by_user_id"],
            ["users.id"],
            name=op.f("fk_institutional_import_batches_confirmed_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_institutional_import_batches_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["users.id"],
            name=op.f("fk_institutional_import_batches_uploaded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_institutional_import_batches")),
        sa.UniqueConstraint(
            "idempotency_key",
            name=op.f("uq_institutional_import_batches_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_import_batches_tenant_created",
        "institutional_import_batches",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_import_batches_tenant_status",
        "institutional_import_batches",
        ["tenant_id", "status"],
        unique=False,
    )

    op.create_table(
        "institutional_import_rows",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("email_normalized", sa.String(length=320), nullable=True),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("institutional_identifier", sa.String(length=100), nullable=True),
        sa.Column("department_code", sa.String(length=64), nullable=True),
        sa.Column("graduation_year", sa.Integer(), nullable=True),
        sa.Column("account_type", sa.String(length=32), nullable=True),
        sa.Column("role_code", sa.String(length=64), nullable=True),
        sa.Column(
            "validation_errors_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("execution_error", sa.Text(), nullable=True),
        sa.Column("created_user_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "row_number >= 2",
            name=op.f("ck_institutional_import_rows_row_number_min"),
        ),
        sa.CheckConstraint(
            "status IN ('valid', 'invalid', 'created', 'skipped', 'failed')",
            name=op.f("ck_institutional_import_rows_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["institutional_import_batches.id"],
            name=op.f("fk_institutional_import_rows_batch_id_institutional_import_batches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_user_id"],
            ["users.id"],
            name=op.f("fk_institutional_import_rows_created_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_institutional_import_rows_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_institutional_import_rows")),
        sa.UniqueConstraint("batch_id", "row_number", name="uq_import_rows_batch_row_num"),
    )
    op.create_index(
        "ix_import_rows_batch_status",
        "institutional_import_rows",
        ["batch_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_import_rows_tenant_batch",
        "institutional_import_rows",
        ["tenant_id", "batch_id"],
        unique=False,
    )

    op.create_table(
        "delivery_secrets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("outbox_event_id", sa.UUID(), nullable=True),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("activation_token_id", sa.UUID(), nullable=True),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("key_version", sa.String(length=32), nullable=False),
        sa.Column("nonce_b64", sa.String(length=32), nullable=False),
        sa.Column("ciphertext_b64", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('account_activation')",
            name=op.f("ck_delivery_secrets_purpose_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["activation_token_id"],
            ["activation_tokens.id"],
            name=op.f("fk_delivery_secrets_activation_token_id_activation_tokens"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["outbox_event_id"],
            ["outbox_events.id"],
            name=op.f("fk_delivery_secrets_outbox_event_id_outbox_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_delivery_secrets_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_delivery_secrets_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_secrets")),
    )
    op.create_index(
        "ix_delivery_secrets_expires_at", "delivery_secrets", ["expires_at"], unique=False
    )
    op.create_index(
        "ix_delivery_secrets_outbox_event_id",
        "delivery_secrets",
        ["outbox_event_id"],
        unique=False,
    )
    op.create_index(
        "ix_delivery_secrets_activation_token_id",
        "delivery_secrets",
        ["activation_token_id"],
        unique=False,
    )

    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")

    op.execute(
        """
        CREATE POLICY import_batches_isolation ON institutional_import_batches
        USING (app_is_platform_scope() OR tenant_id = app_current_tenant_id())
        WITH CHECK (app_is_platform_scope() OR tenant_id = app_current_tenant_id());
        """
    )
    op.execute(
        """
        CREATE POLICY import_rows_isolation ON institutional_import_rows
        USING (app_is_platform_scope() OR tenant_id = app_current_tenant_id())
        WITH CHECK (app_is_platform_scope() OR tenant_id = app_current_tenant_id());
        """
    )
    op.execute(
        """
        CREATE POLICY delivery_secrets_isolation ON delivery_secrets
        USING (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        WITH CHECK (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS delivery_secrets_isolation ON delivery_secrets;")
    op.execute("DROP POLICY IF EXISTS import_rows_isolation ON institutional_import_rows;")
    op.execute(
        "DROP POLICY IF EXISTS import_batches_isolation ON institutional_import_batches;"
    )

    for table in reversed(_RLS_TABLES):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_delivery_secrets_activation_token_id", table_name="delivery_secrets")
    op.drop_index("ix_delivery_secrets_outbox_event_id", table_name="delivery_secrets")
    op.drop_index("ix_delivery_secrets_expires_at", table_name="delivery_secrets")
    op.drop_table("delivery_secrets")

    op.drop_index("ix_import_rows_tenant_batch", table_name="institutional_import_rows")
    op.drop_index("ix_import_rows_batch_status", table_name="institutional_import_rows")
    op.drop_table("institutional_import_rows")

    op.drop_index("ix_import_batches_tenant_status", table_name="institutional_import_batches")
    op.drop_index("ix_import_batches_tenant_created", table_name="institutional_import_batches")
    op.drop_table("institutional_import_batches")
