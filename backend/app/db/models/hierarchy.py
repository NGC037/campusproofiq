"""Institutional hierarchy models: University, College (Tenant), Department."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import CollegeStatus, DepartmentStatus, UniversityStatus


class University(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Top-level university entity (optional parent of colleges/tenants)."""

    __tablename__ = "universities"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="status_valid",
        ),
        Index("ix_universities_status", "status"),
    )

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(String(512), nullable=True)
    country: Mapped[str] = mapped_column(String(100), nullable=False, server_default="India")
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=UniversityStatus.ACTIVE.value,
        server_default=UniversityStatus.ACTIVE.value,
    )

    colleges: Mapped[list[College]] = relationship(back_populates="university")


class College(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Institutional college tenant. May optionally belong to a University."""

    __tablename__ = "colleges"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'active', 'suspended', 'archived')",
            name="status_valid",
        ),
        Index("ix_colleges_university_id", "university_id"),
        Index("ix_colleges_status", "status"),
    )

    university_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("universities.id", ondelete="SET NULL"),
        nullable=True,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    website: Mapped[str | None] = mapped_column(String(512), nullable=True)
    country: Mapped[str] = mapped_column(String(100), nullable=False, server_default="India")
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CollegeStatus.ACTIVE.value,
        server_default=CollegeStatus.ACTIVE.value,
    )
    settings_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default="{}",
    )

    university: Mapped[University | None] = relationship(back_populates="colleges")
    departments: Mapped[list[Department]] = relationship(back_populates="college")


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Academic department strictly scoped to one college tenant."""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_departments_tenant_code"),
        # Supports composite FKs (tenant_id, department_id) preventing cross-tenant refs.
        UniqueConstraint("tenant_id", "id", name="uq_departments_tenant_id"),
        CheckConstraint(
            "status IN ('active', 'inactive', 'archived')",
            name="status_valid",
        ),
        Index("ix_departments_tenant_status", "tenant_id", "status"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=DepartmentStatus.ACTIVE.value,
        server_default=DepartmentStatus.ACTIVE.value,
    )

    college: Mapped[College] = relationship(back_populates="departments")
