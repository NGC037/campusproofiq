"""Unit tests for password security, tokens, RBAC/ABAC, config, and email sandbox."""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import BadRequestError, ForbiddenError
from app.db.models.enums import RoleCode, RoleScopeType
from app.services.authorization import (
    ActiveRoleGrant,
    AuthenticatedPrincipal,
    require_platform_access,
    require_self_or_tenant_access,
    require_tenant_access,
)
from app.services.email_delivery import DeliveryMessage, SandboxEmailDeliveryProvider
from app.services.password_service import PasswordService
from app.services.token_service import generate_opaque_token, hash_token, verify_token_hash


def _fast_settings(**overrides: object) -> Settings:
    params: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": None,
        # Lower Argon2 cost solely for fast unit test execution; production uses defaults.
        "argon2_time_cost": 1,
        "argon2_memory_cost_kib": 8192,
        "argon2_parallelism": 1,
    }
    params.update(overrides)
    return Settings(**params)  # type: ignore[arg-type]


def test_argon2id_hash_verify_and_rehash_detection() -> None:
    fast = PasswordService(_fast_settings())
    hashed = fast.hash_password("CorrectHorse!99")
    assert hashed.startswith("$argon2id$")
    assert "CorrectHorse!99" not in hashed
    assert fast.verify_password(hashed, "CorrectHorse!99") is True
    assert fast.verify_password(hashed, "WrongPassword!99") is False
    assert fast.verify_password(None, "CorrectHorse!99") is False
    assert fast.verify_password("corrupt-hash", "CorrectHorse!99") is False
    assert fast.needs_rehash(hashed) is False

    stronger = PasswordService(_fast_settings(argon2_time_cost=2))
    assert stronger.needs_rehash(hashed) is True


@pytest.mark.parametrize(
    "bad_password",
    [
        "short1!",
        "password123",
        "aaaaaaaaaaaa",
        " leadingSpace!12",
        "rahul.sharma@99",
    ],
)
def test_password_policy_rejects_weak_passwords(bad_password: str) -> None:
    svc = PasswordService(_fast_settings())
    with pytest.raises(BadRequestError):
        svc.validate_policy(bad_password, email="rahul.sharma@college.edu")


def test_password_policy_accepts_strong_passphrase() -> None:
    svc = PasswordService(_fast_settings())
    svc.validate_policy("Campus!Proof#2026", email="rahul@college.edu")


def test_opaque_token_entropy_hashing_and_constant_time_verify() -> None:
    t1 = generate_opaque_token()
    t2 = generate_opaque_token()
    assert t1 != t2
    assert len(t1) >= 40
    h1 = hash_token(t1)
    assert len(h1) == 64
    assert h1 != t1
    assert verify_token_hash(t1, h1) is True
    assert verify_token_hash(t2, h1) is False


def test_sandbox_email_provider_never_logs_raw_token(caplog: pytest.LogCaptureFixture) -> None:
    import asyncio

    provider = SandboxEmailDeliveryProvider(app_env="development", capture_messages=True)
    secret_tok = generate_opaque_token()
    with caplog.at_level(logging.INFO):
        asyncio.run(
            provider.send_auth_token(
                DeliveryMessage(
                    recipient_email="student@example.edu",
                    purpose="account_activation",
                    raw_token=secret_tok,
                    expires_in_seconds=3600,
                )
            )
        )
    assert len(provider.sent_messages) == 1
    assert secret_tok not in caplog.text
    assert "student@example.edu" not in caplog.text


def test_production_requires_secure_cookies() -> None:
    with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="production",
            auth_cookie_secure=False,
            database_url="postgresql+psycopg://u:p@127.0.0.1:5432/db",  # type: ignore[arg-type]
        )


def test_samesite_none_requires_secure_cookie() -> None:
    with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
        Settings(
            _env_file=None,  # type: ignore[call-arg]
            app_env="development",
            auth_cookie_samesite="none",
            auth_cookie_secure=False,
        )


def test_rbac_scope_matching_and_deny_by_default() -> None:
    tenant_a = uuid4()
    tenant_b = uuid4()
    dept_a1 = uuid4()
    dept_a2 = uuid4()
    user_id = uuid4()

    principal = AuthenticatedPrincipal(
        user_id=user_id,
        session_id=uuid4(),
        session_family_id=uuid4(),
        email="coord@college.edu",
        full_name="Coord",
        account_status="active",
        grants=(
            ActiveRoleGrant(
                role_code=RoleCode.DEPARTMENT_COORDINATOR,
                scope_type=RoleScopeType.DEPARTMENT,
                tenant_id=tenant_a,
                department_id=dept_a1,
                membership_active=True,
            ),
            ActiveRoleGrant(
                role_code=RoleCode.TP_OFFICER,
                scope_type=RoleScopeType.TENANT,
                tenant_id=tenant_b,
                membership_active=False,  # inactive membership MUST deny!
            ),
        ),
    )

    # Allowed for own tenant + dept
    require_tenant_access(
        principal,
        tenant_a,
        allowed_roles=frozenset({RoleCode.DEPARTMENT_COORDINATOR}),
        department_id=dept_a1,
    )

    # Denied for different department in same tenant
    with pytest.raises(ForbiddenError):
        require_tenant_access(principal, tenant_a, department_id=dept_a2)

    # Denied for different tenant even with inactive membership grant
    with pytest.raises(ForbiddenError):
        require_tenant_access(principal, tenant_b)

    # Denied for platform scope
    with pytest.raises(ForbiddenError):
        require_platform_access(principal)

    # Allowed self access, denied cross-user access without tenant grant
    require_self_or_tenant_access(principal, target_user_id=user_id)
    with pytest.raises(ForbiddenError):
        require_self_or_tenant_access(principal, target_user_id=uuid4(), tenant_id=tenant_b)


def test_independent_student_self_role_cannot_access_tenants() -> None:
    uid = uuid4()
    ind = AuthenticatedPrincipal(
        user_id=uid,
        session_id=uuid4(),
        session_family_id=uuid4(),
        email="ind@example.com",
        full_name="Independent Student",
        account_status="active",
        grants=(
            ActiveRoleGrant(
                role_code=RoleCode.STUDENT,
                scope_type=RoleScopeType.SELF,
            ),
        ),
    )
    assert ind.has_independent_self_role() is True
    assert ind.has_tenant_role(uuid4()) is False
    assert ind.has_platform_role() is False
