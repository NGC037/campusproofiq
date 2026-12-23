"""Persist completeness configuration provenance and portfolio invariants.

Revision ID: 0013_student_domain_audit_hardening
Revises: 0012_student_domain_foundation
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_student_audit_fix"
down_revision: str | Sequence[str] | None = "0012_student_domain_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "student_section_completions",
        sa.Column("config_scope", sa.String(24), server_default="platform", nullable=False),
    )
    op.add_column("student_section_completions", sa.Column("config_version", sa.Integer()))
    op.create_check_constraint(
        "portfolio_record_type_fields_valid",
        "student_portfolio_records",
        "(record_type = 'project' AND credential_identifier IS NULL AND role IS NULL) OR "
        "(record_type = 'experience' AND organization IS NOT NULL AND role IS NOT NULL "
        "AND credential_identifier IS NULL) OR "
        "(record_type = 'achievement' AND organization IS NOT NULL AND role IS NULL "
        "AND is_team IS NULL AND technologies = '[]'::jsonb)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "portfolio_record_type_fields_valid", "student_portfolio_records", type_="check"
    )
    op.drop_column("student_section_completions", "config_version")
    op.drop_column("student_section_completions", "config_scope")
