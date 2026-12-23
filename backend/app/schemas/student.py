"""Pydantic v2 request and response schemas for the Phase 1.6 Student Domain."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2}$")
_SAFE_URL_SCHEMES = frozenset({"http", "https"})

ProfileVisibilityValue = Literal["private", "institution", "recruiter_discoverable"]
CompletionStatusValue = Literal["in_progress", "completed", "withdrawn"]
PortfolioRecordTypeValue = Literal["project", "experience", "achievement"]
ConsentPurposeValue = Literal["institution_sharing", "recruiter_discovery", "marketplace"]
ConsentActionStatusValue = Literal["granted", "withdrawn"]
AvailabilityValue = Literal[
    "actively_seeking", "open", "not_seeking", "placed", "not_specified"
]


def validate_safe_http_url(value: str | None) -> str | None:
    """Validate that a supplied URL uses http/https with a valid host."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 2048:
        raise ValueError("URL exceeds maximum length of 2048 characters.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _SAFE_URL_SCHEMES or not parsed.netloc:
        raise ValueError("URL must be a valid http:// or https:// address.")
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise ValueError("URL contains invalid control characters.")
    return cleaned


def _clean_text_list(items: list[str], *, max_items: int = 25, max_len: int = 120) -> list[str]:
    if len(items) > max_items:
        raise ValueError(f"List cannot exceed {max_items} entries.")
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in items:
        val = raw.strip()
        if not val:
            continue
        if len(val) > max_len:
            raise ValueError(f"Item exceeds maximum length of {max_len} characters.")
        key = val.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(val)
    return cleaned


class PaginatedResponse[T](BaseModel):
    """Standard paginated list envelope."""

    items: list[T]
    total: int
    limit: int
    offset: int


class StudentPersonalUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    legal_name: str | None = Field(default=None, min_length=1, max_length=255)
    profile_photo_ref: str | None = Field(default=None, max_length=512)
    bio: str | None = Field(default=None, max_length=2000)
    city: str | None = Field(default=None, max_length=120)
    state_or_region: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    preferred_language: str | None = Field(default=None, max_length=35)
    availability_status: AvailabilityValue | None = None
    expected_updated_at: datetime | None = None

    @field_validator("country_code", mode="before")
    @classmethod
    def _normalize_country(cls, v: object) -> object:
        if isinstance(v, str):
            norm = v.strip().upper()
            if not norm:
                return None
            if not _COUNTRY_CODE_RE.match(norm):
                raise ValueError("country_code must be a 2-letter ISO code (e.g. IN).")
            return norm
        return v

    @field_validator("profile_photo_ref")
    @classmethod
    def _validate_photo_ref(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if ".." in cleaned or "\\" in cleaned or any(c in cleaned for c in ("\r", "\n", "\x00")):
            raise ValueError("Invalid profile_photo_ref.")
        return cleaned


class StudentAcademicSummaryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graduation_year: int | None = Field(default=None, ge=1990, le=2100)
    expected_updated_at: datetime | None = None


class StudentProfessionalLinkUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=2, max_length=32)
    url: str = Field(min_length=8, max_length=2048)

    @field_validator("kind")
    @classmethod
    def _norm_kind(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        checked = validate_safe_http_url(v)
        if checked is None:
            raise ValueError("url is required.")
        return checked


class StudentProfessionalLinkResponse(BaseModel):
    id: UUID
    kind: str
    url: str
    updated_at: datetime


class StudentAcademicRecordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qualification: str = Field(min_length=1, max_length=200)
    institution_name: str = Field(min_length=1, max_length=255)
    department_id: UUID | None = None
    specialization: str | None = Field(default=None, max_length=200)
    starts_on: date | None = None
    ends_on: date | None = None
    completion_status: CompletionStatusValue = "in_progress"
    score: float | None = Field(default=None, ge=0.0, le=1000.0)
    grading_scale: str | None = Field(default=None, max_length=64)
    academic_year: int | None = Field(default=None, ge=1, le=10)
    semester: int | None = Field(default=None, ge=1, le=20)
    evidence_reference_id: UUID | None = None

    @model_validator(mode="after")
    def _validate_dates(self) -> StudentAcademicRecordCreateRequest:
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("ends_on cannot be earlier than starts_on.")
        return self


class StudentAcademicRecordUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qualification: str | None = Field(default=None, min_length=1, max_length=200)
    institution_name: str | None = Field(default=None, min_length=1, max_length=255)
    department_id: UUID | None = None
    specialization: str | None = Field(default=None, max_length=200)
    starts_on: date | None = None
    ends_on: date | None = None
    completion_status: CompletionStatusValue | None = None
    score: float | None = Field(default=None, ge=0.0, le=1000.0)
    grading_scale: str | None = Field(default=None, max_length=64)
    academic_year: int | None = Field(default=None, ge=1, le=10)
    semester: int | None = Field(default=None, ge=1, le=20)
    evidence_reference_id: UUID | None = None
    expected_updated_at: datetime | None = None


class StudentAcademicRecordResponse(BaseModel):
    id: UUID
    student_profile_id: UUID
    tenant_id: UUID | None
    qualification: str
    institution_name: str
    department_id: UUID | None
    specialization: str | None
    starts_on: date | None
    ends_on: date | None
    completion_status: str
    score: float | None
    grading_scale: str | None
    academic_year: int | None
    semester: int | None
    verification_status: str
    evidence_reference_id: UUID | None
    source: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class StudentCareerPreferencesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_roles: list[str] = Field(default_factory=list)
    preferred_industries: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    employment_types: list[str] = Field(default_factory=list)
    internship_interested: bool = False
    full_time_interested: bool = True
    higher_education_interested: bool = False
    objective: str | None = Field(default=None, max_length=2000)
    available_from: date | None = None

    @field_validator(
        "preferred_roles",
        "preferred_industries",
        "preferred_locations",
        "employment_types",
    )
    @classmethod
    def _clean_lists(cls, v: list[str]) -> list[str]:
        return _clean_text_list(v)


class StudentCareerPreferencesResponse(BaseModel):
    id: UUID
    student_profile_id: UUID
    preferred_roles: list[str]
    preferred_industries: list[str]
    preferred_locations: list[str]
    employment_types: list[str]
    internship_interested: bool
    full_time_interested: bool
    higher_education_interested: bool
    objective: str | None
    available_from: date | None
    updated_at: datetime


class StudentSkillCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_entry_id: UUID
    proficiency: int | None = Field(default=None, ge=1, le=5)
    experience_years: int | None = Field(default=None, ge=0, le=80)
    last_used_on: date | None = None


class StudentSkillUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proficiency: int | None = Field(default=None, ge=1, le=5)
    experience_years: int | None = Field(default=None, ge=0, le=80)
    last_used_on: date | None = None


class StudentSkillResponse(BaseModel):
    id: UUID
    student_profile_id: UUID
    skill_entry_id: UUID
    skill_code: str
    skill_name: str
    proficiency: int | None
    experience_years: int | None
    last_used_on: date | None
    state: str
    evidence_reference_id: UUID | None
    verified_at: datetime | None
    source: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class StudentPortfolioRecordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_type: PortfolioRecordTypeValue
    title: str = Field(min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=255)
    category_entry_id: UUID | None = None
    description: str | None = Field(default=None, max_length=4000)
    role: str | None = Field(default=None, max_length=160)
    starts_on: date | None = None
    ends_on: date | None = None
    is_team: bool | None = None
    credential_identifier: str | None = Field(default=None, max_length=120)
    external_url: str | None = Field(default=None, max_length=2048)
    technologies: list[str] = Field(default_factory=list)
    evidence_reference_id: UUID | None = None

    @field_validator("external_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return validate_safe_http_url(v)

    @field_validator("technologies")
    @classmethod
    def _clean_tech(cls, v: list[str]) -> list[str]:
        return _clean_text_list(v, max_items=30, max_len=64)

    @model_validator(mode="after")
    def _validate_dates(self) -> StudentPortfolioRecordCreateRequest:
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("ends_on cannot be earlier than starts_on.")
        if self.record_type == "project" and (
            self.credential_identifier is not None or self.role is not None
        ):
            raise ValueError("Projects cannot include credential or experience-only fields.")
        if self.record_type == "experience" and (not self.organization or not self.role):
            raise ValueError("Experience records require organization and role.")
        if self.record_type == "achievement" and (
            not self.organization
            or self.role is not None
            or self.is_team is not None
            or self.technologies
        ):
            raise ValueError("Achievements require an issuer and cannot include experience fields.")
        return self


class StudentPortfolioRecordUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=255)
    category_entry_id: UUID | None = None
    description: str | None = Field(default=None, max_length=4000)
    role: str | None = Field(default=None, max_length=160)
    starts_on: date | None = None
    ends_on: date | None = None
    is_team: bool | None = None
    credential_identifier: str | None = Field(default=None, max_length=120)
    external_url: str | None = Field(default=None, max_length=2048)
    technologies: list[str] | None = None
    evidence_reference_id: UUID | None = None
    expected_updated_at: datetime | None = None

    @field_validator("external_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return validate_safe_http_url(v)

    @field_validator("technologies")
    @classmethod
    def _clean_tech(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return _clean_text_list(v, max_items=30, max_len=64)

    @model_validator(mode="after")
    def _validate_dates(self) -> StudentPortfolioRecordUpdateRequest:
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("ends_on cannot be earlier than starts_on.")
        return self


class StudentPortfolioRecordResponse(BaseModel):
    id: UUID
    student_profile_id: UUID
    record_type: str
    title: str
    organization: str | None
    category_entry_id: UUID | None
    description: str | None
    role: str | None
    starts_on: date | None
    ends_on: date | None
    is_team: bool | None
    credential_identifier: str | None
    external_url: str | None
    technologies: list[str]
    verification_status: str
    evidence_reference_id: UUID | None
    source: str
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class StudentVisibilityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_visibility: ProfileVisibilityValue


class StudentVisibilityResponse(BaseModel):
    student_profile_id: UUID
    student_type: str
    profile_visibility: str
    active_consents: dict[str, str]


class StudentConsentActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: ConsentPurposeValue
    status: ConsentActionStatusValue
    reason: str | None = Field(default=None, max_length=500)


class StudentConsentResponse(BaseModel):
    id: UUID
    student_profile_id: UUID
    purpose: str
    status: str
    actor_user_id: UUID
    policy_version: str
    source: str
    created_at: datetime


class StudentSectionCompletenessItem(BaseModel):
    section_key: str
    weight: int
    completed: bool
    missing_fields: list[str]
    guidance: str | None = None


class StudentCompletenessResponse(BaseModel):
    student_profile_id: UUID
    student_type: str
    overall_percentage: int
    completed_sections: list[str]
    incomplete_sections: list[str]
    optional_sections: list[str]
    sections: list[StudentSectionCompletenessItem]
    config_scope: str
    config_version: int | None


class StudentProfileHistoryItem(BaseModel):
    id: UUID
    action: str
    actor_user_id: UUID | None
    occurred_at: datetime
    metadata: dict[str, Any]


class StudentProfileResponse(BaseModel):
    id: UUID
    user_id: UUID
    student_type: str
    tenant_id: UUID | None
    department_id: UUID | None
    institutional_student_id: str | None
    graduation_year: int | None
    display_name: str | None
    legal_name: str | None
    profile_photo_ref: str | None
    bio: str | None
    city: str | None
    state_or_region: str | None
    country_code: str | None
    preferred_language: str | None
    availability_status: str
    placement_status: str
    profile_visibility: str
    is_minor: bool
    links: list[StudentProfessionalLinkResponse]
    career_preferences: StudentCareerPreferencesResponse | None
    completeness: StudentCompletenessResponse
    created_at: datetime
    updated_at: datetime
