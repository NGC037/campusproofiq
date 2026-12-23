"""Versioned authentication & session management endpoints (/api/v1/auth).

Open public ``POST /register`` is intentionally omitted in Phase 1.3 because
the approved institutional model provisions accounts via College Admin / T&P
workflows and activates them using single-use expiring tokens (``/activate``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import (
    get_auth_service,
    get_client_ip,
    get_current_principal,
)
from app.core.config import Settings, get_settings
from app.core.errors import BadRequestError, RateLimitedError, UnauthorizedError
from app.db.session import get_db_session
from app.schemas.auth import (
    ActivateAccountRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    MessageResponse,
    ResetPasswordRequest,
    RoleGrantResponse,
    SessionItemResponse,
    TokenResponse,
    UserResponse,
)
from app.services.auth_service import AuthService, IssuedSessionTokens
from app.services.authorization import AuthenticatedPrincipal
from app.services.rate_limit_service import enforce_rate_limit

router = APIRouter(prefix="/auth", tags=["Authentication"])

_COOKIE_PATH = "/api/v1/auth"
_GENERIC_RESET_MESSAGE = (
    "If an active account matches that email address, password reset instructions have been sent."
)


def _set_refresh_cookie(
    response: Response,
    tokens: IssuedSessionTokens,
    settings: Settings,
) -> None:
    max_age = settings.refresh_token_ttl_days * 86400
    response.set_cookie(
        key=settings.auth_refresh_cookie_name,
        value=tokens.refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.auth_refresh_cookie_name,
        path=_COOKIE_PATH,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
    )


def _build_token_response(
    *,
    user_id: UUID,
    email: str,
    full_name: str,
    account_status: str,
    tokens: IssuedSessionTokens,
) -> TokenResponse:
    now = datetime.now(UTC)
    expires_in = max(1, int((tokens.access_expires_at - now).total_seconds()))
    return TokenResponse(
        access_token=tokens.access_token,
        token_type="bearer",  # noqa: S106
        expires_in=expires_in,
        user=UserResponse(
            id=user_id,
            email=email,
            full_name=full_name,
            account_status=account_status,
        ),
    )


@router.post("/activate", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def activate_account(
    payload: ActivateAccountRequest,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    client_ip: str = Depends(get_client_ip),  # noqa: B008
) -> MessageResponse:
    try:
        await enforce_rate_limit(
            session,
            namespace="activate:ip",
            identifier=client_ip,
            max_attempts=settings.rate_limit_activate_max,
            window_seconds=settings.rate_limit_activate_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        await auth_service.activate_account(
            session,
            raw_token=payload.token,
            new_password=payload.password,
        )
    except (BadRequestError, RateLimitedError):
        await session.commit()
        raise
    return MessageResponse(message="Account activated successfully. You may now sign in.")


@router.post("/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    client_ip: str = Depends(get_client_ip),  # noqa: B008
) -> TokenResponse:
    try:
        await enforce_rate_limit(
            session,
            namespace="login:ip",
            identifier=client_ip,
            max_attempts=settings.rate_limit_login_max,
            window_seconds=settings.rate_limit_login_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        await enforce_rate_limit(
            session,
            namespace="login:acct",
            identifier=payload.email,
            max_attempts=settings.rate_limit_login_max,
            window_seconds=settings.rate_limit_login_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        user, tokens = await auth_service.login(
            session,
            email=payload.email,
            password=payload.password,
            ip_address=client_ip,
            user_agent=request.headers.get("User-Agent"),
        )
    except (UnauthorizedError, RateLimitedError):
        await session.commit()
        raise
    _set_refresh_cookie(response, tokens, settings)
    return _build_token_response(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        account_status=user.account_status,
        tokens=tokens,
    )


@router.post("/refresh", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def refresh_session(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    client_ip: str = Depends(get_client_ip),  # noqa: B008
) -> TokenResponse:
    try:
        await enforce_rate_limit(
            session,
            namespace="refresh:ip",
            identifier=client_ip,
            max_attempts=settings.rate_limit_refresh_max,
            window_seconds=settings.rate_limit_refresh_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        raw_refresh = request.cookies.get(settings.auth_refresh_cookie_name)
        if not raw_refresh:
            raise UnauthorizedError("Missing refresh token.", code="INVALID_REFRESH_TOKEN")

        user, tokens = await auth_service.refresh_session(
            session,
            raw_refresh_token=raw_refresh,
            ip_address=client_ip,
            user_agent=request.headers.get("User-Agent"),
        )
    except (UnauthorizedError, RateLimitedError):
        await session.commit()
        raise
    _set_refresh_cookie(response, tokens, settings)
    return _build_token_response(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        account_status=user.account_status,
        tokens=tokens,
    )


@router.post("/logout", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def logout(
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> MessageResponse:
    await auth_service.logout(
        session,
        session_id=principal.session_id,
        actor_user_id=principal.user_id,
    )
    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Signed out successfully.")


@router.post("/logout-all", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def logout_all(
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> MessageResponse:
    revoked = await auth_service.logout_all(session, actor_user_id=principal.user_id)
    _clear_refresh_cookie(response, settings)
    return MessageResponse(message=f"Signed out from {revoked} active session(s).")


@router.post("/password/forgot", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def forgot_password(
    payload: ForgotPasswordRequest,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    client_ip: str = Depends(get_client_ip),  # noqa: B008
) -> MessageResponse:
    try:
        await enforce_rate_limit(
            session,
            namespace="forgot:ip",
            identifier=client_ip,
            max_attempts=settings.rate_limit_forgot_max,
            window_seconds=settings.rate_limit_forgot_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        await enforce_rate_limit(
            session,
            namespace="forgot:acct",
            identifier=payload.email,
            max_attempts=settings.rate_limit_forgot_max,
            window_seconds=settings.rate_limit_forgot_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        await auth_service.request_password_reset(
            session,
            email=payload.email,
            ip_address=client_ip,
        )
    except RateLimitedError:
        await session.commit()
        raise
    return MessageResponse(message=_GENERIC_RESET_MESSAGE)


@router.post("/password/reset", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
    client_ip: str = Depends(get_client_ip),  # noqa: B008
) -> MessageResponse:
    try:
        await enforce_rate_limit(
            session,
            namespace="reset:ip",
            identifier=client_ip,
            max_attempts=settings.rate_limit_reset_max,
            window_seconds=settings.rate_limit_reset_window_seconds,
            enabled=settings.rate_limit_enabled,
        )
        await auth_service.reset_password(
            session,
            raw_token=payload.token,
            new_password=payload.new_password,
        )
    except (BadRequestError, RateLimitedError):
        await session.commit()
        raise
    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Password reset successfully. Please sign in again.")


@router.post("/password/change", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> MessageResponse:
    await auth_service.change_password(
        session,
        user_id=principal.user_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Password changed successfully. Please sign in again.")


@router.get("/me", response_model=MeResponse, status_code=status.HTTP_200_OK)
async def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
) -> MeResponse:
    return MeResponse(
        user=UserResponse(
            id=principal.user_id,
            email=principal.email,
            full_name=principal.full_name,
            account_status=principal.account_status,
        ),
        session_id=principal.session_id,
        roles=[
            RoleGrantResponse(
                role_code=g.role_code.value,
                scope_type=g.scope_type.value,
                university_id=g.university_id,
                tenant_id=g.tenant_id,
                department_id=g.department_id,
                company_ref_id=g.company_ref_id,
                membership_active=g.membership_active,
            )
            for g in principal.grants
        ],
    )


@router.get("/sessions", response_model=list[SessionItemResponse], status_code=status.HTTP_200_OK)
async def list_sessions(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
) -> list[SessionItemResponse]:
    rows = await auth_service.list_active_sessions(session, user_id=principal.user_id)
    return [
        SessionItemResponse(
            id=row.id,
            created_at=row.created_at,
            expires_at=row.expires_at,
            last_used_at=row.last_used_at,
            ip_address=row.ip_address,
            user_agent=row.user_agent,
            is_current=row.id == principal.session_id,
        )
        for row in rows
    ]


@router.delete(
    "/sessions/{session_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
async def revoke_session(
    session_id: UUID,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    auth_service: AuthService = Depends(get_auth_service),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> MessageResponse:
    await auth_service.revoke_session_by_id(
        session,
        user_id=principal.user_id,
        session_id=session_id,
    )
    if session_id == principal.session_id:
        _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Session revoked successfully.")
