"""Allow owner self-writes under explicit self context.

Revision ID: 0015_student_self_rls
Revises: 0014_department_rls
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0015_student_self_rls"
down_revision: str | Sequence[str] | None = "0014_department_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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
          OR (
            app_current_user_id() IS NOT NULL
            AND user_id = app_current_user_id()
            AND (
              (student_type = 'college_connected' AND tenant_id = app_current_tenant_id())
              OR (student_type = 'independent' AND tenant_id IS NULL)
            )
          )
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
            app_current_user_id() IS NOT NULL
            AND user_id = app_current_user_id()
            AND (
              (student_type = 'college_connected' AND tenant_id = app_current_tenant_id())
              OR (student_type = 'independent' AND tenant_id IS NULL)
            )
          )
        )
        """
    )


def downgrade() -> None:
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
