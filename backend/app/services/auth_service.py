"""Core authentication, session rotation, activation, and password recovery service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from app.db.models.auth import ActivationToken, PasswordResetToken, UserSession
from app.db.models.enums import AccountStatus, MembershipStatus, RoleCode, RoleScopeType
from app.db.models.identity import InstitutionalMembership, RoleAssignment, User
from app.db.tenant_context import set_platform_context
from app.services.audit_service import append_audit_event
from app.services.authorization import ActiveRoleGrant, AuthenticatedPrincipal
from app.services.email_delivery import DeliveryMessage, EmailDeliveryProvider
from app.services.password_service import PasswordService
from app.services.token_service import generate_opaque_token, hash_token

_GENERIC_AUTH_ERROR = "Invalid email or password."
_GENERIC_TOKEN_ERROR = "Invalid or expired token."  # noqa: S105


@dataclass(frozen=True, slots=True)
class IssuedSessionTokens:
    session_id: UUID
    family_id: UUID
    access_token: str
    access_expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime


def _truncate_user_agent(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    cleaned = user_agent.strip()
    return cleaned[:256] if cleaned else None


class AuthService:
    """Transactional authentication and session lifecycle orchestrator."""

    def __init__(
        self,
        settings: Settings,
        password_service: PasswordService,
        email_provider: EmailDeliveryProvider,
    ) -> None:
        self._settings = settings
        self._passwords = password_service
        self._email = email_provider

    async def _create_session_row(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        family_id: UUID | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        now: datetime | None = None,
    ) -> IssuedSessionTokens:
        current = now or datetime.now(UTC)
        resolved_family = family_id or uuid4()
        raw_access = generate_opaque_token()
        raw_refresh = generate_opaque_token()
        access_expires = current + timedelta(minutes=self._settings.access_token_ttl_minutes)
        refresh_expires = current + timedelta(days=self._settings.refresh_token_ttl_days)

        row = UserSession(
            id=uuid4(),
            family_id=resolved_family,
            user_id=user_id,
            access_token_hash=hash_token(raw_access),
            access_expires_at=access_expires,
            token_hash=hash_token(raw_refresh),
            expires_at=refresh_expires,
            last_used_at=current,
            ip_address=ip_address[:45] if ip_address else None,
            user_agent=_truncate_user_agent(user_agent),
        )
        session.add(row)
        await session.flush()
        return IssuedSessionTokens(
            session_id=row.id,
            family_id=resolved_family,
            access_token=raw_access,
            access_expires_at=access_expires,
            refresh_token=raw_refresh,
            refresh_expires_at=refresh_expires,
        )

    async def _revoke_user_sessions(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        reason: str,
        now: datetime | None = None,
        exclude_session_id: UUID | None = None,
    ) -> int:
        current = now or datetime.now(UTC)
        stmt = update(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        if exclude_session_id is not None:
            stmt = stmt.where(UserSession.id != exclude_session_id)
        stmt = stmt.values(revoked_at=current, revocation_reason=reason, updated_at=current)
        result = await session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)

    async def _revoke_session_family(
        self,
        session: AsyncSession,
        *,
        family_id: UUID,
        reason: str,
        now: datetime | None = None,
    ) -> int:
        current = now or datetime.now(UTC)
        result = await session.execute(
            update(UserSession)
            .where(UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=current, revocation_reason=reason, updated_at=current)
        )
        return int(getattr(result, "rowcount", 0) or 0)

    async def issue_activation_token(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        tenant_id: UUID | None = None,
        created_by_user_id: UUID | None = None,
        now: datetime | None = None,
    ) -> str:
        """Create a single-use hashed activation token (invalidates prior unused ones)."""
        await set_platform_context(session, actor_user_id=created_by_user_id)
        current = now or datetime.now(UTC)
        user = (
            await session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("User not found.")

        await session.execute(
            update(ActivationToken)
            .where(
                ActivationToken.user_id == user_id,
                ActivationToken.used_at.is_(None),
                ActivationToken.invalidated_at.is_(None),
            )
            .values(invalidated_at=current)
        )

        raw_token = generate_opaque_token()
        expires_at = current + timedelta(hours=self._settings.activation_token_ttl_hours)
        session.add(
            ActivationToken(
                id=uuid4(),
                user_id=user_id,
                tenant_id=tenant_id,
                token_hash=hash_token(raw_token),
                expires_at=expires_at,
                created_by_user_id=created_by_user_id,
            )
        )
        await session.flush()
        await self._email.send_auth_token(
            DeliveryMessage(
                recipient_email=user.email,
                purpose="account_activation",
                raw_token=raw_token,
                expires_in_seconds=self._settings.activation_token_ttl_hours * 3600,
            )
        )
        await append_audit_event(
            session,
            action="auth.activation_token_issued",
            resource_type="user",
            resource_id=str(user_id),
            actor_user_id=created_by_user_id,
            tenant_id=tenant_id,
        )
        return raw_token

    async def activate_account(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
        new_password: str,
        now: datetime | None = None,
    ) -> User:
        """Consume a single-use activation token atomically and set Argon2id password."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        token_row = (
            await session.execute(
                select(ActivationToken)
                .where(ActivationToken.token_hash == hash_token(raw_token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if (
            token_row is None
            or token_row.used_at is not None
            or token_row.invalidated_at is not None
            or token_row.expires_at <= current
        ):
            raise BadRequestError(_GENERIC_TOKEN_ERROR, code="INVALID_ACTIVATION_TOKEN")

        user = (
            await session.execute(
                select(User).where(User.id == token_row.user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.PENDING_ACTIVATION.value:
            raise BadRequestError(_GENERIC_TOKEN_ERROR, code="INVALID_ACTIVATION_TOKEN")

        self._passwords.validate_policy(new_password, email=user.email)
        user.password_hash = self._passwords.hash_password(new_password)
        user.account_status = AccountStatus.ACTIVE.value
        user.email_verified_at = current
        user.activated_at = current
        user.updated_at = current

        token_row.used_at = current
        await session.execute(
            update(ActivationToken)
            .where(
                ActivationToken.user_id == user.id,
                ActivationToken.id != token_row.id,
                ActivationToken.used_at.is_(None),
                ActivationToken.invalidated_at.is_(None),
            )
            .values(invalidated_at=current)
        )
        await session.flush()
        await append_audit_event(
            session,
            action="auth.account_activated",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=user.id,
            tenant_id=token_row.tenant_id,
        )
        return user

    async def login(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
        now: datetime | None = None,
    ) -> tuple[User, IssuedSessionTokens]:
        """Authenticate via email/password, returning generic errors on failure."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        normalized_email = email.strip().lower()
        user = (
            await session.execute(
                select(User).where(User.email.ilike(normalized_email)).with_for_update()
            )
        ).scalar_one_or_none()

        if user is None or not self._passwords.verify_password(user.password_hash, password):
            await append_audit_event(
                session,
                action="auth.login_failed",
                resource_type="user",
                resource_id=str(user.id) if user is not None else None,
                metadata={"reason": "invalid_credentials"},
            )
            raise UnauthorizedError(_GENERIC_AUTH_ERROR, code="INVALID_CREDENTIALS")

        if user.account_status != AccountStatus.ACTIVE.value:
            await append_audit_event(
                session,
                action="auth.login_failed",
                resource_type="user",
                resource_id=str(user.id),
                metadata={"reason": f"account_{user.account_status}"},
            )
            raise UnauthorizedError(_GENERIC_AUTH_ERROR, code="INVALID_CREDENTIALS")

        # Upgrade hash transparently if Argon2id cost parameters changed.
        if user.password_hash and self._passwords.needs_rehash(user.password_hash):
            user.password_hash = self._passwords.hash_password(password)
            user.updated_at = current

        tokens = await self._create_session_row(
            session,
            user_id=user.id,
            ip_address=ip_address,
            user_agent=user_agent,
            now=current,
        )
        await append_audit_event(
            session,
            action="auth.login_succeeded",
            resource_type="user_session",
            resource_id=str(tokens.session_id),
            actor_user_id=user.id,
        )
        await append_audit_event(
            session,
            action="auth.session_created",
            resource_type="user_session",
            resource_id=str(tokens.session_id),
            actor_user_id=user.id,
        )
        return user, tokens

    async def refresh_session(
        self,
        session: AsyncSession,
        *,
        raw_refresh_token: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
        now: datetime | None = None,
    ) -> tuple[User, IssuedSessionTokens]:
        """Atomically rotate a refresh token; revoke entire family on reuse."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        token_hash = hash_token(raw_refresh_token)
        existing = (
            await session.execute(
                select(UserSession)
                .where(UserSession.token_hash == token_hash)
                .with_for_update()
            )
        ).scalar_one_or_none()

        if existing is None:
            raise UnauthorizedError(_GENERIC_TOKEN_ERROR, code="INVALID_REFRESH_TOKEN")

        if existing.revoked_at is not None:
            # Refresh-token reuse detected -> revoke entire rotation family!
            if existing.revocation_reason == "rotated":
                await self._revoke_session_family(
                    session,
                    family_id=existing.family_id,
                    reason="token_reuse_detected",
                    now=current,
                )
                await append_audit_event(
                    session,
                    action="auth.refresh_token_reuse_detected",
                    resource_type="user_session",
                    resource_id=str(existing.id),
                    actor_user_id=existing.user_id,
                    metadata={"family_id": str(existing.family_id)},
                )
            raise UnauthorizedError(_GENERIC_TOKEN_ERROR, code="INVALID_REFRESH_TOKEN")

        if existing.expires_at <= current:
            existing.revoked_at = current
            existing.revocation_reason = "expired"
            existing.updated_at = current
            await session.flush()
            raise UnauthorizedError(_GENERIC_TOKEN_ERROR, code="INVALID_REFRESH_TOKEN")

        user = (
            await session.execute(select(User).where(User.id == existing.user_id))
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.ACTIVE.value:
            reason = (
                f"account_{user.account_status}" if user is not None else "account_missing"
            )
            await self._revoke_session_family(
                session, family_id=existing.family_id, reason=reason, now=current
            )
            raise UnauthorizedError(_GENERIC_TOKEN_ERROR, code="INVALID_REFRESH_TOKEN")

        new_tokens = await self._create_session_row(
            session,
            user_id=user.id,
            family_id=existing.family_id,
            ip_address=ip_address,
            user_agent=user_agent,
            now=current,
        )
        existing.revoked_at = current
        existing.revocation_reason = "rotated"
        existing.replaced_by_session_id = new_tokens.session_id
        existing.last_used_at = current
        existing.updated_at = current
        await session.flush()

        await append_audit_event(
            session,
            action="auth.session_rotated",
            resource_type="user_session",
            resource_id=str(new_tokens.session_id),
            actor_user_id=user.id,
            metadata={"previous_session_id": str(existing.id)},
        )
        return user, new_tokens

    async def authenticate_access_token(
        self,
        session: AsyncSession,
        raw_access_token: str,
        *,
        now: datetime | None = None,
    ) -> AuthenticatedPrincipal:
        """Validate opaque access token and load active scoped role grants."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        sess = (
            await session.execute(
                select(UserSession).where(
                    UserSession.access_token_hash == hash_token(raw_access_token)
                )
            )
        ).scalar_one_or_none()
        if (
            sess is None
            or sess.revoked_at is not None
            or sess.expires_at <= current
            or sess.access_expires_at <= current
        ):
            raise UnauthorizedError("Invalid or expired access token.", code="INVALID_TOKEN")

        user = (
            await session.execute(select(User).where(User.id == sess.user_id))
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.ACTIVE.value:
            raise UnauthorizedError("Account is not active.", code="ACCOUNT_INACTIVE")

        memberships = {
            m.id: m
            for m in (
                await session.execute(
                    select(InstitutionalMembership).where(
                        InstitutionalMembership.user_id == user.id
                    )
                )
            ).scalars()
        }
        assignments = list(
            (
                await session.execute(
                    select(RoleAssignment).where(
                        RoleAssignment.user_id == user.id,
                        RoleAssignment.revoked_at.is_(None),
                    )
                )
            ).scalars()
        )
        grants: list[ActiveRoleGrant] = []
        for assignment in assignments:
            membership_active = True
            if assignment.membership_id is not None:
                membership = memberships.get(assignment.membership_id)
                membership_active = (
                    membership is not None
                    and membership.status == MembershipStatus.ACTIVE.value
                )
            grants.append(
                ActiveRoleGrant(
                    role_code=RoleCode(assignment.role_code),
                    scope_type=RoleScopeType(assignment.scope_type),
                    university_id=assignment.university_id,
                    tenant_id=assignment.tenant_id,
                    department_id=assignment.department_id,
                    company_ref_id=assignment.company_ref_id,
                    membership_active=membership_active,
                )
            )

        return AuthenticatedPrincipal(
            user_id=user.id,
            session_id=sess.id,
            session_family_id=sess.family_id,
            email=user.email,
            full_name=user.full_name,
            account_status=user.account_status,
            grants=tuple(grants),
        )

    async def logout(
        self,
        session: AsyncSession,
        *,
        session_id: UUID,
        actor_user_id: UUID,
        now: datetime | None = None,
    ) -> None:
        await set_platform_context(session, actor_user_id=actor_user_id)
        current = now or datetime.now(UTC)
        await session.execute(
            update(UserSession)
            .where(
                UserSession.id == session_id,
                UserSession.user_id == actor_user_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=current, revocation_reason="logout", updated_at=current)
        )
        await append_audit_event(
            session,
            action="auth.session_revoked",
            resource_type="user_session",
            resource_id=str(session_id),
            actor_user_id=actor_user_id,
            metadata={"reason": "logout"},
        )

    async def logout_all(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID,
        now: datetime | None = None,
    ) -> int:
        await set_platform_context(session, actor_user_id=actor_user_id)
        count = await self._revoke_user_sessions(
            session, user_id=actor_user_id, reason="logout_all", now=now
        )
        await append_audit_event(
            session,
            action="auth.session_revoked",
            resource_type="user",
            resource_id=str(actor_user_id),
            actor_user_id=actor_user_id,
            metadata={"reason": "logout_all", "revoked_count": count},
        )
        return count

    async def list_active_sessions(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        now: datetime | None = None,
    ) -> list[UserSession]:
        await set_platform_context(session, actor_user_id=user_id)
        current = now or datetime.now(UTC)
        rows = (
            await session.execute(
                select(UserSession)
                .where(
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > current,
                )
                .order_by(UserSession.created_at.desc())
            )
        ).scalars()
        return list(rows)

    async def revoke_session_by_id(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        session_id: UUID,
        now: datetime | None = None,
    ) -> None:
        await set_platform_context(session, actor_user_id=user_id)
        current = now or datetime.now(UTC)
        target = (
            await session.execute(select(UserSession).where(UserSession.id == session_id))
        ).scalar_one_or_none()
        if target is None:
            raise NotFoundError("Session not found.")
        if target.user_id != user_id:
            raise ForbiddenError("You can only revoke your own sessions.")
        if target.revoked_at is None:
            target.revoked_at = current
            target.revocation_reason = "user_revoked"
            target.updated_at = current
            await session.flush()
            await append_audit_event(
                session,
                action="auth.session_revoked",
                resource_type="user_session",
                resource_id=str(session_id),
                actor_user_id=user_id,
                metadata={"reason": "user_revoked"},
            )

    async def request_password_reset(
        self,
        session: AsyncSession,
        *,
        email: str,
        ip_address: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Always returns cleanly without revealing whether the account exists."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        normalized = email.strip().lower()
        user = (
            await session.execute(select(User).where(User.email.ilike(normalized)))
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.ACTIVE.value:
            await append_audit_event(
                session,
                action="auth.password_reset_requested",
                resource_type="user",
                resource_id=None,
                metadata={"account_found": False},
            )
            return

        await session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.invalidated_at.is_(None),
            )
            .values(invalidated_at=current)
        )
        raw_token = generate_opaque_token()
        expires_at = current + timedelta(
            minutes=self._settings.password_reset_token_ttl_minutes
        )
        session.add(
            PasswordResetToken(
                id=uuid4(),
                user_id=user.id,
                token_hash=hash_token(raw_token),
                expires_at=expires_at,
                requested_ip=ip_address[:45] if ip_address else None,
            )
        )
        await session.flush()
        await self._email.send_auth_token(
            DeliveryMessage(
                recipient_email=user.email,
                purpose="password_reset",
                raw_token=raw_token,
                expires_in_seconds=self._settings.password_reset_token_ttl_minutes * 60,
            )
        )
        await append_audit_event(
            session,
            action="auth.password_reset_requested",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=user.id,
            metadata={"account_found": True},
        )

    async def reset_password(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
        new_password: str,
        now: datetime | None = None,
    ) -> None:
        """Consume single-use reset token, update password, revoke all sessions."""
        await set_platform_context(session)
        current = now or datetime.now(UTC)
        token_row = (
            await session.execute(
                select(PasswordResetToken)
                .where(PasswordResetToken.token_hash == hash_token(raw_token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if (
            token_row is None
            or token_row.used_at is not None
            or token_row.invalidated_at is not None
            or token_row.expires_at <= current
        ):
            raise BadRequestError(_GENERIC_TOKEN_ERROR, code="INVALID_RESET_TOKEN")

        user = (
            await session.execute(
                select(User).where(User.id == token_row.user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.ACTIVE.value:
            raise BadRequestError(_GENERIC_TOKEN_ERROR, code="INVALID_RESET_TOKEN")

        self._passwords.validate_policy(new_password, email=user.email)
        user.password_hash = self._passwords.hash_password(new_password)
        user.updated_at = current
        token_row.used_at = current

        await session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.id != token_row.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.invalidated_at.is_(None),
            )
            .values(invalidated_at=current)
        )
        revoked = await self._revoke_user_sessions(
            session, user_id=user.id, reason="password_reset", now=current
        )
        await append_audit_event(
            session,
            action="auth.password_reset_completed",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=user.id,
            metadata={"revoked_sessions": revoked},
        )

    async def change_password(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        current_password: str,
        new_password: str,
        now: datetime | None = None,
    ) -> int:
        """Verify current password, update hash, and revoke ALL existing sessions."""
        await set_platform_context(session, actor_user_id=user_id)
        current = now or datetime.now(UTC)
        user = (
            await session.execute(
                select(User).where(User.id == user_id).with_for_update()
            )
        ).scalar_one_or_none()
        if user is None or user.account_status != AccountStatus.ACTIVE.value:
            raise UnauthorizedError("Account is not active.", code="ACCOUNT_INACTIVE")

        if not self._passwords.verify_password(user.password_hash, current_password):
            raise BadRequestError("Current password is incorrect.", code="INVALID_CURRENT_PASSWORD")

        self._passwords.validate_policy(new_password, email=user.email)
        if self._passwords.verify_password(user.password_hash, new_password):
            raise BadRequestError(
                "New password must differ from current password.",
                code="PASSWORD_UNCHANGED",
            )

        user.password_hash = self._passwords.hash_password(new_password)
        user.updated_at = current
        revoked = await self._revoke_user_sessions(
            session, user_id=user.id, reason="password_changed", now=current
        )
        await append_audit_event(
            session,
            action="auth.password_changed",
            resource_type="user",
            resource_id=str(user.id),
            actor_user_id=user.id,
            metadata={"revoked_sessions": revoked},
        )
        return revoked
