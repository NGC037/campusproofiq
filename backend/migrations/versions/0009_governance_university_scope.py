"""Allow tenant context to resolve its university-scoped governance records.

Revision ID: 0009_governance_university_scope
Revises: 0008_governance_foundation
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009_governance_university_scope"
down_revision: str | Sequence[str] | None = "0008_governance_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION app_governance_scope_allowed(kind text, object_id uuid)
        RETURNS boolean LANGUAGE sql STABLE AS $$
          SELECT app_is_platform_scope() OR CASE kind
            WHEN 'tenant' THEN object_id = app_current_tenant_id()
            WHEN 'department' THEN EXISTS (
              SELECT 1 FROM departments d
              WHERE d.id = object_id AND d.tenant_id = app_current_tenant_id())
            WHEN 'university' THEN
              object_id = NULLIF(current_setting('app.university_id', true), '')::uuid
              OR EXISTS (SELECT 1 FROM colleges c
                WHERE c.university_id = object_id AND c.id = app_current_tenant_id())
            ELSE false END
        $$;
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION app_governance_scope_allowed(kind text, object_id uuid)
        RETURNS boolean LANGUAGE sql STABLE AS $$
          SELECT app_is_platform_scope() OR CASE kind
            WHEN 'tenant' THEN object_id = app_current_tenant_id()
            WHEN 'department' THEN EXISTS (
              SELECT 1 FROM departments d
              WHERE d.id = object_id AND d.tenant_id = app_current_tenant_id())
            WHEN 'university' THEN
              object_id = NULLIF(current_setting('app.university_id', true), '')::uuid
            ELSE false END
        $$;
    """)
