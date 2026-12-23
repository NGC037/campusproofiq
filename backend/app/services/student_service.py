"""Student domain service: profile, academics, skills, portfolio, completeness & consent."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.audit import AuditEvent
from app.db.models.enums import RoleCode, RoleScopeType, StudentType
from app.db.models.governance import MasterDataCategory, MasterDataEntry
from app.db.models.hierarchy import College, Department
from app.db.models.student_domain import (
    StudentAcademicRecord,
    StudentCareerPreferences,
    StudentConsent,
    StudentPortfolioRecord,
    StudentProfessionalLink,
    StudentSectionCompletion,
    StudentSkill,
)
from app.db.models.students import StudentProfile
from app.db.tenant_context import set_department_context, set_tenant_context, set_user_context
from app.schemas.student import (
    StudentAcademicRecordCreateRequest,
    StudentAcademicRecordUpdateRequest,
    StudentAcademicSummaryUpdateRequest,
    StudentCareerPreferencesUpdateRequest,
    StudentCompletenessResponse,
    StudentConsentActionRequest,
    StudentPersonalUpdateRequest,
    StudentPortfolioRecordCreateRequest,
    StudentPortfolioRecordUpdateRequest,
    StudentProfessionalLinkUpsertRequest,
    StudentSectionCompletenessItem,
    StudentSkillCreateRequest,
    StudentSkillUpdateRequest,
    StudentVisibilityUpdateRequest,
)
from app.services.audit_service import append_audit_event
from app.services.authorization import AuthenticatedPrincipal
from app.services.governance_service import resolve_configuration

_INSTITUTIONAL_READ_ROLES = frozenset(
    {
        RoleCode.COLLEGE_ADMIN,
        RoleCode.TP_OFFICER,
        RoleCode.DEPARTMENT_COORDINATOR,
        RoleCode.MENTOR,
    }
)

_SECTION_GUIDANCE: dict[str, str] = {
    "personal": "Add your display name and city so your profile is identifiable.",
    "academic": "Add at least one academic record and your expected graduation year.",
    "career": "Select at least one preferred career role in career preferences.",
    "skills": "Claim at least one skill from the platform skill catalogue.",
}

_COMPLETENESS_FIELDS = frozenset({
    "display_name", "city", "bio", "graduation_year", "qualification",
    "preferred_roles", "claimed_skill",
})


@dataclass(frozen=True, slots=True)
class StudentAccessContext:
    profile: StudentProfile
    is_owner: bool


def _check_concurrency(current_updated_at: datetime, expected: datetime | None) -> None:
    if expected is None:
        return
    cur = current_updated_at.astimezone(UTC)
    exp = expected.astimezone(UTC)
    if cur != exp:
        raise ConflictError("Record was modified concurrently; reload and retry.")


async def _resolve_university_id(
    session: AsyncSession, tenant_id: UUID | None
) -> UUID | None:
    if tenant_id is None:
        return None
    return (
        await session.execute(select(College.university_id).where(College.id == tenant_id))
    ).scalar_one_or_none()


async def _resolve_student_scopes(
    session: AsyncSession, profile: StudentProfile
) -> dict[str, UUID | None]:
    university_id = await _resolve_university_id(session, profile.tenant_id)
    return {
        "department": profile.department_id,
        "tenant": profile.tenant_id,
        "university": university_id,
    }


def compute_completeness_snapshot(
    *,
    profile: StudentProfile,
    academic_records: list[StudentAcademicRecord],
    career_prefs: StudentCareerPreferences | None,
    skills: list[StudentSkill],
    config_value: dict[str, Any],
    config_scope: str,
    config_version: int | None,
) -> StudentCompletenessResponse:
    """Pure, explainable completeness computation driven by persisted config."""
    raw_sections: dict[str, Any] = dict(config_value.get("sections", {}))
    if profile.student_type == StudentType.INDEPENDENT.value:
        for sec_key, override in config_value.get("independent_overrides", {}).items():
            raw_sections[sec_key] = override

    active_academics = [r for r in academic_records if r.archived_at is None]
    active_skills = [s for s in skills if s.archived_at is None]

    def _has_field(field: str) -> bool:
        if field == "display_name":
            return bool(profile.display_name and profile.display_name.strip())
        if field == "city":
            return bool(profile.city and profile.city.strip())
        if field == "bio":
            return bool(profile.bio and profile.bio.strip())
        if field == "graduation_year":
            return profile.graduation_year is not None
        if field == "qualification":
            return len(active_academics) > 0
        if field == "preferred_roles":
            return bool(career_prefs and len(career_prefs.preferred_roles) > 0)
        if field == "claimed_skill":
            return len(active_skills) > 0
        return getattr(profile, field, None) is not None

    items: list[StudentSectionCompletenessItem] = []
    completed_sections: list[str] = []
    incomplete_sections: list[str] = []
    optional_sections: list[str] = []
    total_weight = 0
    earned_weight = 0

    for sec_key, spec in raw_sections.items():
        weight = int(spec.get("weight", 0))
        required = list(spec.get("required", []))
        unsupported = [field for field in required if field not in _COMPLETENESS_FIELDS]
        if unsupported:
            fields = ", ".join(unsupported)
            raise BadRequestError(
                f"Completeness configuration contains unsupported fields: {fields}.",
                code="INVALID_COMPLETENESS_CONFIGURATION",
            )
        missing = [f for f in required if not _has_field(f)]
        is_optional = weight == 0 and len(required) == 0
        if is_optional:
            optional_sections.append(sec_key)
        completed = len(missing) == 0
        if completed:
            completed_sections.append(sec_key)
            earned_weight += weight
        else:
            incomplete_sections.append(sec_key)
        total_weight += weight
        items.append(
            StudentSectionCompletenessItem(
                section_key=sec_key,
                weight=weight,
                completed=completed,
                missing_fields=missing,
                guidance=_SECTION_GUIDANCE.get(sec_key) if not completed else None,
            )
        )

    pct = round((earned_weight / total_weight) * 100) if total_weight > 0 else 100
    return StudentCompletenessResponse(
        student_profile_id=profile.id,
        student_type=profile.student_type,
        overall_percentage=pct,
        completed_sections=completed_sections,
        incomplete_sections=incomplete_sections,
        optional_sections=optional_sections,
        sections=items,
        config_scope=config_scope,
        config_version=config_version,
    )


class StudentService:
    """Authoritative service for student identity, profile, skills, and consent."""

    @staticmethod
    def _has_staff_grant_for_student(
        principal: AuthenticatedPrincipal, tenant_id: UUID, department_id: UUID | None
    ) -> bool:
        return any(
            g.membership_active
            and g.tenant_id == tenant_id
            and (
                (
                    g.scope_type == RoleScopeType.TENANT
                    and g.role_code in {RoleCode.COLLEGE_ADMIN, RoleCode.TP_OFFICER}
                )
                or (
                    g.scope_type == RoleScopeType.DEPARTMENT
                    and g.department_id is not None
                    and g.department_id == department_id
                    and g.role_code
                    in {RoleCode.DEPARTMENT_COORDINATOR, RoleCode.MENTOR}
                )
            )
            for g in principal.grants
        )

    async def resolve_own_profile(
        self, session: AsyncSession, principal: AuthenticatedPrincipal
    ) -> StudentAccessContext:
        """Bind user RLS context and load caller's own student profile."""
        tenant_ids = [
            g.tenant_id
            for g in principal.grants
            if g.membership_active
            and g.role_code == RoleCode.STUDENT
            and g.scope_type == RoleScopeType.TENANT
            and g.tenant_id is not None
        ]
        bound_tenant = tenant_ids[0] if len(tenant_ids) == 1 else None
        await set_user_context(session, principal.user_id, tenant_id=bound_tenant)
        profile = (
            await session.execute(
                select(StudentProfile).where(StudentProfile.user_id == principal.user_id)
            )
        ).scalar_one_or_none()
        if profile is None:
            raise NotFoundError("Student profile not found for this account.")
        if profile.tenant_id != bound_tenant:
            await set_user_context(session, principal.user_id, tenant_id=profile.tenant_id)
        return StudentAccessContext(profile=profile, is_owner=True)

    async def resolve_authorized_profile(
        self,
        session: AsyncSession,
        principal: AuthenticatedPrincipal,
        student_id: UUID,
    ) -> StudentAccessContext:
        """Authorize caller access to a target student profile without leaking existence."""
        # Fast-path: caller is a student accessing own profile
        await set_user_context(session, principal.user_id)
        own = (
            await session.execute(
                select(StudentProfile).where(
                    StudentProfile.id == student_id,
                    StudentProfile.user_id == principal.user_id,
                )
            )
        ).scalar_one_or_none()
        if own is not None:
            await set_user_context(session, principal.user_id, tenant_id=own.tenant_id)
            return StudentAccessContext(profile=own, is_owner=True)

        # Recruiters never get implicit unrestricted access to student profiles
        if principal.has_platform_role():
            raise ForbiddenError(
                "Platform support access requires an approved audited break-glass workflow."
            )

        # Institutional staff may only access college_connected students in their active tenant
        candidate_tenants = {
            g.tenant_id
            for g in principal.grants
            if g.membership_active
            and g.role_code in _INSTITUTIONAL_READ_ROLES
            and g.tenant_id is not None
        }
        for tenant_id in sorted(candidate_tenants, key=str):
            await set_tenant_context(session, tenant_id)
            prof = (
                await session.execute(
                    select(StudentProfile).where(
                        StudentProfile.id == student_id,
                        StudentProfile.student_type == StudentType.COLLEGE_CONNECTED.value,
                        StudentProfile.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if prof is not None:
                # Department-scoped grants must match the student's department
                permitted = self._has_staff_grant_for_student(
                    principal, tenant_id, prof.department_id
                )
                if permitted:
                    department_grant = next(
                        (
                            grant
                            for grant in principal.grants
                            if grant.membership_active
                            and grant.tenant_id == tenant_id
                            and grant.scope_type == RoleScopeType.DEPARTMENT
                            and grant.department_id == prof.department_id
                            and grant.role_code
                            in {RoleCode.DEPARTMENT_COORDINATOR, RoleCode.MENTOR}
                        ),
                        None,
                    )
                    if department_grant is not None and prof.department_id is not None:
                        await set_department_context(
                            session,
                            tenant_id=tenant_id,
                            department_id=prof.department_id,
                            actor_user_id=principal.user_id,
                        )
                    return StudentAccessContext(profile=prof, is_owner=False)
                raise ForbiddenError("Department scope does not permit viewing this student.")

        raise ForbiddenError("Access denied for this student profile.")

    async def _record_profile_audit(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        action: str,
        section: str,
        source: str = "student",
        extra: dict[str, Any] | None = None,
    ) -> None:
        meta: dict[str, Any] = {
            "student_user_id": str(profile.user_id),
            "section": section,
            "source": source,
        }
        if extra:
            reserved = set(meta)
            if reserved.intersection(extra):
                raise ValueError("Audit metadata cannot override protected identity fields.")
            meta.update(extra)
        await append_audit_event(
            session,
            action=action,
            resource_type="student_profile",
            resource_id=str(profile.id),
            actor_user_id=actor_user_id,
            tenant_id=profile.tenant_id,
            metadata=meta,
        )

    async def recompute_completeness(
        self, session: AsyncSession, profile: StudentProfile
    ) -> StudentCompletenessResponse:
        scopes = await _resolve_student_scopes(session, profile)
        config_value, config_scope, config_version = await resolve_configuration(
            session, key="student.profile.completeness", scopes=scopes
        )
        academics = list(
            (
                await session.execute(
                    select(StudentAcademicRecord).where(
                        StudentAcademicRecord.student_profile_id == profile.id
                    )
                )
            ).scalars()
        )
        career = (
            await session.execute(
                select(StudentCareerPreferences).where(
                    StudentCareerPreferences.student_profile_id == profile.id
                )
            )
        ).scalar_one_or_none()
        skills = list(
            (
                await session.execute(
                    select(StudentSkill).where(StudentSkill.student_profile_id == profile.id)
                )
            ).scalars()
        )
        result = compute_completeness_snapshot(
            profile=profile,
            academic_records=academics,
            career_prefs=career,
            skills=skills,
            config_value=config_value,
            config_scope=config_scope,
            config_version=config_version,
        )
        now = datetime.now(UTC)
        for sec in result.sections:
            stmt = (
                pg_insert(StudentSectionCompletion)
                .values(
                    id=uuid4(),
                    student_profile_id=profile.id,
                    tenant_id=profile.tenant_id,
                    section_key=sec.section_key,
                    completed=sec.completed,
                    missing_fields=sec.missing_fields,
                    config_scope=config_scope,
                    config_version=config_version,
                    updated_at=now,
                )
                .on_conflict_do_update(
                    index_elements=[
                        StudentSectionCompletion.student_profile_id,
                        StudentSectionCompletion.section_key,
                    ],
                    set_={
                        "completed": sec.completed,
                        "missing_fields": sec.missing_fields,
                        "config_scope": config_scope,
                        "config_version": config_version,
                        "updated_at": now,
                    },
                )
            )
            await session.execute(stmt)
        await session.flush()
        return result

    async def get_full_profile(
        self, session: AsyncSession, profile: StudentProfile
    ) -> dict[str, Any]:
        links = list(
            (
                await session.execute(
                    select(StudentProfessionalLink)
                    .where(StudentProfessionalLink.student_profile_id == profile.id)
                    .order_by(StudentProfessionalLink.kind)
                )
            ).scalars()
        )
        career = (
            await session.execute(
                select(StudentCareerPreferences).where(
                    StudentCareerPreferences.student_profile_id == profile.id
                )
            )
        ).scalar_one_or_none()
        completeness = await self.recompute_completeness(session, profile)
        return {
            "profile": profile,
            "links": links,
            "career": career,
            "completeness": completeness,
        }

    async def update_personal(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentPersonalUpdateRequest,
    ) -> StudentProfile:
        _check_concurrency(profile.updated_at, data.expected_updated_at)
        changed_fields: list[str] = []
        updates = data.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
        for field_name, val in updates.items():
            if getattr(profile, field_name) != val:
                setattr(profile, field_name, val)
                changed_fields.append(field_name)
        if changed_fields:
            profile.updated_at = datetime.now(UTC)
            await session.flush()
            await self._record_profile_audit(
                session,
                profile=profile,
                actor_user_id=actor_user_id,
                action="student_profile.personal_updated",
                section="personal",
                extra={"changed_fields": changed_fields},
            )
            await self.recompute_completeness(session, profile)
        return profile

    async def update_academic_summary(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentAcademicSummaryUpdateRequest,
    ) -> StudentProfile:
        _check_concurrency(profile.updated_at, data.expected_updated_at)
        updates = data.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
        changed: list[str] = []
        for k, v in updates.items():
            if getattr(profile, k) != v:
                setattr(profile, k, v)
                changed.append(k)
        if changed:
            profile.updated_at = datetime.now(UTC)
            await session.flush()
            await self._record_profile_audit(
                session,
                profile=profile,
                actor_user_id=actor_user_id,
                action="student_profile.academic_summary_updated",
                section="academic",
                extra={"changed_fields": changed},
            )
            await self.recompute_completeness(session, profile)
        return profile

    async def upsert_professional_link(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentProfessionalLinkUpsertRequest,
    ) -> StudentProfessionalLink:
        scopes = await _resolve_student_scopes(session, profile)
        allowed_kinds, _, _ = await resolve_configuration(
            session, key="student.profile.allowed_link_kinds", scopes=scopes
        )
        if data.kind not in set(allowed_kinds):
            raise BadRequestError(
                f"Link kind '{data.kind}' is not allowed.",
                code="INVALID_LINK_KIND",
            )
        existing = (
            await session.execute(
                select(StudentProfessionalLink).where(
                    StudentProfessionalLink.student_profile_id == profile.id,
                    StudentProfessionalLink.kind == data.kind,
                )
            )
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if existing is None:
            link = StudentProfessionalLink(
                id=uuid4(),
                student_profile_id=profile.id,
                tenant_id=profile.tenant_id,
                kind=data.kind,
                url=data.url,
            )
            session.add(link)
        else:
            existing.url = data.url
            existing.updated_at = now
            link = existing
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.link_upserted",
            section="personal",
            extra={"kind": data.kind},
        )
        return link

    async def delete_professional_link(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        kind: str,
    ) -> None:
        link = (
            await session.execute(
                select(StudentProfessionalLink).where(
                    StudentProfessionalLink.student_profile_id == profile.id,
                    StudentProfessionalLink.kind == kind.strip().lower(),
                )
            )
        ).scalar_one_or_none()
        if link is None:
            raise NotFoundError("Professional link not found.")
        await session.delete(link)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.link_deleted",
            section="personal",
            extra={"kind": kind},
        )

    async def upsert_career_preferences(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentCareerPreferencesUpdateRequest,
    ) -> StudentCareerPreferences:
        existing = (
            await session.execute(
                select(StudentCareerPreferences).where(
                    StudentCareerPreferences.student_profile_id == profile.id
                )
            )
        ).scalar_one_or_none()
        now = datetime.now(UTC)
        if existing is None:
            prefs = StudentCareerPreferences(
                id=uuid4(),
                student_profile_id=profile.id,
                tenant_id=profile.tenant_id,
                **data.model_dump(),
            )
            session.add(prefs)
        else:
            for k, v in data.model_dump().items():
                setattr(existing, k, v)
            existing.updated_at = now
            prefs = existing
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.career_preferences_updated",
            section="career",
        )
        await self.recompute_completeness(session, profile)
        return prefs

    # ------------------------------------------------------------------
    # Academic Records
    # ------------------------------------------------------------------
    async def list_academic_records(
        self,
        session: AsyncSession,
        *,
        profile_id: UUID,
        include_archived: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[StudentAcademicRecord], int]:
        base = select(StudentAcademicRecord).where(
            StudentAcademicRecord.student_profile_id == profile_id
        )
        if not include_archived:
            base = base.where(StudentAcademicRecord.archived_at.is_(None))
        total = int(
            (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    base.order_by(StudentAcademicRecord.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).scalars()
        )
        return rows, total

    async def create_academic_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentAcademicRecordCreateRequest,
    ) -> StudentAcademicRecord:
        self._reject_unbacked_evidence_reference(data.evidence_reference_id)
        if data.department_id is not None:
            if profile.tenant_id is None:
                raise BadRequestError("Independent students cannot reference a college department.")
            dept = (
                await session.execute(
                    select(Department.id).where(
                        Department.id == data.department_id,
                        Department.tenant_id == profile.tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if dept is None:
                raise BadRequestError("Department does not belong to student's college.")

        rec = StudentAcademicRecord(
            id=uuid4(),
            student_profile_id=profile.id,
            tenant_id=profile.tenant_id,
            qualification=data.qualification.strip(),
            institution_name=data.institution_name.strip(),
            department_id=data.department_id,
            specialization=data.specialization.strip() if data.specialization else None,
            starts_on=data.starts_on,
            ends_on=data.ends_on,
            completion_status=data.completion_status,
            score=data.score,
            grading_scale=data.grading_scale.strip() if data.grading_scale else None,
            academic_year=data.academic_year,
            semester=data.semester,
            verification_status="student_provided",
            evidence_reference_id=data.evidence_reference_id,
            source="student",
        )
        session.add(rec)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.academic_record_created",
            section="academic",
            extra={"record_id": str(rec.id)},
        )
        await self.recompute_completeness(session, profile)
        return rec

    async def update_academic_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        record_id: UUID,
        data: StudentAcademicRecordUpdateRequest,
    ) -> StudentAcademicRecord:
        rec = (
            await session.execute(
                select(StudentAcademicRecord).where(
                    StudentAcademicRecord.id == record_id,
                    StudentAcademicRecord.student_profile_id == profile.id,
                    StudentAcademicRecord.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if rec is None:
            raise NotFoundError("Academic record not found.")
        _check_concurrency(rec.updated_at, data.expected_updated_at)

        updates = data.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
        self._reject_unbacked_evidence_reference(updates.get("evidence_reference_id"))
        new_start = updates.get("starts_on", rec.starts_on)
        new_end = updates.get("ends_on", rec.ends_on)
        if new_start and new_end and new_end < new_start:
            raise BadRequestError("ends_on cannot be earlier than starts_on.")
        if "department_id" in updates and updates["department_id"] is not None:
            if profile.tenant_id is None:
                raise BadRequestError("Independent students cannot reference a college department.")
            dept = (
                await session.execute(
                    select(Department.id).where(
                        Department.id == updates["department_id"],
                        Department.tenant_id == profile.tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if dept is None:
                raise BadRequestError("Department does not belong to student's college.")

        for k, v in updates.items():
            setattr(rec, k, v)
        # Student edits reset verification back to student_provided if previously verified
        rec.verification_status = "student_provided"
        rec.updated_at = datetime.now(UTC)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.academic_record_updated",
            section="academic",
            extra={"record_id": str(rec.id)},
        )
        await self.recompute_completeness(session, profile)
        return rec

    async def archive_academic_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        record_id: UUID,
    ) -> StudentAcademicRecord:
        rec = (
            await session.execute(
                select(StudentAcademicRecord).where(
                    StudentAcademicRecord.id == record_id,
                    StudentAcademicRecord.student_profile_id == profile.id,
                    StudentAcademicRecord.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if rec is None:
            raise NotFoundError("Academic record not found.")
        now = datetime.now(UTC)
        rec.archived_at = now
        rec.updated_at = now
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.academic_record_archived",
            section="academic",
            extra={"record_id": str(rec.id)},
        )
        await self.recompute_completeness(session, profile)
        return rec

    # ------------------------------------------------------------------
    # Dynamic Student Skills
    # ------------------------------------------------------------------
    async def _require_master_data_entry(
        self,
        session: AsyncSession,
        *,
        entry_id: UUID,
        expected_category_code: str,
        tenant_id: UUID | None,
    ) -> MasterDataEntry:
        row = (
            await session.execute(
                select(MasterDataEntry, MasterDataCategory.code)
                .join(
                    MasterDataCategory,
                    MasterDataEntry.category_id == MasterDataCategory.id,
                )
                .where(
                    MasterDataEntry.id == entry_id,
                    MasterDataEntry.active.is_(True),
                    MasterDataCategory.code == expected_category_code,
                )
            )
        ).first()
        if row is None:
            raise BadRequestError(
                f"Active master-data entry not found in category '{expected_category_code}'."
            )
        entry: MasterDataEntry = row[0]
        if entry.scope_type == "tenant" and entry.scope_id != tenant_id:
            raise ForbiddenError("Cannot reference another tenant's master-data entry.")
        return entry

    @staticmethod
    def _reject_unbacked_evidence_reference(evidence_reference_id: UUID | None) -> None:
        if evidence_reference_id is not None:
            raise BadRequestError(
                "Evidence references are unavailable until the approved evidence service "
                "is connected.",
                code="EVIDENCE_REFERENCE_UNAVAILABLE",
            )

    async def list_skills(
        self,
        session: AsyncSession,
        *,
        profile_id: UUID,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[StudentSkill, str, str]], int]:
        base = (
            select(StudentSkill, MasterDataEntry.code, MasterDataEntry.display_name)
            .join(MasterDataEntry, StudentSkill.skill_entry_id == MasterDataEntry.id)
            .where(StudentSkill.student_profile_id == profile_id)
        )
        if not include_archived:
            base = base.where(StudentSkill.archived_at.is_(None))
        total = int(
            (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        )
        rows = [
            (r[0], str(r[1]), str(r[2]))
            for r in (
                await session.execute(
                    base.order_by(MasterDataEntry.display_name).limit(limit).offset(offset)
                )
            ).all()
        ]
        return rows, total

    async def add_skill(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentSkillCreateRequest,
    ) -> tuple[StudentSkill, str, str]:
        entry = await self._require_master_data_entry(
            session,
            entry_id=data.skill_entry_id,
            expected_category_code="skill",
            tenant_id=profile.tenant_id,
        )
        existing = (
            await session.execute(
                select(StudentSkill).where(
                    StudentSkill.student_profile_id == profile.id,
                    StudentSkill.skill_entry_id == entry.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.archived_at is None:
                raise ConflictError("Skill is already added to this profile.")
            existing.archived_at = None
            existing.proficiency = data.proficiency
            existing.experience_years = data.experience_years
            existing.last_used_on = data.last_used_on
            existing.state = "claimed"
            existing.updated_at = datetime.now(UTC)
            skill = existing
        else:
            skill = StudentSkill(
                id=uuid4(),
                student_profile_id=profile.id,
                tenant_id=profile.tenant_id,
                skill_entry_id=entry.id,
                proficiency=data.proficiency,
                experience_years=data.experience_years,
                last_used_on=data.last_used_on,
                state="claimed",
                source="student",
            )
            session.add(skill)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.skill_claimed",
            section="skills",
            extra={"skill_code": entry.code},
        )
        await self.recompute_completeness(session, profile)
        return skill, entry.code, entry.display_name

    async def update_skill(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        student_skill_id: UUID,
        data: StudentSkillUpdateRequest,
    ) -> tuple[StudentSkill, str, str]:
        row = (
            await session.execute(
                select(StudentSkill, MasterDataEntry.code, MasterDataEntry.display_name)
                .join(MasterDataEntry, StudentSkill.skill_entry_id == MasterDataEntry.id)
                .where(
                    StudentSkill.id == student_skill_id,
                    StudentSkill.student_profile_id == profile.id,
                    StudentSkill.archived_at.is_(None),
                )
            )
        ).first()
        if row is None:
            raise NotFoundError("Student skill not found.")
        skill: StudentSkill = row[0]
        for k, v in data.model_dump(exclude_unset=True).items():
            setattr(skill, k, v)
        skill.updated_at = datetime.now(UTC)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.skill_updated",
            section="skills",
            extra={"skill_code": str(row[1])},
        )
        await self.recompute_completeness(session, profile)
        return skill, str(row[1]), str(row[2])

    async def remove_or_archive_skill(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        student_skill_id: UUID,
    ) -> None:
        skill = (
            await session.execute(
                select(StudentSkill).where(
                    StudentSkill.id == student_skill_id,
                    StudentSkill.student_profile_id == profile.id,
                    StudentSkill.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if skill is None:
            raise NotFoundError("Student skill not found.")
        if skill.state == "claimed":
            await session.delete(skill)
        else:
            now = datetime.now(UTC)
            skill.archived_at = now
            skill.updated_at = now
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.skill_removed",
            section="skills",
            extra={"student_skill_id": str(student_skill_id)},
        )
        await self.recompute_completeness(session, profile)

    # ------------------------------------------------------------------
    # Projects, Experience & Achievements
    # ------------------------------------------------------------------
    async def list_portfolio_records(
        self,
        session: AsyncSession,
        *,
        profile_id: UUID,
        record_type: str | None = None,
        include_archived: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[StudentPortfolioRecord], int]:
        base = select(StudentPortfolioRecord).where(
            StudentPortfolioRecord.student_profile_id == profile_id
        )
        if record_type is not None:
            base = base.where(StudentPortfolioRecord.record_type == record_type)
        if not include_archived:
            base = base.where(StudentPortfolioRecord.archived_at.is_(None))
        total = int(
            (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    base.order_by(StudentPortfolioRecord.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).scalars()
        )
        return rows, total

    async def create_portfolio_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentPortfolioRecordCreateRequest,
    ) -> StudentPortfolioRecord:
        self._reject_unbacked_evidence_reference(data.evidence_reference_id)
        self._validate_portfolio_values(
            record_type=data.record_type,
            organization=data.organization,
            role=data.role,
            is_team=data.is_team,
            credential_identifier=data.credential_identifier,
            technologies=data.technologies,
        )
        if data.category_entry_id is not None:
            cat_map = {
                "experience": "experience_type",
                "achievement": "achievement_category",
            }
            expected_cat = cat_map.get(data.record_type, "experience_type")
            await self._require_master_data_entry(
                session,
                entry_id=data.category_entry_id,
                expected_category_code=expected_cat,
                tenant_id=profile.tenant_id,
            )

        rec = StudentPortfolioRecord(
            id=uuid4(),
            student_profile_id=profile.id,
            tenant_id=profile.tenant_id,
            record_type=data.record_type,
            title=data.title.strip(),
            organization=data.organization.strip() if data.organization else None,
            category_entry_id=data.category_entry_id,
            description=data.description.strip() if data.description else None,
            role=data.role.strip() if data.role else None,
            starts_on=data.starts_on,
            ends_on=data.ends_on,
            is_team=data.is_team,
            credential_identifier=(
                data.credential_identifier.strip() if data.credential_identifier else None
            ),
            external_url=data.external_url,
            technologies=data.technologies,
            verification_status="student_provided",
            evidence_reference_id=data.evidence_reference_id,
            source="student",
        )
        session.add(rec)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action=f"student_profile.{data.record_type}_created",
            section="portfolio",
            extra={"record_id": str(rec.id)},
        )
        return rec

    async def update_portfolio_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        record_id: UUID,
        data: StudentPortfolioRecordUpdateRequest,
    ) -> StudentPortfolioRecord:
        rec = (
            await session.execute(
                select(StudentPortfolioRecord).where(
                    StudentPortfolioRecord.id == record_id,
                    StudentPortfolioRecord.student_profile_id == profile.id,
                    StudentPortfolioRecord.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if rec is None:
            raise NotFoundError("Portfolio record not found.")
        _check_concurrency(rec.updated_at, data.expected_updated_at)
        updates = data.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
        self._reject_unbacked_evidence_reference(updates.get("evidence_reference_id"))
        new_start = updates.get("starts_on", rec.starts_on)
        new_end = updates.get("ends_on", rec.ends_on)
        if new_start and new_end and new_end < new_start:
            raise BadRequestError("ends_on cannot be earlier than starts_on.")
        candidate: dict[str, Any] = {
            "record_type": rec.record_type,
            "organization": rec.organization,
            "role": rec.role,
            "is_team": rec.is_team,
            "credential_identifier": rec.credential_identifier,
            "technologies": rec.technologies,
        }
        candidate.update(updates)
        self._validate_portfolio_values(**candidate)
        for k, v in updates.items():
            setattr(rec, k, v)
        rec.verification_status = "student_provided"
        rec.updated_at = datetime.now(UTC)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action=f"student_profile.{rec.record_type}_updated",
            section="portfolio",
            extra={"record_id": str(rec.id)},
        )
        return rec

    @staticmethod
    def _validate_portfolio_values(
        *,
        record_type: str,
        organization: str | None,
        role: str | None,
        is_team: bool | None,
        credential_identifier: str | None,
        technologies: list[str],
    ) -> None:
        if record_type == "project" and (credential_identifier is not None or role is not None):
            raise BadRequestError(
                "Project records cannot include credential or experience-only fields."
            )
        if record_type == "experience" and (
            not organization or not role or is_team is not None or credential_identifier is not None
        ):
            raise BadRequestError(
                "Experience records require organization and role and cannot include "
                "credential fields."
            )
        if record_type == "achievement" and (
            not organization or role is not None or is_team is not None or technologies
        ):
            raise BadRequestError(
                "Achievement records require an issuer and cannot include experience "
                "or project fields."
            )

    async def archive_portfolio_record(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        record_id: UUID,
    ) -> StudentPortfolioRecord:
        rec = (
            await session.execute(
                select(StudentPortfolioRecord).where(
                    StudentPortfolioRecord.id == record_id,
                    StudentPortfolioRecord.student_profile_id == profile.id,
                    StudentPortfolioRecord.archived_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if rec is None:
            raise NotFoundError("Portfolio record not found.")
        now = datetime.now(UTC)
        rec.archived_at = now
        rec.updated_at = now
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action=f"student_profile.{rec.record_type}_archived",
            section="portfolio",
            extra={"record_id": str(rec.id)},
        )
        return rec

    # ------------------------------------------------------------------
    # Visibility & DPDP Consent
    # ------------------------------------------------------------------
    async def get_active_consents(
        self, session: AsyncSession, profile_id: UUID
    ) -> dict[str, str]:
        rows = list(
            (
                await session.execute(
                    select(StudentConsent)
                    .where(StudentConsent.student_profile_id == profile_id)
                    .order_by(StudentConsent.created_at.asc(), StudentConsent.id.asc())
                )
            ).scalars()
        )
        latest: dict[str, str] = {}
        for r in rows:
            latest[r.purpose] = r.status
        return latest

    async def update_visibility(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentVisibilityUpdateRequest,
    ) -> tuple[StudentProfile, dict[str, str]]:
        target = data.profile_visibility
        if (
            profile.student_type == StudentType.INDEPENDENT.value
            and target == "institution"
        ):
            raise BadRequestError(
                "Independent students cannot set visibility to 'institution'."
            )
        active = await self.get_active_consents(session, profile.id)
        if target == "recruiter_discoverable":
            if profile.is_minor:
                raise ForbiddenError(
                    "Minor accounts cannot enable recruiter discovery without guardian workflow."
                )
            if active.get("recruiter_discovery") != "granted":
                raise BadRequestError(
                    "Grant 'recruiter_discovery' consent before enabling recruiter visibility.",
                    code="CONSENT_REQUIRED",
                )
        if target == "institution" and active.get("institution_sharing") != "granted":
            raise BadRequestError(
                "Grant 'institution_sharing' consent before enabling institution visibility.",
                code="CONSENT_REQUIRED",
            )
        profile.profile_visibility = target
        profile.updated_at = datetime.now(UTC)
        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action="student_profile.visibility_updated",
            section="visibility",
            extra={"profile_visibility": target},
        )
        return profile, active

    async def record_consent_action(
        self,
        session: AsyncSession,
        *,
        profile: StudentProfile,
        actor_user_id: UUID,
        data: StudentConsentActionRequest,
    ) -> StudentConsent:
        if (
            profile.student_type == StudentType.INDEPENDENT.value
            and data.purpose == "institution_sharing"
        ):
            raise BadRequestError(
                "Independent students do not participate in institutional sharing."
            )
        if profile.is_minor and data.status == "granted" and data.purpose in {
            "institution_sharing",
            "recruiter_discovery",
            "marketplace",
        }:
            raise ForbiddenError(
                "Minor accounts cannot grant external discovery consent."
            )

        # Serialize consent transitions per profile and prevent redundant grants/withdrawals.
        await session.execute(
            select(StudentProfile.id).where(StudentProfile.id == profile.id).with_for_update()
        )
        latest = await self.get_active_consents(session, profile.id)
        if latest.get(data.purpose) == data.status:
            raise ConflictError("Consent already has this status.")

        scopes = await _resolve_student_scopes(session, profile)
        policy_version, _, _ = await resolve_configuration(
            session, key="student.consent.policy_version", scopes=scopes
        )

        consent = StudentConsent(
            id=uuid4(),
            student_profile_id=profile.id,
            tenant_id=profile.tenant_id,
            purpose=data.purpose,
            status=data.status,
            actor_user_id=actor_user_id,
            policy_version=str(policy_version),
            source="student",
        )
        session.add(consent)

        # Immediate enforcement: withdrawing consent revokes dependent visibility.
        if data.status == "withdrawn" and (
            (
                data.purpose == "recruiter_discovery"
                and profile.profile_visibility == "recruiter_discoverable"
            )
            or (
                data.purpose == "institution_sharing"
                and profile.profile_visibility == "institution"
            )
        ):
            profile.profile_visibility = "private"
            profile.updated_at = datetime.now(UTC)

        await session.flush()
        await self._record_profile_audit(
            session,
            profile=profile,
            actor_user_id=actor_user_id,
            action=f"student_profile.consent_{data.status}",
            section="consent",
            extra={"purpose": data.purpose, "policy_version": str(policy_version)},
        )
        return consent

    async def list_consents(
        self,
        session: AsyncSession,
        *,
        profile_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[StudentConsent], int]:
        base = select(StudentConsent).where(StudentConsent.student_profile_id == profile_id)
        total = int(
            (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    base.order_by(StudentConsent.created_at.desc()).limit(limit).offset(offset)
                )
            ).scalars()
        )
        return rows, total

    async def list_profile_history(
        self,
        session: AsyncSession,
        *,
        profile_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AuditEvent], int]:
        base = select(AuditEvent).where(
            AuditEvent.resource_type == "student_profile",
            AuditEvent.resource_id == str(profile_id),
        )
        total = int(
            (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    base.order_by(AuditEvent.occurred_at.desc()).limit(limit).offset(offset)
                )
            ).scalars()
        )
        return rows, total
