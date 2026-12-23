"""Permit authorized university context to use platform audit chains.

Revision ID: 0011_governance_audit_rls
Revises: 0010_policy_review_reason
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011_governance_audit_rls"
down_revision: str | Sequence[str] | None = "0010_policy_review_reason"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP POLICY audit_chain_heads_isolation ON audit_chain_heads")
    op.execute(
        """
        CREATE POLICY audit_chain_heads_isolation ON audit_chain_heads
        USING (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND current_setting('app.scope', true) = 'university')
        )
        """
    )
    op.execute("DROP POLICY audit_events_insert ON audit_events")
    op.execute(
        """
        CREATE POLICY audit_events_insert ON audit_events
        FOR INSERT
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND chain_key = 'platform'
              AND current_setting('app.scope', true) = 'university')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY audit_events_insert ON audit_events")
    op.execute(
        """
        CREATE POLICY audit_events_insert ON audit_events
        FOR INSERT
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        """
    )
    op.execute("DROP POLICY audit_chain_heads_isolation ON audit_chain_heads")
    op.execute(
        """
        CREATE POLICY audit_chain_heads_isolation ON audit_chain_heads
        USING (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        """
    )
