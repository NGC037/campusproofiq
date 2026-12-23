"""Add department-scoped student RLS context and reconcile student metadata.

Revision ID: 0014_department_rls
Revises: 0013_student_audit_fix
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014_department_rls"
down_revision: str | Sequence[str] | None = "0013_student_audit_fix"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STUDENT_TABLES = (
    "student_academic_records",
    "student_career_preferences",
    "student_skills",
    "student_portfolio_records",
    "student_consents",
    "student_professional_links",
    "student_section_completions",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_department_id() RETURNS uuid
        LANGUAGE plpgsql STABLE AS $$
        DECLARE raw_val text;
        BEGIN
          raw_val := NULLIF(btrim(current_setting('app.department_id', true)), '');
          IF raw_val IS NULL THEN RETURN NULL; END IF;
          RETURN raw_val::uuid;
        EXCEPTION WHEN invalid_text_representation THEN RETURN NULL;
        END $$
        """
    )
    op.execute("DROP POLICY student_profiles_isolation ON student_profiles")
    op.execute(
        """
        CREATE POLICY student_profiles_isolation ON student_profiles
        USING (
          app_is_platform_scope()
          OR (
            current_setting('app.scope', true) = 'tenant'
            AND student_type = 'college_connected'
            AND tenant_id = app_current_tenant_id()
          )
          OR (
            current_setting('app.scope', true) = 'department'
            AND student_type = 'college_connected'
            AND tenant_id = app_current_tenant_id()
            AND department_id = app_current_department_id()
          )
          OR (app_current_user_id() IS NOT NULL AND user_id = app_current_user_id())
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (
            current_setting('app.scope', true) = 'tenant'
            AND student_type = 'college_connected'
            AND tenant_id = app_current_tenant_id()
          )
          OR (
            current_setting('app.scope', true) = 'department'
            AND student_type = 'college_connected'
            AND tenant_id = app_current_tenant_id()
            AND department_id = app_current_department_id()
          )
          OR (
            student_type = 'independent' AND tenant_id IS NULL
            AND app_current_user_id() IS NOT NULL AND user_id = app_current_user_id()
          )
        )
        """
    )

    for table in _STUDENT_TABLES:
        # Identifiers are selected only from the module-level fixed table allowlist.
        op.execute(f"DROP POLICY {table}_scope_access ON {table}")  # noqa: S608
        op.execute(
            f"""
            CREATE POLICY {table}_scope_access ON {table}
            USING (
              app_is_platform_scope()
              OR (
                tenant_id = app_current_tenant_id()
                AND current_setting('app.scope', true) = 'tenant'
              )
              OR (
                tenant_id = app_current_tenant_id()
                AND current_setting('app.scope', true) = 'department'
                AND EXISTS (
                  SELECT 1 FROM student_profiles sp
                  WHERE sp.id = student_profile_id
                    AND sp.department_id = app_current_department_id()
                )
              )
              OR EXISTS (
                SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id()
              )
            )
            WITH CHECK (
              app_is_platform_scope()
              OR (
                tenant_id = app_current_tenant_id()
                AND current_setting('app.scope', true) = 'tenant'
              )
              OR (
                tenant_id = app_current_tenant_id()
                AND current_setting('app.scope', true) = 'department'
                AND EXISTS (
                  SELECT 1 FROM student_profiles sp
                  WHERE sp.id = student_profile_id
                    AND sp.department_id = app_current_department_id()
                )
              )
              OR EXISTS (
                SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id()
              )
            )
            """  # noqa: S608
        )


def downgrade() -> None:
    for table in _STUDENT_TABLES:
        # Identifiers are selected only from the module-level fixed table allowlist.
        op.execute(f"DROP POLICY {table}_scope_access ON {table}")  # noqa: S608
        op.execute(
            f"""
            CREATE POLICY {table}_scope_access ON {table}
            USING (
              app_is_platform_scope()
              OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
              OR EXISTS (
                SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id()
              )
            )
            WITH CHECK (
              app_is_platform_scope()
              OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
              OR EXISTS (
                SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id()
              )
            )
            """  # noqa: S608
        )
    op.execute("DROP POLICY student_profiles_isolation ON student_profiles")
    op.execute(
        """
        CREATE POLICY student_profiles_isolation ON student_profiles
        USING (
          app_is_platform_scope()
          OR (student_type = 'college_connected' AND tenant_id = app_current_tenant_id())
          OR (app_current_user_id() IS NOT NULL AND user_id = app_current_user_id())
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (student_type = 'college_connected' AND tenant_id = app_current_tenant_id())
          OR (student_type = 'independent' AND tenant_id IS NULL
              AND app_current_user_id() IS NOT NULL AND user_id = app_current_user_id())
        )
        """
    )
    op.execute("DROP FUNCTION app_current_department_id()")

