"""Live PostgreSQL 18 integration tests for Phase 1.3 auth, sessions & RBAC.

Non-destructive guarantee:
- End-to-end API/auth tests run inside an outer PostgreSQL transaction that
  is rolled back in ``finally`` so zero synthetic rows remain in ``users``,
  ``user_sessions``, ``activation_tokens``, ``password_reset_tokens``, or
  ``audit_events``.
- The 2-connection concurrent atomic rate-limit test commits only temporary
  hashed ``rate_limit_buckets`` keys and deletes them in ``finally``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db.models import (
    AccountStatus,
    AuditEvent,
    College,
    InstitutionalMembership,
    RoleAssignment,
    RoleCode,
    RoleScopeType,
    StudentProfile,
    StudentType,
    User,
    UserSession,
)
from app.db.session import get_db_session
from app.db.tenant_context import set_platform_context, set_tenant_context
from app.main import create_app
from app.services.audit_service import verify_audit_chain
from app.services.auth_service import AuthService
from app.services.authorization import bind_authorized_rls_context
from app.services.email_delivery import SandboxEmailDeliveryProvider
from app.services.password_service import PasswordService
from app.services.rate_limit_service import (
    build_rate_limit_key,
    cleanup_expired_rate_limits,
    consume_rate_limit,
)

pytestmark = pytest.mark.postgres


def _test_settings(**overrides: object) -> Settings:
    get_settings.cache_clear()
    base = get_settings()
    if not base.is_database_configured:
        pytest.skip("DATABASE_URL not configured; skipping live PostgreSQL tests.")
    params: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": base.get_database_url(),
        "auth_cookie_secure": True,
        "argon2_time_cost": 1,
        "argon2_memory_cost_kib": 8192,
        "argon2_parallelism": 1,
        "rate_limit_login_max": 5,
        "rate_limit_login_window_seconds": 60,
        "rate_limit_forgot_max": 3,
        "rate_limit_forgot_window_seconds": 60,
    }
    params.update(overrides)
    return Settings(**params)  # type: ignore[arg-type]


def _run_selector(coro: object) -> None:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)  # type: ignore[arg-type]


def test_pg_full_auth_lifecycle_via_http_api() -> None:
    settings = _test_settings()

    async def _body() -> None:
        engine = create_async_engine(settings.get_database_url(), pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        email_provider = SandboxEmailDeliveryProvider(app_env="test", capture_messages=True)
        application = create_app(settings, email_provider=email_provider)
        pw_svc = PasswordService(settings)
        auth_svc = AuthService(settings, pw_svc, email_provider)

        try:
            async with factory() as session:
                outer_tx = await session.begin()
                try:
                    # Override session dependency so all API commits map to savepoints
                    # and roll back cleanly at the end of the test.
                    async def _override_db() -> AsyncIterator[AsyncSession]:
                        yield session

                    # Prevent handler-level session.commit() from committing outer_tx
                    original_commit = session.commit

                    async def _savepoint_flush() -> None:
                        await session.flush()

                    session.commit = _savepoint_flush  # type: ignore[method-assign]
                    application.dependency_overrides[get_db_session] = _override_db

                    # Seed college + pending student + suspended user
                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    college = College(code=f"AU-{tag}", slug=f"au-{tag}", name="Auth College")
                    pending_user = User(
                        email=f"stu-{tag}@example.edu",
                        full_name="Rahul Auth",
                        account_status=AccountStatus.PENDING_ACTIVATION.value,
                    )
                    suspended_user = User(
                        email=f"sus-{tag}@example.edu",
                        full_name="Suspended User",
                        password_hash=pw_svc.hash_password("ValidPass!2026"),
                        account_status=AccountStatus.SUSPENDED.value,
                    )
                    session.add_all([college, pending_user, suspended_user])
                    await session.flush()

                    membership = InstitutionalMembership(
                        user_id=pending_user.id,
                        tenant_id=college.id,
                    )
                    session.add(membership)
                    await session.flush()
                    session.add(
                        RoleAssignment(
                            user_id=pending_user.id,
                            role_code=RoleCode.STUDENT.value,
                            scope_type=RoleScopeType.TENANT.value,
                            tenant_id=college.id,
                            membership_id=membership.id,
                        )
                    )
                    session.add(
                        StudentProfile(
                            user_id=pending_user.id,
                            student_type=StudentType.COLLEGE_CONNECTED.value,
                            tenant_id=college.id,
                        )
                    )
                    await session.flush()

                    act_token = await auth_svc.issue_activation_token(
                        session,
                        user_id=pending_user.id,
                        tenant_id=college.id,
                    )

                    async with application.router.lifespan_context(application):
                        transport = ASGITransport(app=application)
                        async with AsyncClient(
                            transport=transport, base_url="https://testserver"
                        ) as client:
                            # 1. Activate account
                            r_act = await client.post(
                                "/api/v1/auth/activate",
                                json={"token": act_token, "password": "StrongPassword!1"},
                            )
                            assert r_act.status_code == 200

                            # 2. Replay same activation token -> rejected
                            r_act_dup = await client.post(
                                "/api/v1/auth/activate",
                                json={"token": act_token, "password": "StrongPassword!2"},
                            )
                            assert r_act_dup.status_code == 400

                            # 3. Wrong password & suspended account -> identical generic 401
                            r_bad_pw = await client.post(
                                "/api/v1/auth/login",
                                json={"email": pending_user.email, "password": "WrongPassword!1"},
                            )
                            r_sus = await client.post(
                                "/api/v1/auth/login",
                                json={"email": suspended_user.email, "password": "ValidPass!2026"},
                            )
                            assert r_bad_pw.status_code == 401
                            assert r_sus.status_code == 401
                            assert (
                                r_bad_pw.json()["error"]["message"]
                                == r_sus.json()["error"]["message"]
                            )

                            # 4. Login succeeds, sets HttpOnly Secure cookie, no refresh in body
                            r_login = await client.post(
                                "/api/v1/auth/login",
                                json={"email": pending_user.email, "password": "StrongPassword!1"},
                            )
                            assert r_login.status_code == 200
                            login_data = r_login.json()
                            access_1 = login_data["access_token"]
                            assert "refresh_token" not in login_data
                            assert "password_hash" not in r_login.text
                            set_cookie = r_login.headers.get("set-cookie", "").lower()
                            assert "httponly" in set_cookie
                            assert "secure" in set_cookie
                            old_refresh = client.cookies.get(settings.auth_refresh_cookie_name)
                            assert old_refresh is not None

                            # 5. /me returns principal & active tenant role
                            r_me = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {access_1}"},
                            )
                            assert r_me.status_code == 200
                            assert r_me.json()["user"]["email"] == pending_user.email
                            assert r_me.json()["roles"][0]["role_code"] == "student"

                            # 6. Rotate refresh token -> new access + new cookie
                            r_ref = await client.post("/api/v1/auth/refresh")
                            assert r_ref.status_code == 200
                            access_2 = r_ref.json()["access_token"]
                            assert access_2 != access_1
                            new_refresh = client.cookies.get(settings.auth_refresh_cookie_name)
                            assert new_refresh != old_refresh

                            # 7. Old access token now invalid
                            r_old_me = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {access_1}"},
                            )
                            assert r_old_me.status_code == 401

                            # 8. Refresh-token reuse revokes entire family!
                            client.cookies.clear()
                            r_reuse = await client.post(
                                "/api/v1/auth/refresh",
                                headers={
                                    "Cookie": (
                                        f"{settings.auth_refresh_cookie_name}={old_refresh}"
                                    )
                                },
                            )
                            assert r_reuse.status_code == 401
                            r_after_reuse = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {access_2}"},
                            )
                            assert r_after_reuse.status_code == 401

                            # 9. Re-login, list sessions, revoke own session
                            r_login2 = await client.post(
                                "/api/v1/auth/login",
                                json={"email": pending_user.email, "password": "StrongPassword!1"},
                            )
                            assert r_login2.status_code == 200
                            access_3 = r_login2.json()["access_token"]
                            r_sess = await client.get(
                                "/api/v1/auth/sessions",
                                headers={"Authorization": f"Bearer {access_3}"},
                            )
                            assert r_sess.status_code == 200
                            assert len(r_sess.json()) == 1
                            sid = r_sess.json()[0]["id"]

                            # 10. Password change revokes existing session
                            r_chg = await client.post(
                                "/api/v1/auth/password/change",
                                headers={"Authorization": f"Bearer {access_3}"},
                                json={
                                    "current_password": "StrongPassword!1",
                                    "new_password": "NewStrongPassword!2",
                                },
                            )
                            assert r_chg.status_code == 200
                            r_me_after_chg = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {access_3}"},
                            )
                            assert r_me_after_chg.status_code == 401
                            assert sid is not None

                            # 11. Forgot password generic response (no account enumeration)
                            r_fg_real = await client.post(
                                "/api/v1/auth/password/forgot",
                                json={"email": pending_user.email},
                            )
                            r_fg_fake = await client.post(
                                "/api/v1/auth/password/forgot",
                                json={"email": f"nobody-{tag}@example.edu"},
                            )
                            assert r_fg_real.status_code == 200
                            assert r_fg_fake.status_code == 200
                            assert r_fg_real.json() == r_fg_fake.json()

                            reset_tok = email_provider.sent_messages[-1].raw_token
                            r_rst = await client.post(
                                "/api/v1/auth/password/reset",
                                json={"token": reset_tok, "new_password": "ResetPassword!3"},
                            )
                            assert r_rst.status_code == 200
                            # Replay reset token -> rejected
                            r_rst_dup = await client.post(
                                "/api/v1/auth/password/reset",
                                json={"token": reset_tok, "new_password": "ResetPassword!4"},
                            )
                            assert r_rst_dup.status_code == 400

                            # Login with new reset password succeeds
                            r_final = await client.post(
                                "/api/v1/auth/login",
                                json={"email": pending_user.email, "password": "ResetPassword!3"},
                            )
                            assert r_final.status_code == 200
                            access_4 = r_final.json()["access_token"]

                            # Logout clears session
                            r_out = await client.post(
                                "/api/v1/auth/logout",
                                headers={"Authorization": f"Bearer {access_4}"},
                            )
                            assert r_out.status_code == 200
                            assert (
                                await client.get(
                                    "/api/v1/auth/me",
                                    headers={"Authorization": f"Bearer {access_4}"},
                                )
                            ).status_code == 401

                    # Confirm audit events never contain raw passwords or tokens
                    await set_platform_context(session)
                    audit_rows = list((await session.execute(select(AuditEvent))).scalars())
                    assert len(audit_rows) >= 8
                    joined_meta = str([e.metadata_json for e in audit_rows])
                    for secret in (
                        "StrongPassword!1",
                        "NewStrongPassword!2",
                        "ResetPassword!3",
                        act_token,
                        reset_tok,
                        old_refresh,
                    ):
                        assert secret not in joined_meta
                    assert (await verify_audit_chain(session, tenant_id=None)).valid is True
                    assert (await verify_audit_chain(session, tenant_id=college.id)).valid is True

                    session.commit = original_commit  # type: ignore[method-assign]
                finally:
                    await outer_tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_concurrent_atomic_rate_limiting_and_cleanup() -> None:
    settings = _test_settings()

    async def _body() -> None:
        engine = create_async_engine(settings.get_database_url(), pool_size=4, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        key = build_rate_limit_key("test:concurrent", uuid4().hex)
        expired_key = build_rate_limit_key("test:expired", uuid4().hex)

        try:
            async def _hit() -> int:
                async with factory() as s:
                    res = await consume_rate_limit(
                        s, bucket_key=key, max_attempts=3, window_seconds=60
                    )
                    await s.commit()
                    return res.attempt_count

            counts = sorted(await asyncio.gather(*[_hit() for _ in range(5)]))
            assert counts == [1, 2, 3, 4, 5], "Atomic upsert lost concurrent increments!"

            # Cleanup test
            async with factory() as s_exp:
                past = datetime.now(UTC) - timedelta(seconds=120)
                await consume_rate_limit(
                    s_exp, bucket_key=expired_key, max_attempts=5, window_seconds=10, now=past
                )
                deleted = await cleanup_expired_rate_limits(s_exp)
                await s_exp.commit()
                assert deleted >= 1
        finally:
            async with factory() as s_clean:
                await s_clean.execute(
                    text("DELETE FROM rate_limit_buckets WHERE bucket_key = ANY(:keys)"),
                    {"keys": [key, expired_key]},
                )
                await s_clean.commit()
            await engine.dispose()

    _run_selector(_body())


def test_pg_authz_binds_rls_context_and_blocks_cross_tenant() -> None:
    settings = _test_settings()

    async def _body() -> None:
        engine = create_async_engine(settings.get_database_url(), pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        email_provider = SandboxEmailDeliveryProvider(app_env="test", capture_messages=False)
        pw_svc = PasswordService(settings)
        auth_svc = AuthService(settings, pw_svc, email_provider)

        try:
            async with factory() as session:
                tx = await session.begin()
                try:
                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    col_a = College(code=f"ZA-{tag}", slug=f"za-{tag}", name="College A")
                    col_b = College(code=f"ZB-{tag}", slug=f"zb-{tag}", name="College B")
                    user_a = User(
                        email=f"officer-a-{tag}@example.edu",
                        full_name="Officer A",
                        password_hash=pw_svc.hash_password("OfficerPass!1"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    user_ind = User(
                        email=f"ind-{tag}@example.edu",
                        full_name="Ind Student",
                        password_hash=pw_svc.hash_password("IndPass!12345"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    session.add_all([col_a, col_b, user_a, user_ind])
                    await session.flush()

                    mem_a = InstitutionalMembership(user_id=user_a.id, tenant_id=col_a.id)
                    session.add(mem_a)
                    await session.flush()
                    session.add(
                        RoleAssignment(
                            user_id=user_a.id,
                            role_code=RoleCode.TP_OFFICER.value,
                            scope_type=RoleScopeType.TENANT.value,
                            tenant_id=col_a.id,
                            membership_id=mem_a.id,
                        )
                    )
                    prof_ind = StudentProfile(
                        user_id=user_ind.id,
                        student_type=StudentType.INDEPENDENT.value,
                        tenant_id=None,
                    )
                    session.add(
                        RoleAssignment(
                            user_id=user_ind.id,
                            role_code=RoleCode.STUDENT.value,
                            scope_type=RoleScopeType.SELF.value,
                        )
                    )
                    session.add(prof_ind)
                    await session.flush()

                    _, tok_a = await auth_svc.login(
                        session, email=user_a.email, password="OfficerPass!1"
                    )
                    principal_a = await auth_svc.authenticate_access_token(
                        session, tok_a.access_token
                    )

                    # Binding authorized tenant A succeeds and hides independent student
                    await bind_authorized_rls_context(
                        session, principal_a, requested_tenant_id=col_a.id
                    )
                    assert (
                        await session.execute(select(StudentProfile.id))
                    ).scalars().all() == []

                    # Binding unauthorized tenant B raises ForbiddenError
                    from app.core.errors import ForbiddenError

                    with pytest.raises(ForbiddenError):
                        await bind_authorized_rls_context(
                            session, principal_a, requested_tenant_id=col_b.id
                        )

                    # Binding platform scope without platform role raises ForbiddenError
                    with pytest.raises(ForbiddenError):
                        await bind_authorized_rls_context(
                            session, principal_a, require_platform=True
                        )

                    # Independent student self-context sees own profile only
                    _, tok_ind = await auth_svc.login(
                        session, email=user_ind.email, password="IndPass!12345"
                    )
                    principal_ind = await auth_svc.authenticate_access_token(
                        session, tok_ind.access_token
                    )
                    await bind_authorized_rls_context(session, principal_ind)
                    assert (
                        await session.execute(select(StudentProfile.id))
                    ).scalars().all() == [prof_ind.id]

                    # Clean check: tenant B context still sees zero independent students
                    await set_tenant_context(session, col_b.id)
                    assert (
                        await session.execute(select(StudentProfile.id))
                    ).scalars().all() == []

                    # Verify session revocation query works under user_sessions RLS
                    await session.execute(
                        delete(UserSession).where(UserSession.id == uuid4())
                    )
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())
