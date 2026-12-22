"""Create student_profiles with DEC-024 college-connected/independent CHECK constraint.

Revision ID: 0003_student_profiles
Revises: 0002_identity_and_roles
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_student_profiles"
down_revision: str | Sequence[str] | None = "0002_identity_and_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "student_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("student_type", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("department_id", sa.UUID(), nullable=True),
        sa.Column("institutional_student_id", sa.String(length=100), nullable=True),
        sa.Column("graduation_year", sa.Integer(), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column(
            "availability_status",
            sa.String(length=32),
            server_default="not_specified",
            nullable=False,
        ),
        sa.Column(
            "placement_status",
            sa.String(length=32),
            server_default="not_placed",
            nullable=False,
        ),
        sa.Column("is_minor", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
            "student_type IN ('college_connected', 'independent')",
            name=op.f("ck_student_profiles_student_type_valid"),
        ),
        sa.CheckConstraint(
            "("
            "(student_type = 'college_connected' AND tenant_id IS NOT NULL) OR "
            "(student_type = 'independent' AND tenant_id IS NULL)"
            ")",
            name=op.f("ck_student_profiles_tenant_matches_student_type"),
        ),
        sa.CheckConstraint(
            "(department_id IS NULL) OR (tenant_id IS NOT NULL)",
            name=op.f("ck_student_profiles_dept_requires_tenant"),
        ),
        sa.CheckConstraint(
            "graduation_year IS NULL OR (graduation_year BETWEEN 1990 AND 2100)",
            name=op.f("ck_student_profiles_graduation_year_range"),
        ),
        sa.CheckConstraint(
            "availability_status IN "
            "('actively_seeking', 'open', 'not_seeking', 'placed', 'not_specified')",
            name=op.f("ck_student_profiles_availability_status_valid"),
        ),
        sa.CheckConstraint(
            "placement_status IN "
            "('not_placed', 'ongoing', 'offered', 'joined', 'higher_studies', 'opted_out')",
            name=op.f("ck_student_profiles_placement_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_student_profiles_tenant_dept",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_student_profiles_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_student_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_student_profiles")),
        sa.UniqueConstraint("user_id", name=op.f("uq_student_profiles_user_id")),
    )
    op.create_index(
        "uq_student_profiles_tenant_inst_id",
        "student_profiles",
        ["tenant_id", "institutional_student_id"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL AND institutional_student_id IS NOT NULL"),
    )
    op.create_index(
        "ix_student_profiles_tenant_type",
        "student_profiles",
        ["tenant_id", "student_type"],
        unique=False,
    )
    op.create_index(
        "ix_student_profiles_tenant_dept",
        "student_profiles",
        ["tenant_id", "department_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_student_profiles_tenant_dept", table_name="student_profiles")
    op.drop_index("ix_student_profiles_tenant_type", table_name="student_profiles")
    op.drop_index("uq_student_profiles_tenant_inst_id", table_name="student_profiles")
    op.drop_table("student_profiles")
