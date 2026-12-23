"""FastAPI authentication, authorization, and client-IP dependencies."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.db.models.enums import RoleCode
from app.db.session import get_db_session
from app.services.auth_service import AuthService
from app.services.authorization import (
    AuthenticatedPrincipal,
    require_platform_access,
    require_tenant_access,
)


def get_auth_service(request: Request) -> AuthService:
    """Resolve app-scoped ``AuthService`` from FastAPI state."""
    service: AuthService = request.app.state.auth_service
    return service


def get_client_ip(
    request: Request,
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> str:
    """Resolve client IP, trusting proxy headers ONLY from configured proxies."""
    peer_ip = request.client.host if request.client is not None else "unknown"
    if (
        settings.trust_proxy_headers
        and peer_ip in settings.trusted_proxy_ips
    ):
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        first_hop = forwarded_for.split(",", 1)[0].strip()
        if first_hop:
            return first_hop[:45]
    return peer_ip[:45]


def _extract_bearer_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise UnauthorizedError("Missing or invalid Authorization header.", code="MISSING_TOKEN")
    return parts[1].strip()


async def get_current_principal(
    request: Request,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
) -> AuthenticatedPrincipal:
    """Authenticate caller from opaque Bearer token and load active role grants."""
    raw_token = _extract_bearer_token(request)
    return await auth_service.authenticate_access_token(session, raw_token)


def require_platform_principal(
    allowed_roles: frozenset[RoleCode] = frozenset({RoleCode.PLATFORM_SUPPORT_ADMIN}),
) -> Callable[..., AuthenticatedPrincipal]:
    """Dependency factory enforcing explicit platform-scoped authorization."""

    def _checker(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    ) -> AuthenticatedPrincipal:
        require_platform_access(principal, allowed_roles=allowed_roles)
        return principal

    return _checker


def require_tenant_principal(
    allowed_roles: frozenset[RoleCode] | None = None,
) -> Callable[..., AuthenticatedPrincipal]:
    """Dependency factory validating path ``tenant_id`` against caller grants."""

    def _checker(
        tenant_id: UUID,
        principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    ) -> AuthenticatedPrincipal:
        require_tenant_access(principal, tenant_id, allowed_roles=allowed_roles)
        return principal

    return _checker
