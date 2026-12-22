"""Identity, role catalog, memberships, and scoped role assignments."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import AccountStatus, MembershipStatus


class RoleDefinition(Base):
    """Stable canonical catalog of the 8 approved platform roles."""

    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('platform', 'university', 'tenant', 'department', 'company', 'self')",
            name="scope_type_valid",
        ),
    )

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Core user identity record (no MFA fields, no session endpoints here)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "account_status IN ('pending_activation', 'active', 'suspended', 'deactivated')",
            name="account_status_valid",
        ),
        Index("uq_users_email_lower", func.lower(text("email")), unique=True),
        Index("ix_users_account_status", "account_status"),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    account_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AccountStatus.PENDING_ACTIVATION.value,
        server_default=AccountStatus.PENDING_ACTIVATION.value,
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    memberships: Mapped[list[InstitutionalMembership]] = relationship(back_populates="user")
    role_assignments: Mapped[list[RoleAssignment]] = relationship(
        back_populates="user",
        foreign_keys="RoleAssignment.user_id",
    )


class InstitutionalMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Associates a user with a university/college/department institution."""

    __tablename__ = "institutional_memberships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_inst_memberships_tenant_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('pending', 'active', 'suspended', 'ended')",
            name="status_valid",
        ),
        CheckConstraint(
            "(department_id IS NULL) OR (tenant_id IS NOT NULL)",
            name="dept_requires_tenant",
        ),
        CheckConstraint(
            "(tenant_id IS NOT NULL) OR (university_id IS NOT NULL)",
            name="institution_required",
        ),
        Index(
            "uq_inst_memberships_user_tenant",
            "user_id",
            "tenant_id",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL AND status IN ('pending', 'active')"),
        ),
        Index(
            "uq_inst_memberships_user_univ",
            "user_id",
            "university_id",
            unique=True,
            postgresql_where=text(
                "tenant_id IS NULL AND university_id IS NOT NULL "
                "AND status IN ('pending', 'active')"
            ),
        ),
        Index(
            "uq_inst_memberships_tenant_ident",
            "tenant_id",
            "institutional_identifier",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL AND institutional_identifier IS NOT NULL"),
        ),
        Index("ix_inst_memberships_tenant_status", "tenant_id", "status"),
        Index("ix_inst_memberships_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    university_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("universities.id", ondelete="RESTRICT"), nullable=True
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    department_id: Mapped[UUID | None] = mapped_column(nullable=True)
    institutional_identifier: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=MembershipStatus.ACTIVE.value,
        server_default=MembershipStatus.ACTIVE.value,
    )
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="memberships")


class RoleAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Scoped assignment linking a User to a canonical RoleDefinition.

    Keeps platform-wide roles strictly separated from tenant/department/self roles.
    """

    __tablename__ = "role_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_role_assignments_tenant_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "scope_type IN ('platform', 'university', 'tenant', 'department', 'company', 'self')",
            name="scope_type_valid",
        ),
        CheckConstraint(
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
            name="scope_columns_match",
        ),
        Index(
            "uq_role_assignments_active",
            "user_id",
            "role_code",
            "scope_type",
            "university_id",
            "tenant_id",
            "department_id",
            "company_ref_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_role_assignments_tenant_role", "tenant_id", "role_code"),
        Index("ix_role_assignments_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role_code: Mapped[str] = mapped_column(
        ForeignKey("roles.code", ondelete="RESTRICT"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    university_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("universities.id", ondelete="RESTRICT"), nullable=True
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    department_id: Mapped[UUID | None] = mapped_column(nullable=True)
    membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("institutional_memberships.id", ondelete="SET NULL"), nullable=True
    )
    company_ref_id: Mapped[UUID | None] = mapped_column(nullable=True)
    granted_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(
        back_populates="role_assignments",
        foreign_keys=[user_id],
    )
