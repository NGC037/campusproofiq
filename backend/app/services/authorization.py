"""Centralized deny-by-default server-side authorization & RLS binding."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError
from app.db.models.enums import RoleCode, RoleScopeType
from app.db.tenant_context import set_platform_context, set_tenant_context, set_user_context


@dataclass(frozen=True, slots=True)
class ActiveRoleGrant:
    """Snapshot of a single active, non-revoked scoped role assignment."""

    role_code: RoleCode
    scope_type: RoleScopeType
    university_id: UUID | None = None
    tenant_id: UUID | None = None
    department_id: UUID | None = None
    company_ref_id: UUID | None = None
    membership_active: bool = True


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Authenticated caller identity loaded server-side from session & DB."""

    user_id: UUID
    session_id: UUID
    session_family_id: UUID
    email: str
    full_name: str
    account_status: str
    grants: tuple[ActiveRoleGrant, ...]

    def has_platform_role(
        self,
        allowed_roles: frozenset[RoleCode] = frozenset({RoleCode.PLATFORM_SUPPORT_ADMIN}),
    ) -> bool:
        return any(
            g.scope_type == RoleScopeType.PLATFORM and g.role_code in allowed_roles
            for g in self.grants
        )

    def has_tenant_role(
        self,
        tenant_id: UUID,
        *,
        allowed_roles: frozenset[RoleCode] | None = None,
        department_id: UUID | None = None,
    ) -> bool:
        """Return True only when an active matching scoped grant & membership exist."""
        for grant in self.grants:
            if not grant.membership_active:
                continue
            if allowed_roles is not None and grant.role_code not in allowed_roles:
                continue
            if (
                grant.scope_type == RoleScopeType.TENANT
                and grant.tenant_id == tenant_id
            ):
                return True
            if (
                grant.scope_type == RoleScopeType.DEPARTMENT
                and grant.tenant_id == tenant_id
                and (department_id is None or grant.department_id == department_id)
            ):
                return True
        return False

    def has_university_role(
        self,
        university_id: UUID,
        *,
        allowed_roles: frozenset[RoleCode] = frozenset({RoleCode.UNIVERSITY_ADMIN}),
    ) -> bool:
        return any(
            g.scope_type == RoleScopeType.UNIVERSITY
            and g.university_id == university_id
            and g.role_code in allowed_roles
            and g.membership_active
            for g in self.grants
        )

    def is_self(self, target_user_id: UUID) -> bool:
        return self.user_id == target_user_id

    def has_independent_self_role(self, role_code: RoleCode = RoleCode.STUDENT) -> bool:
        return any(
            g.scope_type == RoleScopeType.SELF and g.role_code == role_code
            for g in self.grants
        )

    def has_company_role(
        self,
        company_id: UUID,
        role_code: RoleCode = RoleCode.RECRUITER,
    ) -> bool:
        return any(
            g.scope_type == RoleScopeType.COMPANY
            and g.company_ref_id == company_id
            and g.role_code == role_code
            for g in self.grants
        )


def require_platform_access(
    principal: AuthenticatedPrincipal,
    *,
    allowed_roles: frozenset[RoleCode] = frozenset({RoleCode.PLATFORM_SUPPORT_ADMIN}),
) -> None:
    """Deny unless caller holds an explicit platform-scoped role."""
    if not principal.has_platform_role(allowed_roles):
        raise ForbiddenError("Platform-level authorization required.")


def require_tenant_access(
    principal: AuthenticatedPrincipal,
    tenant_id: UUID,
    *,
    allowed_roles: frozenset[RoleCode] | None = None,
    department_id: UUID | None = None,
) -> None:
    """Deny unless caller holds an active grant scoped to ``tenant_id``."""
    if not principal.has_tenant_role(
        tenant_id, allowed_roles=allowed_roles, department_id=department_id
    ):
        raise ForbiddenError("Access denied for this institutional tenant.")


def require_self_or_tenant_access(
    principal: AuthenticatedPrincipal,
    *,
    target_user_id: UUID,
    tenant_id: UUID | None = None,
    allowed_tenant_roles: frozenset[RoleCode] | None = None,
) -> None:
    """Allow self access or authorized institutional tenant access."""
    if principal.is_self(target_user_id):
        return
    if tenant_id is not None and principal.has_tenant_role(
        tenant_id, allowed_roles=allowed_tenant_roles
    ):
        return
    raise ForbiddenError("Access denied for this resource.")


def require_university_access(
    principal: AuthenticatedPrincipal,
    university_id: UUID,
) -> None:
    """Deny unless caller holds active university_admin grant for university."""
    if not principal.has_university_role(university_id):
        raise ForbiddenError("Access denied for this university scope.")


async def bind_authorized_rls_context(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    *,
    requested_tenant_id: UUID | None = None,
    require_platform: bool = False,
) -> None:
    """Establish transaction-local PostgreSQL RLS context AFTER authorization.

    Never accepts a client-supplied ``tenant_id`` without verifying an active
    membership and matching scoped role grant.
    """
    if require_platform:
        require_platform_access(principal)
        await set_platform_context(session, actor_user_id=principal.user_id)
        return

    if requested_tenant_id is not None:
        require_tenant_access(principal, requested_tenant_id)
        await set_tenant_context(session, requested_tenant_id)
        return

    await set_user_context(session, principal.user_id)
