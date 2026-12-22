"""Enable fail-closed PostgreSQL Row-Level Security (RLS) for tenant isolation.

Revision ID: 0005_rls_and_tenant_isolation
Revises: 0004_audit_and_outbox
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_rls_and_tenant_isolation"
down_revision: str | Sequence[str] | None = "0004_audit_and_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RLS_TABLES = (
    "colleges",
    "departments",
    "institutional_memberships",
    "role_assignments",
    "student_profiles",
    "audit_chain_heads",
    "audit_events",
    "outbox_events",
)


def upgrade() -> None:
    # Safe, fail-closed transaction-local context helper functions.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_tenant_id()
        RETURNS uuid
        LANGUAGE plpgsql
        STABLE
        AS $$
        DECLARE
            raw_val text;
        BEGIN
            raw_val := NULLIF(btrim(current_setting('app.tenant_id', true)), '');
            IF raw_val IS NULL THEN
                RETURN NULL;
            END IF;
            RETURN raw_val::uuid;
        EXCEPTION
            WHEN invalid_text_representation THEN
                RETURN NULL;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user_id()
        RETURNS uuid
        LANGUAGE plpgsql
        STABLE
        AS $$
        DECLARE
            raw_val text;
        BEGIN
            raw_val := NULLIF(btrim(current_setting('app.user_id', true)), '');
            IF raw_val IS NULL THEN
                RETURN NULL;
            END IF;
            RETURN raw_val::uuid;
        EXCEPTION
            WHEN invalid_text_representation THEN
                RETURN NULL;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_is_platform_scope()
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT COALESCE(current_setting('app.scope', true), '') = 'platform';
        $$;
        """
    )

    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")

    # colleges (tenant root: id = tenant_id)
    op.execute(
        """
        CREATE POLICY colleges_isolation ON colleges
        USING (app_is_platform_scope() OR id = app_current_tenant_id())
        WITH CHECK (app_is_platform_scope() OR id = app_current_tenant_id());
        """
    )

    # departments (strict tenant isolation)
    op.execute(
        """
        CREATE POLICY departments_isolation ON departments
        USING (app_is_platform_scope() OR tenant_id = app_current_tenant_id())
        WITH CHECK (app_is_platform_scope() OR tenant_id = app_current_tenant_id());
        """
    )

    # institutional_memberships (tenant, self, or explicit platform scope)
    op.execute(
        """
        CREATE POLICY inst_memberships_isolation ON institutional_memberships
        USING (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
            OR (app_current_user_id() IS NOT NULL AND user_id = app_current_user_id())
        )
        WITH CHECK (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        );
        """
    )

    # role_assignments (platform-level rows never exposed to tenant queries)
    op.execute(
        """
        CREATE POLICY role_assignments_isolation ON role_assignments
        USING (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
            OR (app_current_user_id() IS NOT NULL AND user_id = app_current_user_id())
        )
        WITH CHECK (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        );
        """
    )

    # student_profiles:
    # - College tenant sees ONLY college_connected students of its own tenant.
    # - Independent students (tenant_id IS NULL) are NEVER visible to tenant queries.
    # - Authenticated user sees/edits ONLY own profile when app.user_id is set.
    # - Explicit platform scope grants administrative access.
    op.execute(
        """
        CREATE POLICY student_profiles_isolation ON student_profiles
        USING (
            app_is_platform_scope()
            OR (
                student_type = 'college_connected'
                AND tenant_id IS NOT NULL
                AND tenant_id = app_current_tenant_id()
            )
            OR (
                app_current_user_id() IS NOT NULL
                AND user_id = app_current_user_id()
            )
        )
        WITH CHECK (
            app_is_platform_scope()
            OR (
                student_type = 'college_connected'
                AND tenant_id IS NOT NULL
                AND tenant_id = app_current_tenant_id()
            )
            OR (
                student_type = 'independent'
                AND tenant_id IS NULL
                AND app_current_user_id() IS NOT NULL
                AND user_id = app_current_user_id()
            )
        );
        """
    )

    # audit_chain_heads (per-scope isolation)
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
        );
        """
    )

    # audit_events (append-only enforced by trigger + per-scope RLS)
    op.execute(
        """
        CREATE POLICY audit_events_select ON audit_events
        FOR SELECT
        USING (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        );
        """
    )
    op.execute(
        """
        CREATE POLICY audit_events_insert ON audit_events
        FOR INSERT
        WITH CHECK (
            app_is_platform_scope()
            OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        );
        """
    )

    # outbox_events (strict tenant vs platform scope)
    op.execute(
        """
        CREATE POLICY outbox_events_isolation ON outbox_events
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
    op.execute("DROP POLICY IF EXISTS outbox_events_isolation ON outbox_events;")
    op.execute("DROP POLICY IF EXISTS audit_events_insert ON audit_events;")
    op.execute("DROP POLICY IF EXISTS audit_events_select ON audit_events;")
    op.execute("DROP POLICY IF EXISTS audit_chain_heads_isolation ON audit_chain_heads;")
    op.execute("DROP POLICY IF EXISTS student_profiles_isolation ON student_profiles;")
    op.execute("DROP POLICY IF EXISTS role_assignments_isolation ON role_assignments;")
    op.execute("DROP POLICY IF EXISTS inst_memberships_isolation ON institutional_memberships;")
    op.execute("DROP POLICY IF EXISTS departments_isolation ON departments;")
    op.execute("DROP POLICY IF EXISTS colleges_isolation ON colleges;")

    for table in reversed(_RLS_TABLES):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP FUNCTION IF EXISTS app_is_platform_scope();")
    op.execute("DROP FUNCTION IF EXISTS app_current_user_id();")
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant_id();")
