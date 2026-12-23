"""Structured student profile records, skills, consent and provenance."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class StudentAcademicRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured academic qualification / education history for a student."""

    __tablename__ = "student_academic_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_student_academics_tenant_dept",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "starts_on IS NULL OR ends_on IS NULL OR ends_on >= starts_on",
            name="date_order",
        ),
        CheckConstraint(
            "completion_status IN ('in_progress','completed','withdrawn')",
            name="completion_status_valid",
        ),
        CheckConstraint(
            "verification_status IN "
            "('student_provided','evidence_submitted','under_review','verified','rejected','expired')",
            name="verification_status_valid",
        ),
        CheckConstraint(
            "score IS NULL OR (score >= 0 AND score <= 1000)",
            name="score_range",
        ),
        Index("ix_student_academics_profile", "student_profile_id", "starts_on"),
    )

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    qualification: Mapped[str] = mapped_column(String(200), nullable=False)
    institution_name: Mapped[str] = mapped_column(String(255), nullable=False)
    department_id: Mapped[UUID | None] = mapped_column(nullable=True)
    specialization: Mapped[str | None] = mapped_column(String(200), nullable=True)
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    completion_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="in_progress"
    )
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    grading_scale: Mapped[str | None] = mapped_column(String(64), nullable=True)
    academic_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    semester: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="student_provided"
    )
    evidence_reference_id: Mapped[UUID | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="student")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StudentCareerPreferences(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Student career targets, employment preferences, and availability."""

    __tablename__ = "student_career_preferences"
    __table_args__ = (UniqueConstraint("student_profile_id", name="uq_student_career_profile"),)

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    preferred_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_industries: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    preferred_locations: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    employment_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    internship_interested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    full_time_interested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    higher_education_interested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    available_from: Mapped[date | None] = mapped_column(Date, nullable=True)


class StudentSkill(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Master-data-backed student skill association and verification state."""

    __tablename__ = "student_skills"
    __table_args__ = (
        UniqueConstraint("student_profile_id", "skill_entry_id", name="uq_student_skill"),
        CheckConstraint(
            "proficiency IS NULL OR proficiency BETWEEN 1 AND 5", name="proficiency_range"
        ),
        CheckConstraint(
            "experience_years IS NULL OR experience_years BETWEEN 0 AND 80",
            name="experience_years_range",
        ),
        CheckConstraint(
            "state IN ('claimed','observed','evidence_linked','verified','expired')",
            name="state_valid",
        ),
        Index("ix_student_skills_profile", "student_profile_id", "state"),
    )

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    skill_entry_id: Mapped[UUID] = mapped_column(
        ForeignKey("master_data_entries.id", ondelete="RESTRICT"), nullable=False
    )
    proficiency: Mapped[int | None] = mapped_column(Integer, nullable=True)
    experience_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_used_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    state: Mapped[str] = mapped_column(String(24), nullable=False, default="claimed")
    evidence_reference_id: Mapped[UUID | None] = mapped_column(nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="student")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StudentPortfolioRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured student project, experience, or achievement/certification."""

    __tablename__ = "student_portfolio_records"
    __table_args__ = (
        CheckConstraint(
            "record_type IN ('project','experience','achievement')", name="record_type_valid"
        ),
        CheckConstraint(
            "starts_on IS NULL OR ends_on IS NULL OR ends_on >= starts_on",
            name="date_order",
        ),
        CheckConstraint(
            "verification_status IN "
            "('student_provided','evidence_submitted','under_review','verified','rejected','expired')",
            name="verification_status_valid",
        ),
        CheckConstraint(
            "(record_type = 'project' AND credential_identifier IS NULL AND role IS NULL) OR "
            "(record_type = 'experience' AND organization IS NOT NULL AND role IS NOT NULL "
            "AND credential_identifier IS NULL) OR "
            "(record_type = 'achievement' AND organization IS NOT NULL AND role IS NULL "
            "AND is_team IS NULL AND technologies = '[]'::jsonb)",
            name="record_type_fields_valid",
        ),
        Index(
            "ix_student_portfolio_profile_type",
            "student_profile_id",
            "record_type",
            "archived_at",
        ),
    )

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    record_type: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category_entry_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("master_data_entries.id", ondelete="RESTRICT"), nullable=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str | None] = mapped_column(String(160), nullable=True)
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_team: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    credential_identifier: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    technologies: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="student_provided"
    )
    evidence_reference_id: Mapped[UUID | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="student")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StudentConsent(UUIDPrimaryKeyMixin, Base):
    """Append-only consent grant/withdrawal history for DPDP governance."""

    __tablename__ = "student_consents"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('institution_sharing','recruiter_discovery','marketplace')",
            name="purpose_valid",
        ),
        CheckConstraint("status IN ('granted','withdrawn')", name="status_valid"),
        Index("ix_student_consents_profile_purpose", "student_profile_id", "purpose", "created_at"),
    )

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="student")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class StudentProfessionalLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Validated external professional profile link (GitHub, LinkedIn, portfolio)."""

    __tablename__ = "student_professional_links"
    __table_args__ = (UniqueConstraint("student_profile_id", "kind", name="uq_student_link_kind"),)

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)


class StudentSectionCompletion(UUIDPrimaryKeyMixin, Base):
    """Persisted per-section completeness snapshot computed from profile data."""

    __tablename__ = "student_section_completions"
    __table_args__ = (
        UniqueConstraint("student_profile_id", "section_key", name="uq_student_section_completion"),
    )

    student_profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    section_key: Mapped[str] = mapped_column(String(64), nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    missing_fields: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    config_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="platform")
    config_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
