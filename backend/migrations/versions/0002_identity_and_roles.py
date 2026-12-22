"""Create identity foundation: roles, users, institutional_memberships, role_assignments.

Revision ID: 0002_identity_and_roles
Revises: 0001_institutional_hierarchy
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_identity_and_roles"
down_revision: str | Sequence[str] | None = "0001_institutional_hierarchy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_ROLES = [
    {
        "code": "platform_support_admin",
        "display_name": "Main Admin / Platform Support",
        "scope_type": "platform",
        "description": "Platform governance, tenant onboarding, company verification, and audited support.",
        "is_system": True,
    },
    {
        "code": "university_admin",
        "display_name": "University Admin",
        "scope_type": "university",
        "description": "Cross-college metrics, hierarchy oversight, and university-level reporting.",
        "is_system": True,
    },
    {
        "code": "college_admin",
        "display_name": "College Admin (Principal)",
        "scope_type": "tenant",
        "description": "Institutional account lifecycle, top-level role assignments, and summary oversight (DEC-023).",
        "is_system": True,
    },
    {
        "code": "tp_officer",
        "display_name": "T&P Officer",
        "scope_type": "tenant",
        "description": "Placement operations, evidence/review policies, eligibility, drives, appeals, and operational permissions (DEC-023).",
        "is_system": True,
    },
    {
        "code": "department_coordinator",
        "display_name": "Department Coordinator",
        "scope_type": "department",
        "description": "Department cohort monitoring, support follow-up, and department-level reports.",
        "is_system": True,
    },
    {
        "code": "mentor",
        "display_name": "Mentor / Assessor",
        "scope_type": "tenant",
        "description": "Evidence attestation, supervised walkthroughs/vivas, assessments, and assigned student mentoring.",
        "is_system": True,
    },
    {
        "code": "student",
        "display_name": "Student",
        "scope_type": "self",
        "description": "Dynamic student profile, evidence, consents, learning, mock drives, applications, and appeals.",
        "is_system": True,
    },
    {
        "code": "recruiter",
        "display_name": "Recruiter",
        "scope_type": "company",
        "description": "Company-scoped campus placement and independent talent marketplace recruitment.",
        "is_system": True,
    },
]


def upgrade() -> None:
    roles_table = op.create_table(
        "roles",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("scope_type", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform', 'university', 'tenant', 'department', 'company', 'self')",
            name=op.f("ck_roles_scope_type_valid"),
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_roles")),
    )
    op.bulk_insert(roles_table, _SEED_ROLES)

    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column(
            "account_status",
            sa.String(length=32),
            server_default="pending_activation",
            nullable=False,
        ),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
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
            "account_status IN ('pending_activation', 'active', 'suspended', 'deactivated')",
            name=op.f("ck_users_account_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)
    op.create_index("ix_users_account_status", "users", ["account_status"], unique=False)

    op.create_table(
        "institutional_memberships",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("university_id", sa.UUID(), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("department_id", sa.UUID(), nullable=True),
        sa.Column("institutional_identifier", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="active", nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('pending', 'active', 'suspended', 'ended')",
            name=op.f("ck_institutional_memberships_status_valid"),
        ),
        sa.CheckConstraint(
            "(department_id IS NULL) OR (tenant_id IS NOT NULL)",
            name=op.f("ck_institutional_memberships_dept_requires_tenant"),
        ),
        sa.CheckConstraint(
            "(tenant_id IS NOT NULL) OR (university_id IS NOT NULL)",
            name=op.f("ck_institutional_memberships_institution_required"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_inst_memberships_tenant_dept",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_institutional_memberships_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["university_id"],
            ["universities.id"],
            name=op.f("fk_institutional_memberships_university_id_universities"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_institutional_memberships_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_institutional_memberships")),
    )
    op.create_index(
        "uq_inst_memberships_user_tenant",
        "institutional_memberships",
        ["user_id", "tenant_id"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL AND status IN ('pending', 'active')"),
    )
    op.create_index(
        "uq_inst_memberships_user_univ",
        "institutional_memberships",
        ["user_id", "university_id"],
        unique=True,
        postgresql_where=sa.text(
            "tenant_id IS NULL AND university_id IS NOT NULL AND status IN ('pending', 'active')"
        ),
    )
    op.create_index(
        "uq_inst_memberships_tenant_ident",
        "institutional_memberships",
        ["tenant_id", "institutional_identifier"],
        unique=True,
        postgresql_where=sa.text("tenant_id IS NOT NULL AND institutional_identifier IS NOT NULL"),
    )
    op.create_index(
        "ix_inst_memberships_tenant_status",
        "institutional_memberships",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_inst_memberships_user_id", "institutional_memberships", ["user_id"], unique=False
    )

    op.create_table(
        "role_assignments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("role_code", sa.String(length=64), nullable=False),
        sa.Column("scope_type", sa.String(length=32), nullable=False),
        sa.Column("university_id", sa.UUID(), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=True),
        sa.Column("department_id", sa.UUID(), nullable=True),
        sa.Column("membership_id", sa.UUID(), nullable=True),
        sa.Column("company_ref_id", sa.UUID(), nullable=True),
        sa.Column("granted_by_user_id", sa.UUID(), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
            "scope_type IN ('platform', 'university', 'tenant', 'department', 'company', 'self')",
            name=op.f("ck_role_assignments_scope_type_valid"),
        ),
        sa.CheckConstraint(
            "("
            "(scope_type = 'platform' AND university_id IS NULL AND tenant_id IS NULL "
            "AND department_id IS NULL AND company_ref_id IS NULL) OR "
            "(scope_type = 'university' AND university_id IS NOT NULL AND tenant_id IS NULL "
            "AND department_id IS NULL AND company_ref_id IS NULL) OR "
            "(scope_type = 'tenant' AND tenant_id IS NOT NULL AND department_id IS NULL "
            "AND company_ref_id IS NULL) OR "
            "(scope_type = 'department' AND tenant_id IS NOT NULL AND department_id IS NOT NULL "
            "AND company_ref_id IS NULL) OR "
            "(scope_type = 'company' AND company_ref_id IS NOT NULL AND tenant_id IS NULL "
            "AND university_id IS NULL AND department_id IS NULL) OR "
            "(scope_type = 'self' AND university_id IS NULL AND tenant_id IS NULL "
            "AND department_id IS NULL AND company_ref_id IS NULL)"
            ")",
            name=op.f("ck_role_assignments_scope_columns_match"),
        ),
        sa.ForeignKeyConstraint(
            ["granted_by_user_id"],
            ["users.id"],
            name=op.f("fk_role_assignments_granted_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["membership_id"],
            ["institutional_memberships.id"],
            name=op.f("fk_role_assignments_membership_id_institutional_memberships"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["role_code"],
            ["roles.code"],
            name=op.f("fk_role_assignments_role_code_roles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_role_assignments_tenant_dept",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["colleges.id"],
            name=op.f("fk_role_assignments_tenant_id_colleges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["university_id"],
            ["universities.id"],
            name=op.f("fk_role_assignments_university_id_universities"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_role_assignments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_role_assignments")),
    )
    op.create_index(
        "uq_role_assignments_active",
        "role_assignments",
        [
            "user_id",
            "role_code",
            "scope_type",
            "university_id",
            "tenant_id",
            "department_id",
            "company_ref_id",
        ],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        "ix_role_assignments_tenant_role",
        "role_assignments",
        ["tenant_id", "role_code"],
        unique=False,
    )
    op.create_index("ix_role_assignments_user_id", "role_assignments", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_role_assignments_user_id", table_name="role_assignments")
    op.drop_index("ix_role_assignments_tenant_role", table_name="role_assignments")
    op.drop_index("uq_role_assignments_active", table_name="role_assignments")
    op.drop_table("role_assignments")

    op.drop_index("ix_inst_memberships_user_id", table_name="institutional_memberships")
    op.drop_index("ix_inst_memberships_tenant_status", table_name="institutional_memberships")
    op.drop_index("uq_inst_memberships_tenant_ident", table_name="institutional_memberships")
    op.drop_index("uq_inst_memberships_user_univ", table_name="institutional_memberships")
    op.drop_index("uq_inst_memberships_user_tenant", table_name="institutional_memberships")
    op.drop_table("institutional_memberships")

    op.drop_index("ix_users_account_status", table_name="users")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_table("users")
    op.drop_table("roles")
