"""Store policy review reasons separately from immutable proposal content.

Revision ID: 0010_policy_review_reason
Revises: 0009_governance_university_scope
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_policy_review_reason"
down_revision: str | Sequence[str] | None = "0009_governance_university_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("policy_versions", sa.Column("review_reason", sa.Text(), nullable=True))
    op.execute("DROP TRIGGER trg_policy_versions_immutable ON policy_versions")
    op.execute("""
        CREATE TRIGGER trg_policy_versions_immutable
        BEFORE UPDATE ON policy_versions FOR EACH ROW
        EXECUTE FUNCTION protect_governance_version_content()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION protect_governance_version_content()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_TABLE_NAME = 'configuration_versions' THEN
            RAISE EXCEPTION 'configuration_versions is append-only';
          ELSIF TG_TABLE_NAME = 'policy_versions' THEN
            IF (to_jsonb(NEW) - ARRAY['status','approved_by_user_id','review_reason','updated_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status','approved_by_user_id','review_reason','updated_at']) THEN
              RAISE EXCEPTION 'policy version content is immutable';
            END IF;
          ELSIF TG_TABLE_NAME = 'notification_templates' THEN
            IF (to_jsonb(NEW) - ARRAY['active','updated_at'])
               IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['active','updated_at']) THEN
              RAISE EXCEPTION 'notification template versions are immutable';
            END IF;
          END IF;
          RETURN NEW;
        END
        $$;
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_policy_versions_immutable ON policy_versions")
    op.drop_column("policy_versions", "review_reason")
    op.execute("""
        CREATE TRIGGER trg_policy_versions_immutable
        BEFORE UPDATE ON policy_versions FOR EACH ROW
        EXECUTE FUNCTION protect_governance_version_content()
    """)
