"""Institutional provisioning, department administration, and bulk import service.

Enforces DEC-008 (no passwords in imports), DEC-023 (College Admin owns
account lifecycle & top-level institutional roles), DEC-024 (college-connected
student type), DEC-017/DEC-025 (atomic outbox emission), and encrypted
activation delivery material (zero plaintext tokens in DB/outbox/logs).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.auth import ActivationToken, UserSession
from app.db.models.enums import (
    AccountStatus,
    DepartmentStatus,
    MembershipStatus,
    RoleCode,
    RoleScopeType,
    StudentType,
)
from app.db.models.hierarchy import Department
from app.db.models.identity import InstitutionalMembership, RoleAssignment, User
from app.db.models.provisioning import (
    DeliverySecret,
    InstitutionalImportBatch,
    InstitutionalImportRow,
)
from app.db.models.students import StudentProfile
from app.db.tenant_context import set_platform_context, set_tenant_context
from app.services.audit_service import append_audit_event
from app.services.delivery_crypto import (
    encrypt_delivery_secret,
    is_delivery_encryption_configured,
)
from app.services.governance_service import effective_integer
from app.services.import_parser import ParsedImportRow, parse_import_file
from app.services.outbox_service import enqueue_outbox_event
from app.services.token_service import generate_opaque_token, hash_token

# Roles a College Admin may assign within their own institutional tenant (DEC-023).
COLLEGE_ASSIGNABLE_ROLES: frozenset[RoleCode] = frozenset(
    {
        RoleCode.COLLEGE_ADMIN,
        RoleCode.TP_OFFICER,
        RoleCode.DEPARTMENT_COORDINATOR,
        RoleCode.MENTOR,
        RoleCode.STUDENT,
    }
)

_FORBIDDEN_ROLE_CODES: frozenset[str] = frozenset(
    {
        RoleCode.PLATFORM_SUPPORT_ADMIN.value,
        RoleCode.UNIVERSITY_ADMIN.value,
        RoleCode.RECRUITER.value,
    }
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DEPT_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,63}$")

DeliveryStatus = Literal["queued", "unconfigured"]


@dataclass(frozen=True, slots=True)
class ProvisionUserInput:
    full_name: str
    email: str
    role_code: RoleCode
    department_code: str | None = None
    phone: str | None = None
    institutional_identifier: str | None = None
    graduation_year: int | None = None


@dataclass(frozen=True, slots=True)
class ProvisionedUserResult:
    user: User
    membership: InstitutionalMembership
    role_assignment: RoleAssignment
    student_profile: StudentProfile | None
    delivery_status: DeliveryStatus


@dataclass(frozen=True, slots=True)
class InstitutionalUserDetail:
    user: User
    membership: InstitutionalMembership
    department_code: str | None
    department_name: str | None
    roles: tuple[str, ...]
    student_profile: StudentProfile | None


def normalize_email(raw: str) -> str:
    cleaned = raw.strip().lower()
    if len(cleaned) > 320 or not _EMAIL_RE.match(cleaned):
        raise BadRequestError("Invalid email address format.", code="INVALID_EMAIL")
    return cleaned


def normalize_department_code(raw: str) -> str:
    cleaned = raw.strip().upper()
    if not _DEPT_CODE_RE.match(cleaned):
        raise BadRequestError(
            "Department code must be uppercase alphanumeric (may include '_' or '-').",
            code="INVALID_DEPARTMENT_CODE",
        )
    return cleaned


def _role_scope_for(role: RoleCode) -> RoleScopeType:
    if role == RoleCode.DEPARTMENT_COORDINATOR:
        return RoleScopeType.DEPARTMENT
    return RoleScopeType.TENANT


class InstitutionService:
    """Service layer for tenant departments, user lifecycle, and bulk imports."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    # ------------------------------------------------------------------
    # Internal helper: hashed token + encrypted delivery + outbox event
    # ------------------------------------------------------------------
    async def _create_activation_and_enqueue(
        self,
        session: AsyncSession,
        *,
        user: User,
        tenant_id: UUID,
        actor_user_id: UUID,
        idempotency_suffix: str,
        now: datetime,
    ) -> DeliveryStatus:
        # Invalidate previous unused activation tokens for this user.
        await session.execute(
            update(ActivationToken)
            .where(
                ActivationToken.user_id == user.id,
                ActivationToken.used_at.is_(None),
                ActivationToken.invalidated_at.is_(None),
            )
            .values(invalidated_at=now)
        )

        raw_token = generate_opaque_token()
        expires_at = now + timedelta(hours=self._settings.activation_token_ttl_hours)
        token_row = ActivationToken(
            id=uuid4(),
            user_id=user.id,
            tenant_id=tenant_id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
            created_by_user_id=actor_user_id,
        )
        session.add(token_row)
        await session.flush()

        await append_audit_event(
            session,
            action="auth.activation_token_issued",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={"activation_token_id": str(token_row.id)},
        )

        if not is_delivery_encryption_configured(self._settings):
            return "unconfigured"

        encrypted = encrypt_delivery_secret(
            self._settings,
            plaintext=raw_token,
            purpose="account_activation",
            user_id=user.id,
        )
        secret_row = DeliverySecret(
            id=uuid4(),
            tenant_id=tenant_id,
            user_id=user.id,
            activation_token_id=token_row.id,
            purpose="account_activation",
            key_version=encrypted.key_version,
            nonce_b64=encrypted.nonce_b64,
            ciphertext_b64=encrypted.ciphertext_b64,
            expires_at=expires_at,
        )
        session.add(secret_row)
        await session.flush()

        outbox_ev, _ = await enqueue_outbox_event(
            session,
            event_type="auth.activation_email.requested",
            aggregate_type="user",
            aggregate_id=str(user.id),
            idempotency_key=f"activation-email:{tenant_id}:{user.id}:{idempotency_suffix}",
            tenant_id=tenant_id,
            payload={
                "user_id": str(user.id),
                "tenant_id": str(tenant_id),
                "delivery_envelope_id": str(secret_row.id),
                "activation_record_id": str(token_row.id),
                "expires_at": expires_at.isoformat(),
            },
        )
        secret_row.outbox_event_id = outbox_ev.id
        await session.flush()
        return "queued"

    async def _revoke_all_user_sessions(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        reason: str,
        now: datetime,
    ) -> int:
        # Platform context required briefly because user_sessions RLS is user-scoped.
        await set_platform_context(session, actor_user_id=None)
        res = await session.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now, revocation_reason=reason, updated_at=now)
        )
        return int(getattr(res, "rowcount", 0) or 0)

    # ------------------------------------------------------------------
    # Departments
    # ------------------------------------------------------------------
    async def create_department(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        name: str,
        code: str,
    ) -> Department:
        norm_code = normalize_department_code(code)
        clean_name = name.strip()
        if not clean_name:
            raise BadRequestError("Department name is required.", code="INVALID_DEPARTMENT_NAME")

        dup = (
            await session.execute(
                select(Department.id).where(
                    Department.tenant_id == tenant_id, Department.code == norm_code
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("Department code already exists in this college.")

        dept = Department(
            id=uuid4(),
            tenant_id=tenant_id,
            name=clean_name,
            code=norm_code,
            status=DepartmentStatus.ACTIVE.value,
        )
        session.add(dept)
        await session.flush()
        await append_audit_event(
            session,
            action="institution.department_created",
            resource_type="department",
            resource_id=str(dept.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={"code": dept.code},
        )
        await enqueue_outbox_event(
            session,
            event_type="institution.department.changed",
            aggregate_type="department",
            aggregate_id=str(dept.id),
            idempotency_key=f"dept-created:{dept.id}",
            tenant_id=tenant_id,
            payload={"department_id": str(dept.id), "action": "created", "code": dept.code},
        )
        return dept

    async def list_departments(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        include_archived: bool = False,
    ) -> list[Department]:
        stmt = select(Department).where(Department.tenant_id == tenant_id)
        if not include_archived:
            stmt = stmt.where(Department.status != DepartmentStatus.ARCHIVED.value)
        stmt = stmt.order_by(Department.code.asc())
        return list((await session.execute(stmt)).scalars())

    async def get_department(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        department_id: UUID,
    ) -> Department:
        dept = (
            await session.execute(
                select(Department).where(
                    Department.tenant_id == tenant_id, Department.id == department_id
                )
            )
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Department not found.")
        return dept

    async def update_department(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        department_id: UUID,
        actor_user_id: UUID,
        name: str | None = None,
        code: str | None = None,
        status: str | None = None,
    ) -> Department:
        dept = await self.get_department(session, tenant_id=tenant_id, department_id=department_id)
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise BadRequestError("Department name cannot be blank.")
            dept.name = clean_name
        if code is not None:
            norm_code = normalize_department_code(code)
            if norm_code != dept.code:
                conflict = (
                    await session.execute(
                        select(Department.id).where(
                            Department.tenant_id == tenant_id,
                            Department.code == norm_code,
                            Department.id != department_id,
                        )
                    )
                ).scalar_one_or_none()
                if conflict is not None:
                    raise ConflictError("Department code already exists in this college.")
                dept.code = norm_code
        if status is not None:
            if status not in {s.value for s in DepartmentStatus}:
                raise BadRequestError("Invalid department status.")
            dept.status = status
        dept.updated_at = datetime.now(UTC)
        await session.flush()
        await append_audit_event(
            session,
            action="institution.department_updated",
            resource_type="department",
            resource_id=str(dept.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={"code": dept.code, "status": dept.status},
        )
        return dept

    async def archive_department(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        department_id: UUID,
        actor_user_id: UUID,
    ) -> Department:
        # Soft-archive only; never physically delete departments with dependent records.
        return await self.update_department(
            session,
            tenant_id=tenant_id,
            department_id=department_id,
            actor_user_id=actor_user_id,
            status=DepartmentStatus.ARCHIVED.value,
        )

    # ------------------------------------------------------------------
    # Individual Institutional Provisioning
    # ------------------------------------------------------------------
    async def provision_user(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        data: ProvisionUserInput,
        idempotency_suffix: str | None = None,
        now: datetime | None = None,
    ) -> ProvisionedUserResult:
        """Create a pending_activation institutional user, membership, role & activation."""
        current = now or datetime.now(UTC)
        clean_name = data.full_name.strip()
        if not clean_name:
            raise BadRequestError("Full name is required.", code="INVALID_FULL_NAME")
        email = normalize_email(data.email)

        if data.role_code not in COLLEGE_ASSIGNABLE_ROLES:
            raise ForbiddenError(
                f"Role '{data.role_code.value}' cannot be assigned within a college tenant.",
                code="ROLE_NOT_ALLOWED",
            )

        dept: Department | None = None
        if data.department_code is not None and data.department_code.strip():
            norm_dept = normalize_department_code(data.department_code)
            dept = (
                await session.execute(
                    select(Department).where(
                        Department.tenant_id == tenant_id,
                        Department.code == norm_dept,
                        Department.status == DepartmentStatus.ACTIVE.value,
                    )
                )
            ).scalar_one_or_none()
            if dept is None:
                raise BadRequestError(
                    f"Active department '{norm_dept}' not found in this college.",
                    code="DEPARTMENT_NOT_FOUND",
                )

        if data.role_code == RoleCode.DEPARTMENT_COORDINATOR and dept is None:
            raise BadRequestError(
                "Department coordinator role requires a valid department_code.",
                code="DEPARTMENT_REQUIRED",
            )

        if data.graduation_year is not None and not (1990 <= data.graduation_year <= 2100):
            raise BadRequestError("Graduation year must be between 1990 and 2100.")

        # Case-insensitive duplicate email check
        existing_user = (
            await session.execute(select(User.id).where(func.lower(User.email) == email))
        ).scalar_one_or_none()
        if existing_user is not None:
            raise ConflictError("An account with this email address already exists.")

        clean_ident = (
            data.institutional_identifier.strip() if data.institutional_identifier else None
        )
        if clean_ident:
            dup_ident = (
                await session.execute(
                    select(InstitutionalMembership.id).where(
                        InstitutionalMembership.tenant_id == tenant_id,
                        InstitutionalMembership.institutional_identifier == clean_ident,
                    )
                )
            ).scalar_one_or_none()
            if dup_ident is not None:
                raise ConflictError("Institutional identifier is already assigned in this college.")

        user = User(
            id=uuid4(),
            email=email,
            password_hash=None,  # DEC-008: never set password during provisioning
            full_name=clean_name,
            phone=data.phone.strip()[:32] if data.phone else None,
            account_status=AccountStatus.PENDING_ACTIVATION.value,
        )
        session.add(user)
        await session.flush()

        membership = InstitutionalMembership(
            id=uuid4(),
            user_id=user.id,
            tenant_id=tenant_id,
            department_id=dept.id if dept is not None else None,
            institutional_identifier=clean_ident,
            status=MembershipStatus.ACTIVE.value,
            joined_at=current,
        )
        session.add(membership)
        await session.flush()

        scope_type = _role_scope_for(data.role_code)
        role_assignment = RoleAssignment(
            id=uuid4(),
            user_id=user.id,
            role_code=data.role_code.value,
            scope_type=scope_type.value,
            tenant_id=tenant_id,
            department_id=(
                dept.id if scope_type == RoleScopeType.DEPARTMENT and dept is not None else None
            ),
            membership_id=membership.id,
            granted_by_user_id=actor_user_id,
            granted_at=current,
        )
        session.add(role_assignment)

        student_profile: StudentProfile | None = None
        if data.role_code == RoleCode.STUDENT:
            student_profile = StudentProfile(
                id=uuid4(),
                user_id=user.id,
                student_type=StudentType.COLLEGE_CONNECTED.value,
                tenant_id=tenant_id,
                department_id=dept.id if dept is not None else None,
                institutional_student_id=clean_ident,
                graduation_year=data.graduation_year,
            )
            session.add(student_profile)
        await session.flush()

        suffix = idempotency_suffix or str(uuid4())
        delivery_status = await self._create_activation_and_enqueue(
            session,
            user=user,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            idempotency_suffix=suffix,
            now=current,
        )

        await enqueue_outbox_event(
            session,
            event_type="institution.user.provisioned",
            aggregate_type="user",
            aggregate_id=str(user.id),
            idempotency_key=f"user-provisioned:{tenant_id}:{user.id}",
            tenant_id=tenant_id,
            payload={
                "user_id": str(user.id),
                "tenant_id": str(tenant_id),
                "role_code": data.role_code.value,
                "department_id": str(dept.id) if dept is not None else None,
                "delivery_status": delivery_status,
            },
        )
        await append_audit_event(
            session,
            action="institution.user_provisioned",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={
                "role_code": data.role_code.value,
                "department_code": dept.code if dept is not None else None,
                "delivery_status": delivery_status,
            },
        )
        return ProvisionedUserResult(
            user=user,
            membership=membership,
            role_assignment=role_assignment,
            student_profile=student_profile,
            delivery_status=delivery_status,
        )

    # ------------------------------------------------------------------
    # Institutional User Administration
    # ------------------------------------------------------------------
    async def list_users(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        search: str | None = None,
        status_filter: str | None = None,
        department_code: str | None = None,
        role_code: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[InstitutionalUserDetail], int]:
        stmt = (
            select(User, InstitutionalMembership)
            .join(InstitutionalMembership, InstitutionalMembership.user_id == User.id)
            .where(InstitutionalMembership.tenant_id == tenant_id)
        )
        if status_filter:
            stmt = stmt.where(User.account_status == status_filter)
        if search and search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.full_name.ilike(term),
                    User.email.ilike(term),
                    InstitutionalMembership.institutional_identifier.ilike(term),
                )
            )
        if department_code:
            norm_dept = normalize_department_code(department_code)
            dept_sub = select(Department.id).where(
                Department.tenant_id == tenant_id, Department.code == norm_dept
            )
            stmt = stmt.where(InstitutionalMembership.department_id.in_(dept_sub))
        if role_code:
            role_sub = select(RoleAssignment.user_id).where(
                RoleAssignment.tenant_id == tenant_id,
                RoleAssignment.role_code == role_code,
                RoleAssignment.revoked_at.is_(None),
            )
            stmt = stmt.where(User.id.in_(role_sub))

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await session.execute(count_stmt)).scalar_one())

        rows = (
            await session.execute(stmt.order_by(User.created_at.desc()).limit(limit).offset(offset))
        ).all()

        results: list[InstitutionalUserDetail] = []
        for user, membership in rows:
            results.append(await self._build_user_detail(session, tenant_id, user, membership))
        return results, total

    async def _build_user_detail(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        user: User,
        membership: InstitutionalMembership,
    ) -> InstitutionalUserDetail:
        dept: Department | None = None
        if membership.department_id is not None:
            dept = (
                await session.execute(
                    select(Department).where(
                        Department.tenant_id == tenant_id,
                        Department.id == membership.department_id,
                    )
                )
            ).scalar_one_or_none()
        roles = tuple(
            (
                await session.execute(
                    select(RoleAssignment.role_code).where(
                        RoleAssignment.user_id == user.id,
                        RoleAssignment.tenant_id == tenant_id,
                        RoleAssignment.revoked_at.is_(None),
                    )
                )
            ).scalars()
        )
        profile = (
            await session.execute(
                select(StudentProfile).where(
                    StudentProfile.user_id == user.id,
                    StudentProfile.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        return InstitutionalUserDetail(
            user=user,
            membership=membership,
            department_code=dept.code if dept is not None else None,
            department_name=dept.name if dept is not None else None,
            roles=roles,
            student_profile=profile,
        )

    async def _require_tenant_user_and_membership(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        target_user_id: UUID,
    ) -> tuple[User, InstitutionalMembership]:
        row = (
            await session.execute(
                select(User, InstitutionalMembership)
                .join(InstitutionalMembership, InstitutionalMembership.user_id == User.id)
                .where(
                    InstitutionalMembership.tenant_id == tenant_id,
                    User.id == target_user_id,
                )
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError("User not found in this college.")
        return row[0], row[1]

    async def _ensure_not_platform_admin(
        self,
        session: AsyncSession,
        *,
        target_user_id: UUID,
    ) -> None:
        # Guard: College Admin can never mutate platform administrators.
        # Check via a scoped query under platform context temporarily, then callers
        # restore tenant context via transaction-local helper when needed.
        has_platform = (
            await session.execute(
                select(RoleAssignment.id).where(
                    RoleAssignment.user_id == target_user_id,
                    RoleAssignment.role_code == RoleCode.PLATFORM_SUPPORT_ADMIN.value,
                    RoleAssignment.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if has_platform is not None:
            raise ForbiddenError("College administrators cannot modify platform administrators.")

    async def get_user_detail(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        target_user_id: UUID,
    ) -> InstitutionalUserDetail:
        user, membership = await self._require_tenant_user_and_membership(
            session, tenant_id=tenant_id, target_user_id=target_user_id
        )
        return await self._build_user_detail(session, tenant_id, user, membership)

    async def update_user(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        target_user_id: UUID,
        full_name: str | None = None,
        phone: str | None = None,
        department_code: str | None = None,
        graduation_year: int | None = None,
    ) -> InstitutionalUserDetail:
        user, membership = await self._require_tenant_user_and_membership(
            session, tenant_id=tenant_id, target_user_id=target_user_id
        )
        await self._ensure_not_platform_admin(session, target_user_id=target_user_id)

        if full_name is not None:
            clean = full_name.strip()
            if not clean:
                raise BadRequestError("Full name cannot be blank.")
            user.full_name = clean
        if phone is not None:
            user.phone = phone.strip()[:32] if phone.strip() else None

        if department_code is not None:
            norm_dept = normalize_department_code(department_code)
            dept = (
                await session.execute(
                    select(Department).where(
                        Department.tenant_id == tenant_id,
                        Department.code == norm_dept,
                        Department.status == DepartmentStatus.ACTIVE.value,
                    )
                )
            ).scalar_one_or_none()
            if dept is None:
                raise BadRequestError(f"Active department '{norm_dept}' not found.")
            membership.department_id = dept.id
            profile = (
                await session.execute(
                    select(StudentProfile).where(
                        StudentProfile.user_id == user.id,
                        StudentProfile.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if profile is not None:
                profile.department_id = dept.id

        if graduation_year is not None:
            if not (1990 <= graduation_year <= 2100):
                raise BadRequestError("Graduation year must be between 1990 and 2100.")
            profile = (
                await session.execute(
                    select(StudentProfile).where(
                        StudentProfile.user_id == user.id,
                        StudentProfile.tenant_id == tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if profile is not None:
                profile.graduation_year = graduation_year

        await session.flush()
        await append_audit_event(
            session,
            action="institution.user_updated",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
        )
        return await self._build_user_detail(session, tenant_id, user, membership)

    async def set_account_status(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        target_user_id: UUID,
        target_status: Literal["suspended", "active", "deactivated"],
        now: datetime | None = None,
    ) -> User:
        current = now or datetime.now(UTC)
        if target_user_id == actor_user_id and target_status in {"suspended", "deactivated"}:
            raise ForbiddenError("Administrators cannot suspend or deactivate their own account.")

        user, membership = await self._require_tenant_user_and_membership(
            session, tenant_id=tenant_id, target_user_id=target_user_id
        )
        await self._ensure_not_platform_admin(session, target_user_id=target_user_id)

        if (
            target_status == "active"
            and user.account_status == AccountStatus.PENDING_ACTIVATION.value
        ):
            raise BadRequestError("Pending accounts must be activated via their activation link.")

        prev_status = user.account_status
        user.account_status = target_status
        user.updated_at = current

        if target_status == "deactivated":
            membership.status = MembershipStatus.ENDED.value
            membership.ended_at = current
        elif target_status == "suspended":
            membership.status = MembershipStatus.SUSPENDED.value
        elif target_status == "active" and membership.status != MembershipStatus.ACTIVE.value:
            membership.status = MembershipStatus.ACTIVE.value
            membership.ended_at = None

        await session.flush()

        await append_audit_event(
            session,
            action=f"institution.user_{target_status}",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={"previous_status": prev_status, "new_status": target_status},
        )
        await enqueue_outbox_event(
            session,
            event_type=f"institution.user.{target_status}",
            aggregate_type="user",
            aggregate_id=str(user.id),
            idempotency_key=f"user-status:{tenant_id}:{user.id}:{target_status}:{uuid4().hex}",
            tenant_id=tenant_id,
            payload={"user_id": str(user.id), "status": target_status},
        )

        # Revoke all active sessions immediately on suspend/deactivate, then restore tenant RLS.
        if target_status in {"suspended", "deactivated"}:
            await self._revoke_all_user_sessions(
                session,
                user_id=user.id,
                reason=f"account_{target_status}",
                now=current,
            )
            await set_tenant_context(session, tenant_id)
        return user

    async def resend_activation(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        target_user_id: UUID,
        now: datetime | None = None,
    ) -> DeliveryStatus:
        current = now or datetime.now(UTC)
        user, _ = await self._require_tenant_user_and_membership(
            session, tenant_id=tenant_id, target_user_id=target_user_id
        )
        if user.account_status != AccountStatus.PENDING_ACTIVATION.value:
            raise BadRequestError("Activation links can only be resent for pending accounts.")

        return await self._create_activation_and_enqueue(
            session,
            user=user,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            idempotency_suffix=uuid4().hex,
            now=current,
        )

    # ------------------------------------------------------------------
    # Bulk CSV / XLSX Import (Preview + Idempotent Partial-Success Confirm)
    # ------------------------------------------------------------------
    def _validate_import_row(
        self,
        row: ParsedImportRow,
        *,
        valid_dept_codes: set[str],
        existing_emails: set[str],
        existing_idents: set[str],
        seen_emails: set[str],
        seen_idents: set[str],
    ) -> tuple[list[str], dict[str, str | int | None]]:
        errors: list[str] = []
        v = row.values

        if row.formula_rejected_columns:
            errors.append(
                f"Unsafe formula-like value rejected in: {', '.join(row.formula_rejected_columns)}"
            )

        full_name = v.get("full_name", "").strip()
        if not full_name:
            errors.append("full_name is required.")
        elif len(full_name) > 255:
            errors.append("full_name exceeds 255 characters.")

        email_raw = v.get("email", "").strip().lower()
        if not email_raw or not _EMAIL_RE.match(email_raw):
            errors.append("Invalid or missing email address.")
        elif email_raw in seen_emails:
            errors.append("Duplicate email within import file.")
        elif email_raw in existing_emails:
            errors.append("Account with this email already exists.")
        else:
            seen_emails.add(email_raw)

        role_raw = (v.get("role_code", "") or RoleCode.STUDENT.value).strip().lower()
        if role_raw in _FORBIDDEN_ROLE_CODES:
            errors.append(f"Role '{role_raw}' cannot be assigned via college import.")
        elif role_raw not in {r.value for r in COLLEGE_ASSIGNABLE_ROLES}:
            errors.append(f"Unknown or unsupported role_code '{role_raw}'.")

        acct_type = (
            (
                v.get("account_type", "")
                or ("college_connected" if role_raw == RoleCode.STUDENT.value else "staff")
            )
            .strip()
            .lower()
        )
        if acct_type not in {"college_connected", "staff"}:
            errors.append(
                f"Invalid account_type '{acct_type}' (allowed: college_connected, staff)."
            )
        elif role_raw == RoleCode.STUDENT.value and acct_type != "college_connected":
            errors.append("Student imports must use account_type 'college_connected'.")

        dept_raw = v.get("department_code", "").strip().upper() or None
        if dept_raw is not None:
            if not _DEPT_CODE_RE.match(dept_raw):
                errors.append(f"Invalid department_code '{dept_raw}'.")
            elif dept_raw not in valid_dept_codes:
                errors.append(f"Department '{dept_raw}' does not exist or is inactive.")
        elif role_raw == RoleCode.DEPARTMENT_COORDINATOR.value:
            errors.append("department_coordinator requires department_code.")

        ident_raw = v.get("institutional_identifier", "").strip() or None
        if ident_raw:
            if len(ident_raw) > 100:
                errors.append("institutional_identifier exceeds 100 characters.")
            elif ident_raw in seen_idents:
                errors.append("Duplicate institutional_identifier within import file.")
            elif ident_raw in existing_idents:
                errors.append("institutional_identifier already exists in this college.")
            else:
                seen_idents.add(ident_raw)

        grad_year: int | None = None
        grad_raw = v.get("graduation_year", "").strip()
        if grad_raw:
            try:
                grad_year = int(grad_raw)
                if not (1990 <= grad_year <= 2100):
                    errors.append("graduation_year must be between 1990 and 2100.")
            except ValueError:
                errors.append("graduation_year must be an integer.")

        phone_raw = v.get("phone", "").strip()[:32] or None

        return errors, {
            "full_name": full_name or None,
            "email_normalized": email_raw or None,
            "phone": phone_raw,
            "institutional_identifier": ident_raw,
            "department_code": dept_raw,
            "graduation_year": grad_year,
            "account_type": acct_type,
            "role_code": role_raw,
        }

    async def preview_import(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        filename: str | None,
        content: bytes,
        idempotency_key: str | None = None,
        now: datetime | None = None,
    ) -> InstitutionalImportBatch:
        """Parse and validate CSV/XLSX import file without creating any users."""
        current = now or datetime.now(UTC)
        # Effective configuration reads must honor the importing tenant's RLS scope.
        from app.db.tenant_context import set_tenant_context

        await set_tenant_context(session, tenant_id)
        max_file_bytes = await effective_integer(
            session,
            key="institution.import.max_file_bytes",
            fallback=self._settings.import_max_file_bytes,
        )
        max_rows = await effective_integer(
            session, key="institution.import.max_rows", fallback=self._settings.import_max_rows
        )
        max_uncompressed_bytes = await effective_integer(
            session,
            key="institution.import.max_uncompressed_bytes",
            fallback=self._settings.import_max_uncompressed_bytes,
        )
        preview_ttl_hours = await effective_integer(
            session,
            key="institution.import.preview_ttl_hours",
            fallback=self._settings.import_preview_ttl_hours,
        )
        parsed = parse_import_file(
            filename=filename,
            content=content,
            max_file_bytes=max_file_bytes,
            max_rows=max_rows,
            max_uncompressed_bytes=max_uncompressed_bytes,
        )
        checksum = hashlib.sha256(content).hexdigest()
        resolved_key = (
            f"import:{tenant_id}:{idempotency_key.strip()}"
            if idempotency_key and idempotency_key.strip()
            else f"import:{tenant_id}:{checksum}:{uuid4().hex[:8]}"
        )

        # Return existing batch if caller retries with identical idempotency key.
        existing_batch = (
            await session.execute(
                select(InstitutionalImportBatch).where(
                    InstitutionalImportBatch.tenant_id == tenant_id,
                    InstitutionalImportBatch.idempotency_key == resolved_key,
                )
            )
        ).scalar_one_or_none()
        if existing_batch is not None:
            return existing_batch

        valid_dept_codes = set(
            (
                await session.execute(
                    select(Department.code).where(
                        Department.tenant_id == tenant_id,
                        Department.status == DepartmentStatus.ACTIVE.value,
                    )
                )
            ).scalars()
        )
        all_emails = {
            r.values.get("email", "").strip().lower()
            for r in parsed.rows
            if r.values.get("email", "").strip()
        }
        all_idents = {
            r.values.get("institutional_identifier", "").strip()
            for r in parsed.rows
            if r.values.get("institutional_identifier", "").strip()
        }
        existing_emails = (
            set(
                (
                    await session.execute(
                        select(func.lower(User.email)).where(func.lower(User.email).in_(all_emails))
                    )
                ).scalars()
            )
            if all_emails
            else set()
        )
        existing_idents: set[str] = (
            {
                ident
                for ident in (
                    await session.execute(
                        select(InstitutionalMembership.institutional_identifier).where(
                            InstitutionalMembership.tenant_id == tenant_id,
                            InstitutionalMembership.institutional_identifier.in_(all_idents),
                        )
                    )
                ).scalars()
                if ident is not None
            }
            if all_idents
            else set()
        )

        batch = InstitutionalImportBatch(
            id=uuid4(),
            tenant_id=tenant_id,
            uploaded_by_user_id=actor_user_id,
            source_filename=parsed.sanitized_filename,
            file_format=parsed.file_format,
            file_checksum_sha256=checksum,
            idempotency_key=resolved_key,
            import_mode="partial_success",
            status="previewed",
            total_rows=len(parsed.rows),
            expires_at=current + timedelta(hours=preview_ttl_hours),
        )
        session.add(batch)
        await session.flush()

        seen_emails: set[str] = set()
        seen_idents: set[str] = set()
        valid_count = 0
        invalid_count = 0

        for parsed_row in parsed.rows:
            row_errors, cleaned = self._validate_import_row(
                parsed_row,
                valid_dept_codes=valid_dept_codes,
                existing_emails=existing_emails,
                existing_idents=existing_idents,
                seen_emails=seen_emails,
                seen_idents=seen_idents,
            )
            row_status = "invalid" if row_errors else "valid"
            if row_errors:
                invalid_count += 1
            else:
                valid_count += 1

            session.add(
                InstitutionalImportRow(
                    id=uuid4(),
                    batch_id=batch.id,
                    tenant_id=tenant_id,
                    row_number=parsed_row.row_number,
                    status=row_status,
                    email_normalized=str(cleaned["email_normalized"])
                    if cleaned["email_normalized"]
                    else None,
                    full_name=str(cleaned["full_name"]) if cleaned["full_name"] else None,
                    phone=str(cleaned["phone"]) if cleaned["phone"] else None,
                    institutional_identifier=str(cleaned["institutional_identifier"])
                    if cleaned["institutional_identifier"]
                    else None,
                    department_code=str(cleaned["department_code"])
                    if cleaned["department_code"]
                    else None,
                    graduation_year=int(cleaned["graduation_year"])
                    if cleaned["graduation_year"] is not None
                    else None,
                    account_type=str(cleaned["account_type"]) if cleaned["account_type"] else None,
                    role_code=str(cleaned["role_code"]) if cleaned["role_code"] else None,
                    validation_errors_json=row_errors,
                )
            )

        batch.valid_rows = valid_count
        batch.invalid_rows = invalid_count
        await session.flush()

        await append_audit_event(
            session,
            action="institution.import_previewed",
            resource_type="import_batch",
            resource_id=str(batch.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={
                "file_format": batch.file_format,
                "total_rows": batch.total_rows,
                "valid_rows": batch.valid_rows,
                "invalid_rows": batch.invalid_rows,
            },
        )
        return batch

    async def confirm_import(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        batch_id: UUID,
        now: datetime | None = None,
    ) -> InstitutionalImportBatch:
        """Execute a previewed batch using partial_success per-row savepoints."""
        current = now or datetime.now(UTC)
        batch = (
            await session.execute(
                select(InstitutionalImportBatch)
                .where(
                    InstitutionalImportBatch.tenant_id == tenant_id,
                    InstitutionalImportBatch.id == batch_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if batch is None:
            raise NotFoundError("Import batch not found.")

        # Idempotent repeat confirmation returns already-completed report cleanly.
        if batch.status in {"completed", "completed_with_errors"}:
            return batch
        if batch.status != "previewed":
            raise ConflictError(f"Import batch cannot be confirmed from status '{batch.status}'.")
        if batch.expires_at <= current:
            batch.status = "expired"
            await session.flush()
            raise BadRequestError("Import preview has expired. Please upload the file again.")

        batch.status = "processing"
        batch.confirmed_by_user_id = actor_user_id
        batch.confirmed_at = current
        await session.flush()

        rows = list(
            (
                await session.execute(
                    select(InstitutionalImportRow)
                    .where(
                        InstitutionalImportRow.batch_id == batch.id,
                        InstitutionalImportRow.tenant_id == tenant_id,
                    )
                    .order_by(InstitutionalImportRow.row_number.asc())
                )
            ).scalars()
        )

        created_count = 0
        failed_count = 0
        for row in rows:
            if row.status != "valid":
                continue
            sp = await session.begin_nested()
            try:
                assert row.full_name is not None and row.email_normalized is not None
                assert row.role_code is not None
                result = await self.provision_user(
                    session,
                    tenant_id=tenant_id,
                    actor_user_id=actor_user_id,
                    data=ProvisionUserInput(
                        full_name=row.full_name,
                        email=row.email_normalized,
                        role_code=RoleCode(row.role_code),
                        department_code=row.department_code,
                        phone=row.phone,
                        institutional_identifier=row.institutional_identifier,
                        graduation_year=row.graduation_year,
                    ),
                    idempotency_suffix=f"batch:{batch.id}:row:{row.row_number}",
                    now=current,
                )
                row.status = "created"
                row.created_user_id = result.user.id
                await sp.commit()
                created_count += 1
            except (ConflictError, BadRequestError, ForbiddenError, IntegrityError) as exc:
                await sp.rollback()
                row.status = "failed"
                row.execution_error = getattr(exc, "message", "Row conflict or constraint error.")
                failed_count += 1

        batch.created_rows = created_count
        batch.failed_rows = failed_count
        batch.completed_at = current
        batch.status = (
            "completed_with_errors" if (batch.invalid_rows > 0 or failed_count > 0) else "completed"
        )
        await session.flush()

        await append_audit_event(
            session,
            action="institution.import_confirmed",
            resource_type="import_batch",
            resource_id=str(batch.id),
            actor_user_id=actor_user_id,
            tenant_id=tenant_id,
            metadata={
                "created_rows": created_count,
                "failed_rows": failed_count,
                "invalid_rows": batch.invalid_rows,
                "status": batch.status,
            },
        )
        return batch

    async def list_import_batches(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        limit: int = 50,
    ) -> list[InstitutionalImportBatch]:
        return list(
            (
                await session.execute(
                    select(InstitutionalImportBatch)
                    .where(InstitutionalImportBatch.tenant_id == tenant_id)
                    .order_by(InstitutionalImportBatch.created_at.desc())
                    .limit(limit)
                )
            ).scalars()
        )

    async def get_import_batch_with_rows(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        batch_id: UUID,
    ) -> tuple[InstitutionalImportBatch, list[InstitutionalImportRow]]:
        batch = (
            await session.execute(
                select(InstitutionalImportBatch).where(
                    InstitutionalImportBatch.tenant_id == tenant_id,
                    InstitutionalImportBatch.id == batch_id,
                )
            )
        ).scalar_one_or_none()
        if batch is None:
            raise NotFoundError("Import batch not found.")
        rows = list(
            (
                await session.execute(
                    select(InstitutionalImportRow)
                    .where(
                        InstitutionalImportRow.batch_id == batch.id,
                        InstitutionalImportRow.tenant_id == tenant_id,
                    )
                    .order_by(InstitutionalImportRow.row_number.asc())
                )
            ).scalars()
        )
        return batch, rows
