"""Versioned Student Domain API routes under /api/v1/students."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_principal
from app.db.models.student_domain import (
    StudentAcademicRecord,
    StudentCareerPreferences,
    StudentConsent,
    StudentPortfolioRecord,
    StudentProfessionalLink,
    StudentSkill,
)
from app.db.models.students import StudentProfile
from app.db.session import get_db_session
from app.schemas.auth import MessageResponse
from app.schemas.student import (
    PaginatedResponse,
    PortfolioRecordTypeValue,
    StudentAcademicRecordCreateRequest,
    StudentAcademicRecordResponse,
    StudentAcademicRecordUpdateRequest,
    StudentAcademicSummaryUpdateRequest,
    StudentCareerPreferencesResponse,
    StudentCareerPreferencesUpdateRequest,
    StudentCompletenessResponse,
    StudentConsentActionRequest,
    StudentConsentResponse,
    StudentPersonalUpdateRequest,
    StudentPortfolioRecordCreateRequest,
    StudentPortfolioRecordResponse,
    StudentPortfolioRecordUpdateRequest,
    StudentProfessionalLinkResponse,
    StudentProfessionalLinkUpsertRequest,
    StudentProfileHistoryItem,
    StudentProfileResponse,
    StudentSkillCreateRequest,
    StudentSkillResponse,
    StudentSkillUpdateRequest,
    StudentVisibilityResponse,
    StudentVisibilityUpdateRequest,
)
from app.services.authorization import AuthenticatedPrincipal
from app.services.student_service import StudentService

router = APIRouter(prefix="/students", tags=["Student Domain"])


def get_student_service(request: Request) -> StudentService:
    svc: StudentService = request.app.state.student_service
    return svc


def _map_link(link: StudentProfessionalLink) -> StudentProfessionalLinkResponse:
    return StudentProfessionalLinkResponse(
        id=link.id, kind=link.kind, url=link.url, updated_at=link.updated_at
    )


def _map_career(prefs: StudentCareerPreferences) -> StudentCareerPreferencesResponse:
    return StudentCareerPreferencesResponse(
        id=prefs.id,
        student_profile_id=prefs.student_profile_id,
        preferred_roles=list(prefs.preferred_roles),
        preferred_industries=list(prefs.preferred_industries),
        preferred_locations=list(prefs.preferred_locations),
        employment_types=list(prefs.employment_types),
        internship_interested=prefs.internship_interested,
        full_time_interested=prefs.full_time_interested,
        higher_education_interested=prefs.higher_education_interested,
        objective=prefs.objective,
        available_from=prefs.available_from,
        updated_at=prefs.updated_at,
    )


def _map_academic(rec: StudentAcademicRecord) -> StudentAcademicRecordResponse:
    return StudentAcademicRecordResponse(
        id=rec.id,
        student_profile_id=rec.student_profile_id,
        tenant_id=rec.tenant_id,
        qualification=rec.qualification,
        institution_name=rec.institution_name,
        department_id=rec.department_id,
        specialization=rec.specialization,
        starts_on=rec.starts_on,
        ends_on=rec.ends_on,
        completion_status=rec.completion_status,
        score=rec.score,
        grading_scale=rec.grading_scale,
        academic_year=rec.academic_year,
        semester=rec.semester,
        verification_status=rec.verification_status,
        evidence_reference_id=rec.evidence_reference_id,
        source=rec.source,
        archived_at=rec.archived_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _map_skill(skill: StudentSkill, code: str, name: str) -> StudentSkillResponse:
    return StudentSkillResponse(
        id=skill.id,
        student_profile_id=skill.student_profile_id,
        skill_entry_id=skill.skill_entry_id,
        skill_code=code,
        skill_name=name,
        proficiency=skill.proficiency,
        experience_years=skill.experience_years,
        last_used_on=skill.last_used_on,
        state=skill.state,
        evidence_reference_id=skill.evidence_reference_id,
        verified_at=skill.verified_at,
        source=skill.source,
        archived_at=skill.archived_at,
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    )


def _map_portfolio(rec: StudentPortfolioRecord) -> StudentPortfolioRecordResponse:
    return StudentPortfolioRecordResponse(
        id=rec.id,
        student_profile_id=rec.student_profile_id,
        record_type=rec.record_type,
        title=rec.title,
        organization=rec.organization,
        category_entry_id=rec.category_entry_id,
        description=rec.description,
        role=rec.role,
        starts_on=rec.starts_on,
        ends_on=rec.ends_on,
        is_team=rec.is_team,
        credential_identifier=rec.credential_identifier,
        external_url=rec.external_url,
        technologies=list(rec.technologies),
        verification_status=rec.verification_status,
        evidence_reference_id=rec.evidence_reference_id,
        source=rec.source,
        archived_at=rec.archived_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _map_consent(c: StudentConsent) -> StudentConsentResponse:
    return StudentConsentResponse(
        id=c.id,
        student_profile_id=c.student_profile_id,
        purpose=c.purpose,
        status=c.status,
        actor_user_id=c.actor_user_id,
        policy_version=c.policy_version,
        source=c.source,
        created_at=c.created_at,
    )


def _map_profile(
    profile: StudentProfile,
    links: list[StudentProfessionalLink],
    career: StudentCareerPreferences | None,
    completeness: StudentCompletenessResponse,
) -> StudentProfileResponse:
    return StudentProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        student_type=profile.student_type,
        tenant_id=profile.tenant_id,
        department_id=profile.department_id,
        institutional_student_id=profile.institutional_student_id,
        graduation_year=profile.graduation_year,
        display_name=profile.display_name,
        legal_name=profile.legal_name,
        profile_photo_ref=profile.profile_photo_ref,
        bio=profile.bio,
        city=profile.city,
        state_or_region=profile.state_or_region,
        country_code=profile.country_code,
        preferred_language=profile.preferred_language,
        availability_status=profile.availability_status,
        placement_status=profile.placement_status,
        profile_visibility=profile.profile_visibility,
        is_minor=profile.is_minor,
        links=[_map_link(item) for item in links],
        career_preferences=_map_career(career) if career is not None else None,
        completeness=completeness,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


# ----------------------------------------------------------------------
# Own Student Profile & Sections (/me/*)
# ----------------------------------------------------------------------
@router.get("/me/profile", response_model=StudentProfileResponse, status_code=status.HTTP_200_OK)
async def get_my_profile(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentProfileResponse:
    ctx = await service.resolve_own_profile(session, principal)
    bundle = await service.get_full_profile(session, ctx.profile)
    return _map_profile(
        bundle["profile"], bundle["links"], bundle["career"], bundle["completeness"]
    )


@router.patch("/me/personal", response_model=StudentProfileResponse, status_code=status.HTTP_200_OK)
async def update_my_personal_info(
    payload: StudentPersonalUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentProfileResponse:
    ctx = await service.resolve_own_profile(session, principal)
    profile = await service.update_personal(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    bundle = await service.get_full_profile(session, profile)
    return _map_profile(
        bundle["profile"], bundle["links"], bundle["career"], bundle["completeness"]
    )


@router.patch(
    "/me/academic-summary",
    response_model=StudentProfileResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_academic_summary(
    payload: StudentAcademicSummaryUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentProfileResponse:
    ctx = await service.resolve_own_profile(session, principal)
    profile = await service.update_academic_summary(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    bundle = await service.get_full_profile(session, profile)
    return _map_profile(
        bundle["profile"], bundle["links"], bundle["career"], bundle["completeness"]
    )


@router.put(
    "/me/links",
    response_model=StudentProfessionalLinkResponse,
    status_code=status.HTTP_200_OK,
)
async def upsert_my_link(
    payload: StudentProfessionalLinkUpsertRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentProfessionalLinkResponse:
    ctx = await service.resolve_own_profile(session, principal)
    link = await service.upsert_professional_link(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_link(link)


@router.delete(
    "/me/links/{kind}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
async def delete_my_link(
    kind: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> MessageResponse:
    ctx = await service.resolve_own_profile(session, principal)
    await service.delete_professional_link(
        session, profile=ctx.profile, actor_user_id=principal.user_id, kind=kind
    )
    return MessageResponse(message="Professional link removed.")


@router.put(
    "/me/career-preferences",
    response_model=StudentCareerPreferencesResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_career_preferences(
    payload: StudentCareerPreferencesUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentCareerPreferencesResponse:
    ctx = await service.resolve_own_profile(session, principal)
    prefs = await service.upsert_career_preferences(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_career(prefs)


@router.get(
    "/me/completeness",
    response_model=StudentCompletenessResponse,
    status_code=status.HTTP_200_OK,
)
async def get_my_completeness(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentCompletenessResponse:
    ctx = await service.resolve_own_profile(session, principal)
    return await service.recompute_completeness(session, ctx.profile)


# ----------------------------------------------------------------------
# Academic Records
# ----------------------------------------------------------------------
@router.get(
    "/me/academics",
    response_model=PaginatedResponse[StudentAcademicRecordResponse],
    status_code=status.HTTP_200_OK,
)
async def list_my_academics(
    include_archived: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentAcademicRecordResponse]:
    ctx = await service.resolve_own_profile(session, principal)
    rows, total = await service.list_academic_records(
        session,
        profile_id=ctx.profile.id,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[_map_academic(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post(
    "/me/academics",
    response_model=StudentAcademicRecordResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_academic_record(
    payload: StudentAcademicRecordCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentAcademicRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.create_academic_record(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_academic(rec)


@router.patch(
    "/me/academics/{record_id}",
    response_model=StudentAcademicRecordResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_academic_record(
    record_id: UUID,
    payload: StudentAcademicRecordUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentAcademicRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.update_academic_record(
        session,
        profile=ctx.profile,
        actor_user_id=principal.user_id,
        record_id=record_id,
        data=payload,
    )
    return _map_academic(rec)


@router.post(
    "/me/academics/{record_id}/archive",
    response_model=StudentAcademicRecordResponse,
    status_code=status.HTTP_200_OK,
)
async def archive_my_academic_record(
    record_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentAcademicRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.archive_academic_record(
        session, profile=ctx.profile, actor_user_id=principal.user_id, record_id=record_id
    )
    return _map_academic(rec)


# ----------------------------------------------------------------------
# Dynamic Student Skills
# ----------------------------------------------------------------------
@router.get(
    "/me/skills",
    response_model=PaginatedResponse[StudentSkillResponse],
    status_code=status.HTTP_200_OK,
)
async def list_my_skills(
    include_archived: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentSkillResponse]:
    ctx = await service.resolve_own_profile(session, principal)
    rows, total = await service.list_skills(
        session,
        profile_id=ctx.profile.id,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[_map_skill(s, code, name) for s, code, name in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/me/skills",
    response_model=StudentSkillResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_my_skill(
    payload: StudentSkillCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentSkillResponse:
    ctx = await service.resolve_own_profile(session, principal)
    skill, code, name = await service.add_skill(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_skill(skill, code, name)


@router.patch(
    "/me/skills/{student_skill_id}",
    response_model=StudentSkillResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_skill(
    student_skill_id: UUID,
    payload: StudentSkillUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentSkillResponse:
    ctx = await service.resolve_own_profile(session, principal)
    skill, code, name = await service.update_skill(
        session,
        profile=ctx.profile,
        actor_user_id=principal.user_id,
        student_skill_id=student_skill_id,
        data=payload,
    )
    return _map_skill(skill, code, name)


@router.delete(
    "/me/skills/{student_skill_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
async def remove_my_skill(
    student_skill_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> MessageResponse:
    ctx = await service.resolve_own_profile(session, principal)
    await service.remove_or_archive_skill(
        session,
        profile=ctx.profile,
        actor_user_id=principal.user_id,
        student_skill_id=student_skill_id,
    )
    return MessageResponse(message="Skill removed from profile.")


# ----------------------------------------------------------------------
# Projects, Experience & Achievements
# ----------------------------------------------------------------------
@router.get(
    "/me/portfolio",
    response_model=PaginatedResponse[StudentPortfolioRecordResponse],
    status_code=status.HTTP_200_OK,
)
async def list_my_portfolio(
    record_type: PortfolioRecordTypeValue | None = Query(default=None),  # noqa: B008
    include_archived: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentPortfolioRecordResponse]:
    ctx = await service.resolve_own_profile(session, principal)
    rows, total = await service.list_portfolio_records(
        session,
        profile_id=ctx.profile.id,
        record_type=record_type,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[_map_portfolio(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post(
    "/me/portfolio",
    response_model=StudentPortfolioRecordResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_portfolio_record(
    payload: StudentPortfolioRecordCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentPortfolioRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.create_portfolio_record(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_portfolio(rec)


@router.patch(
    "/me/portfolio/{record_id}",
    response_model=StudentPortfolioRecordResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_portfolio_record(
    record_id: UUID,
    payload: StudentPortfolioRecordUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentPortfolioRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.update_portfolio_record(
        session,
        profile=ctx.profile,
        actor_user_id=principal.user_id,
        record_id=record_id,
        data=payload,
    )
    return _map_portfolio(rec)


@router.post(
    "/me/portfolio/{record_id}/archive",
    response_model=StudentPortfolioRecordResponse,
    status_code=status.HTTP_200_OK,
)
async def archive_my_portfolio_record(
    record_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentPortfolioRecordResponse:
    ctx = await service.resolve_own_profile(session, principal)
    rec = await service.archive_portfolio_record(
        session, profile=ctx.profile, actor_user_id=principal.user_id, record_id=record_id
    )
    return _map_portfolio(rec)


# ----------------------------------------------------------------------
# Visibility, DPDP Consent & Profile History
# ----------------------------------------------------------------------
@router.get(
    "/me/visibility",
    response_model=StudentVisibilityResponse,
    status_code=status.HTTP_200_OK,
)
async def get_my_visibility(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentVisibilityResponse:
    ctx = await service.resolve_own_profile(session, principal)
    active = await service.get_active_consents(session, ctx.profile.id)
    return StudentVisibilityResponse(
        student_profile_id=ctx.profile.id,
        student_type=ctx.profile.student_type,
        profile_visibility=ctx.profile.profile_visibility,
        active_consents=active,
    )


@router.put(
    "/me/visibility",
    response_model=StudentVisibilityResponse,
    status_code=status.HTTP_200_OK,
)
async def update_my_visibility(
    payload: StudentVisibilityUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentVisibilityResponse:
    ctx = await service.resolve_own_profile(session, principal)
    profile, active = await service.update_visibility(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return StudentVisibilityResponse(
        student_profile_id=profile.id,
        student_type=profile.student_type,
        profile_visibility=profile.profile_visibility,
        active_consents=active,
    )


@router.get(
    "/me/consents",
    response_model=PaginatedResponse[StudentConsentResponse],
    status_code=status.HTTP_200_OK,
)
async def list_my_consents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentConsentResponse]:
    ctx = await service.resolve_own_profile(session, principal)
    rows, total = await service.list_consents(
        session, profile_id=ctx.profile.id, limit=limit, offset=offset
    )
    return PaginatedResponse(
        items=[_map_consent(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post(
    "/me/consents",
    response_model=StudentConsentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_my_consent(
    payload: StudentConsentActionRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentConsentResponse:
    ctx = await service.resolve_own_profile(session, principal)
    consent = await service.record_consent_action(
        session, profile=ctx.profile, actor_user_id=principal.user_id, data=payload
    )
    return _map_consent(consent)


@router.get(
    "/me/history",
    response_model=PaginatedResponse[StudentProfileHistoryItem],
    status_code=status.HTTP_200_OK,
)
async def get_my_profile_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentProfileHistoryItem]:
    ctx = await service.resolve_own_profile(session, principal)
    rows, total = await service.list_profile_history(
        session, profile_id=ctx.profile.id, limit=limit, offset=offset
    )
    return PaginatedResponse(
        items=[
            StudentProfileHistoryItem(
                id=ev.id,
                action=ev.action,
                actor_user_id=ev.actor_user_id,
                occurred_at=ev.occurred_at,
                metadata=dict(ev.metadata_json),
            )
            for ev in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


# ----------------------------------------------------------------------
# Authorized Institutional / Platform Read Routes (/{student_id}/*)
# ----------------------------------------------------------------------
@router.get(
    "/{student_id}/profile",
    response_model=StudentProfileResponse,
    status_code=status.HTTP_200_OK,
)
async def get_authorized_student_profile(
    student_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentProfileResponse:
    ctx = await service.resolve_authorized_profile(session, principal, student_id)
    bundle = await service.get_full_profile(session, ctx.profile)
    return _map_profile(
        bundle["profile"], bundle["links"], bundle["career"], bundle["completeness"]
    )


@router.get(
    "/{student_id}/completeness",
    response_model=StudentCompletenessResponse,
    status_code=status.HTTP_200_OK,
)
async def get_authorized_student_completeness(
    student_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> StudentCompletenessResponse:
    ctx = await service.resolve_authorized_profile(session, principal, student_id)
    return await service.recompute_completeness(session, ctx.profile)


@router.get(
    "/{student_id}/history",
    response_model=PaginatedResponse[StudentProfileHistoryItem],
    status_code=status.HTTP_200_OK,
)
async def get_authorized_student_history(
    student_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: StudentService = Depends(get_student_service),  # noqa: B008
) -> PaginatedResponse[StudentProfileHistoryItem]:
    ctx = await service.resolve_authorized_profile(session, principal, student_id)
    rows, total = await service.list_profile_history(
        session, profile_id=ctx.profile.id, limit=limit, offset=offset
    )
    return PaginatedResponse(
        items=[
            StudentProfileHistoryItem(
                id=ev.id,
                action=ev.action,
                actor_user_id=ev.actor_user_id,
                occurred_at=ev.occurred_at,
                metadata=dict(ev.metadata_json),
            )
            for ev in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
