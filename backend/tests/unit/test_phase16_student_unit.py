"""Unit tests for Phase 1.6 Student Domain schemas, completeness, and concurrency."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.errors import ConflictError
from app.db.models.enums import StudentType
from app.db.models.student_domain import (
    StudentAcademicRecord,
    StudentCareerPreferences,
    StudentSkill,
)
from app.db.models.students import StudentProfile
from app.schemas.student import (
    StudentAcademicRecordCreateRequest,
    StudentCareerPreferencesUpdateRequest,
    StudentPersonalUpdateRequest,
    StudentPortfolioRecordCreateRequest,
    StudentProfessionalLinkUpsertRequest,
    StudentSkillCreateRequest,
    StudentSkillUpdateRequest,
    validate_safe_http_url,
)
from app.services.student_service import _check_concurrency, compute_completeness_snapshot


def test_personal_update_rejects_mass_assignment_and_traversal() -> None:
    with pytest.raises(ValidationError):
        StudentPersonalUpdateRequest(display_name="Asha", tenant_id=uuid4())  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        StudentPersonalUpdateRequest(profile_photo_ref="../secrets.png")
    req = StudentPersonalUpdateRequest(display_name="Asha P.", country_code="in")
    assert req.country_code == "IN"


@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "https://example.com/bad\nheader",
        "not-a-url",
    ],
)
def test_safe_http_url_rejects_unsafe_schemes(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_safe_http_url(bad_url)
    with pytest.raises(ValidationError):
        StudentProfessionalLinkUpsertRequest(kind="github", url=bad_url)


def test_academic_and_portfolio_date_order_and_verification_locked() -> None:
    with pytest.raises(ValidationError):
        StudentAcademicRecordCreateRequest(
            qualification="B.E.",
            institution_name="VPP",
            starts_on=date(2025, 6, 1),
            ends_on=date(2024, 6, 1),
        )
    with pytest.raises(ValidationError):
        StudentAcademicRecordCreateRequest(
            qualification="B.E.",
            institution_name="VPP",
            verification_status="verified",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        StudentPortfolioRecordCreateRequest(
            record_type="project",
            title="CampusProof",
            starts_on=date(2025, 5, 1),
            ends_on=date(2025, 1, 1),
        )


def test_skill_schemas_reject_self_verification() -> None:
    with pytest.raises(ValidationError):
        StudentSkillCreateRequest(
            skill_entry_id=uuid4(),
            state="verified",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        StudentSkillUpdateRequest(
            proficiency=5,
            state="verified",  # type: ignore[call-arg]
        )


def test_career_preferences_deduplicates_lists() -> None:
    prefs = StudentCareerPreferencesUpdateRequest(
        preferred_roles=["Backend Engineer", "backend engineer", "  Data Analyst  ", ""],
    )
    assert prefs.preferred_roles == ["Backend Engineer", "Data Analyst"]


def test_completeness_engine_respects_student_type_and_dynamic_config() -> None:
    cfg = {
        "sections": {
            "personal": {"weight": 20, "required": ["display_name", "city"]},
            "academic": {"weight": 30, "required": ["qualification", "graduation_year"]},
            "career": {"weight": 25, "required": ["preferred_roles"]},
            "skills": {"weight": 25, "required": ["claimed_skill"]},
        },
        "independent_overrides": {
            "academic": {"weight": 30, "required": ["qualification"]},
        },
    }
    ind_profile = StudentProfile(
        id=uuid4(),
        user_id=uuid4(),
        student_type=StudentType.INDEPENDENT.value,
        tenant_id=None,
        display_name="Rohan",
        city="Pune",
        graduation_year=None,
    )
    acad = [
        StudentAcademicRecord(
            id=uuid4(),
            student_profile_id=ind_profile.id,
            tenant_id=None,
            qualification="B.Sc. CS",
            institution_name="Autonomous Institute",
        )
    ]
    career = StudentCareerPreferences(
        id=uuid4(),
        student_profile_id=ind_profile.id,
        tenant_id=None,
        preferred_roles=["SDE"],
    )
    skills = [
        StudentSkill(
            id=uuid4(),
            student_profile_id=ind_profile.id,
            tenant_id=None,
            skill_entry_id=uuid4(),
            state="claimed",
        )
    ]
    # Independent student does NOT require graduation_year -> 100%
    snap_ind = compute_completeness_snapshot(
        profile=ind_profile,
        academic_records=acad,
        career_prefs=career,
        skills=skills,
        config_value=cfg,
        config_scope="platform",
        config_version=1,
    )
    assert snap_ind.overall_percentage == 100
    assert snap_ind.incomplete_sections == []

    # College-connected student with graduation_year=None is missing academic -> 70%
    col_profile = StudentProfile(
        id=uuid4(),
        user_id=uuid4(),
        student_type=StudentType.COLLEGE_CONNECTED.value,
        tenant_id=uuid4(),
        display_name="Rohan",
        city="Pune",
        graduation_year=None,
    )
    snap_col = compute_completeness_snapshot(
        profile=col_profile,
        academic_records=acad,
        career_prefs=career,
        skills=skills,
        config_value=cfg,
        config_scope="tenant",
        config_version=2,
    )
    assert snap_col.overall_percentage == 70
    assert snap_col.incomplete_sections == ["academic"]
    assert snap_col.config_scope == "tenant"


def test_optimistic_concurrency_check() -> None:
    now = datetime(2026, 12, 23, 10, 0, 0, tzinfo=UTC)
    _check_concurrency(now, now)
    with pytest.raises(ConflictError):
        _check_concurrency(now, now - timedelta(seconds=5))
