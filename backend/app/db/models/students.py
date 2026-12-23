"""Student profile model supporting college-connected and independent students (DEC-024)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import AvailabilityStatus, PlacementStatus


class StudentProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Authoritative student profile (single profile per user).

    Enforces DEC-024:
    - ``college_connected`` students MUST have ``tenant_id IS NOT NULL``.
    - ``independent`` students MUST have ``tenant_id IS NULL``.
    """

    __tablename__ = "student_profiles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_student_profiles_tenant_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "student_type IN ('college_connected', 'independent')",
            name="student_type_valid",
        ),
        CheckConstraint(
            "("
            "(student_type = 'college_connected' AND tenant_id IS NOT NULL) OR "
            "(student_type = 'independent' AND tenant_id IS NULL)"
            ")",
            name="tenant_matches_student_type",
        ),
        CheckConstraint(
            "(department_id IS NULL) OR (tenant_id IS NOT NULL)",
            name="dept_requires_tenant",
        ),
        CheckConstraint(
            "graduation_year IS NULL OR (graduation_year BETWEEN 1990 AND 2100)",
            name="graduation_year_range",
        ),
        CheckConstraint(
            "availability_status IN "
            "('actively_seeking', 'open', 'not_seeking', 'placed', 'not_specified')",
            name="availability_status_valid",
        ),
        CheckConstraint(
            "placement_status IN "
            "('not_placed', 'ongoing', 'offered', 'joined', 'higher_studies', 'opted_out')",
            name="placement_status_valid",
        ),
        Index(
            "uq_student_profiles_tenant_inst_id",
            "tenant_id",
            "institutional_student_id",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL AND institutional_student_id IS NOT NULL"),
        ),
        Index("ix_student_profiles_tenant_type", "tenant_id", "student_type"),
        Index("ix_student_profiles_tenant_dept", "tenant_id", "department_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    student_type: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"),
        nullable=True,
    )
    department_id: Mapped[UUID | None] = mapped_column(nullable=True)
    institutional_student_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    availability_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AvailabilityStatus.NOT_SPECIFIED.value,
        server_default=AvailabilityStatus.NOT_SPECIFIED.value,
    )
    placement_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=PlacementStatus.NOT_PLACED.value,
        server_default=PlacementStatus.NOT_PLACED.value,
    )
    is_minor: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    display_name: Mapped[str | None] = mapped_column(String(120))
    legal_name: Mapped[str | None] = mapped_column(String(255))
    profile_photo_ref: Mapped[str | None] = mapped_column(String(512))
    city: Mapped[str | None] = mapped_column(String(120))
    state_or_region: Mapped[str | None] = mapped_column(String(120))
    country_code: Mapped[str | None] = mapped_column(String(2))
    preferred_language: Mapped[str | None] = mapped_column(String(35))
    profile_visibility: Mapped[str] = mapped_column(
        String(24), nullable=False, default="private", server_default="private"
    )
