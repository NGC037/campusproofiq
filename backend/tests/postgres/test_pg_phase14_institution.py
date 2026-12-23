"""Live PostgreSQL 18 integration tests for Phase 1.4 provisioning & outbox relay.

Non-destructive guarantee:
- All tests run inside an outer PostgreSQL transaction rolled back in ``finally``
  so zero synthetic rows remain in ``campusproofiq`` dev DB.
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
from collections.abc import AsyncIterator
from uuid import uuid4

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db.models import (
    AccountStatus,
    ActivationToken,
    AuditEvent,
    College,
    DeliverySecret,
    InstitutionalMembership,
    OutboxEvent,
    OutboxStatus,
    RoleAssignment,
    RoleCode,
    RoleScopeType,
    User,
)
from app.db.session import get_db_session
from app.db.tenant_context import set_platform_context
from app.main import create_app
from app.services.auth_service import AuthService
from app.services.email_delivery import SandboxEmailDeliveryProvider
from app.services.outbox_relay import (
    OutboxRelay,
    build_default_registry,
    get_outbox_status_counts,
    list_dead_letter_events,
    replay_dead_letter_event,
)
from app.services.password_service import PasswordService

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
        "delivery_encryption_key": base64.b64encode(os.urandom(32)).decode("ascii"),
    }
    params.update(overrides)
    return Settings(**params)  # type: ignore[arg-type]


def _run_selector(coro: object) -> None:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)  # type: ignore[arg-type]


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_pg_phase14_provisioning_imports_departments_and_rbac_boundaries() -> None:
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
                    original_commit = session.commit

                    async def _flush_only() -> None:
                        await session.flush()

                    async def _override_db() -> AsyncIterator[AsyncSession]:
                        yield session

                    session.commit = _flush_only  # type: ignore[method-assign]
                    application.dependency_overrides[get_db_session] = _override_db

                    # Seed College A, College B, College Admin A, T&P Officer A, Platform Admin
                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    col_a = College(code=f"IA-{tag}", slug=f"ia-{tag}", name="College A")
                    col_b = College(code=f"IB-{tag}", slug=f"ib-{tag}", name="College B")
                    admin_a = User(
                        email=f"admin-a-{tag}@example.edu",
                        full_name="Principal A",
                        password_hash=pw_svc.hash_password("Principal!2026"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    tpo_a = User(
                        email=f"tpo-a-{tag}@example.edu",
                        full_name="TPO A",
                        password_hash=pw_svc.hash_password("Officer!2026"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    plat_admin = User(
                        email=f"plat-{tag}@example.edu",
                        full_name="Platform Admin",
                        password_hash=pw_svc.hash_password("Platform!2026"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    session.add_all([col_a, col_b, admin_a, tpo_a, plat_admin])
                    await session.flush()

                    mem_adm = InstitutionalMembership(user_id=admin_a.id, tenant_id=col_a.id)
                    mem_tpo = InstitutionalMembership(user_id=tpo_a.id, tenant_id=col_a.id)
                    session.add_all([mem_adm, mem_tpo])
                    await session.flush()
                    session.add_all(
                        [
                            RoleAssignment(
                                user_id=admin_a.id,
                                role_code=RoleCode.COLLEGE_ADMIN.value,
                                scope_type=RoleScopeType.TENANT.value,
                                tenant_id=col_a.id,
                                membership_id=mem_adm.id,
                            ),
                            RoleAssignment(
                                user_id=tpo_a.id,
                                role_code=RoleCode.TP_OFFICER.value,
                                scope_type=RoleScopeType.TENANT.value,
                                tenant_id=col_a.id,
                                membership_id=mem_tpo.id,
                            ),
                            RoleAssignment(
                                user_id=plat_admin.id,
                                role_code=RoleCode.PLATFORM_SUPPORT_ADMIN.value,
                                scope_type=RoleScopeType.PLATFORM.value,
                            ),
                        ]
                    )
                    await session.flush()

                    _, adm_tok = await auth_svc.login(
                        session, email=admin_a.email, password="Principal!2026"
                    )
                    _, tpo_tok = await auth_svc.login(
                        session, email=tpo_a.email, password="Officer!2026"
                    )
                    _, plat_tok = await auth_svc.login(
                        session, email=plat_admin.email, password="Platform!2026"
                    )
                    adm_hdr = {"Authorization": f"Bearer {adm_tok.access_token}"}
                    tpo_hdr = {"Authorization": f"Bearer {tpo_tok.access_token}"}
                    plat_hdr = {"Authorization": f"Bearer {plat_tok.access_token}"}

                    async with application.router.lifespan_context(application):
                        transport = ASGITransport(app=application)
                        async with AsyncClient(
                            transport=transport, base_url="https://testserver"
                        ) as client:
                            # 1. T&P Officer denied from account provisioning (DEC-023)
                            r_tpo_deny = await client.post(
                                "/api/v1/institution/users",
                                headers=tpo_hdr,
                                json={
                                    "full_name": "Nope",
                                    "email": f"nope-{tag}@example.edu",
                                    "role_code": "student",
                                },
                            )
                            assert r_tpo_deny.status_code == 403

                            # 2. College Admin cannot target Tenant B
                            r_cross = await client.post(
                                "/api/v1/institution/departments",
                                headers={**adm_hdr, "X-Tenant-ID": str(col_b.id)},
                                json={"name": "Bad Dept", "code": "BAD"},
                            )
                            assert r_cross.status_code == 403

                            # 3. Department CRUD + duplicate reject + archive
                            r_dept = await client.post(
                                "/api/v1/institution/departments",
                                headers=adm_hdr,
                                json={"name": "Computer Engineering", "code": "cse"},
                            )
                            assert r_dept.status_code == 201
                            dept_id = r_dept.json()["id"]
                            assert r_dept.json()["code"] == "CSE"

                            r_dept_dup = await client.post(
                                "/api/v1/institution/departments",
                                headers=adm_hdr,
                                json={"name": "Duplicate", "code": "CSE"},
                            )
                            assert r_dept_dup.status_code == 409

                            # 4. Forbidden role assignments rejected
                            for bad_role in (
                                "platform_support_admin",
                                "university_admin",
                                "recruiter",
                            ):
                                r_bad_role = await client.post(
                                    "/api/v1/institution/users",
                                    headers=adm_hdr,
                                    json={
                                        "full_name": "Escalate",
                                        "email": f"esc-{bad_role}-{tag}@example.edu",
                                        "role_code": bad_role,
                                    },
                                )
                                assert r_bad_role.status_code == 403

                            # 5. Create individual college-connected student
                            stu_email = f"rahul-{tag}@example.edu"
                            r_stu = await client.post(
                                "/api/v1/institution/users",
                                headers=adm_hdr,
                                json={
                                    "full_name": "Rahul M",
                                    "email": stu_email,
                                    "role_code": "student",
                                    "department_code": "CSE",
                                    "institutional_identifier": f"STU-{tag}",
                                    "graduation_year": 2027,
                                },
                            )
                            assert r_stu.status_code == 201
                            stu_data = r_stu.json()
                            assert stu_data["delivery_status"] == "queued"
                            assert stu_data["user"]["account_status"] == "pending_activation"
                            assert stu_data["user"]["student_type"] == "college_connected"
                            assert "password_hash" not in r_stu.text
                            assert "token" not in r_stu.text
                            stu_id = stu_data["user"]["id"]

                            # 6. Duplicate email rejected
                            r_dup_email = await client.post(
                                "/api/v1/institution/users",
                                headers=adm_hdr,
                                json={
                                    "full_name": "Dup Rahul",
                                    "email": stu_email.upper(),
                                    "role_code": "student",
                                    "department_code": "CSE",
                                },
                            )
                            assert r_dup_email.status_code == 409

                            # 7. Resend activation invalidates prior unused token
                            r_resend = await client.post(
                                f"/api/v1/institution/users/{stu_id}/resend-activation",
                                headers=adm_hdr,
                            )
                            assert r_resend.status_code == 200
                            await set_platform_context(session)
                            act_tokens = list(
                                (
                                    await session.execute(
                                        select(ActivationToken).where(
                                            ActivationToken.user_id == stu_id
                                        )
                                    )
                                ).scalars()
                            )
                            assert len(act_tokens) == 2
                            assert sum(1 for t in act_tokens if t.invalidated_at is None) == 1

                            # 8. Bulk CSV preview rejects password column
                            r_bad_csv = await client.post(
                                "/api/v1/institution/imports/preview",
                                headers=adm_hdr,
                                files={
                                    "file": (
                                        "bad.csv",
                                        b"full_name,email,password\nA,a@b.edu,secret123\n",
                                        "text/csv",
                                    )
                                },
                            )
                            assert r_bad_csv.status_code == 400

                            # 9. Bulk CSV preview does NOT create users
                            csv_bytes = (
                                "full_name,email,institutional_identifier,"
                                "department_code,graduation_year,role_code\n"
                                f"Sneha K,sneha-{tag}@example.edu,ID1-{tag},CSE,2027,student\n"
                                f"Bad Dept,bad-{tag}@example.edu,ID2-{tag},NOPE,2027,student\n"
                            ).encode()
                            r_prev = await client.post(
                                "/api/v1/institution/imports/preview",
                                headers={**adm_hdr, "Idempotency-Key": f"imp-{tag}"},
                                files={"file": ("batch.csv", csv_bytes, "text/csv")},
                            )
                            assert r_prev.status_code == 201
                            batch = r_prev.json()
                            assert batch["total_rows"] == 2
                            assert batch["valid_rows"] == 1
                            assert batch["invalid_rows"] == 1
                            batch_id = batch["id"]

                            await set_platform_context(session)
                            assert (
                                await session.execute(
                                    select(User.id).where(User.email == f"sneha-{tag}@example.edu")
                                )
                            ).scalar_one_or_none() is None

                            # 10. Confirm creates valid row; repeat confirm is idempotent
                            r_conf1 = await client.post(
                                "/api/v1/institution/imports/confirm",
                                headers=adm_hdr,
                                json={"batch_id": batch_id},
                            )
                            assert r_conf1.status_code == 200
                            assert r_conf1.json()["created_rows"] == 1
                            assert r_conf1.json()["status"] == "completed_with_errors"

                            r_conf2 = await client.post(
                                "/api/v1/institution/imports/confirm",
                                headers=adm_hdr,
                                json={"batch_id": batch_id},
                            )
                            assert r_conf2.status_code == 200
                            assert r_conf2.json()["created_rows"] == 1

                            # 11. Bulk XLSX preview works live on Python 3.14.2
                            xlsx_data = _xlsx_bytes(
                                [
                                    ["full_name", "email", "department_code", "role_code"],
                                    ["Meera J", f"meera-{tag}@example.edu", "CSE", "mentor"],
                                ]
                            )
                            r_xlsx = await client.post(
                                "/api/v1/institution/imports/preview",
                                headers=adm_hdr,
                                files={
                                    "file": (
                                        "mentors.xlsx",
                                        xlsx_data,
                                        "application/vnd.openxmlformats-officedocument."
                                        "spreadsheetml.sheet",
                                    )
                                },
                            )
                            assert r_xlsx.status_code == 201
                            assert r_xlsx.json()["valid_rows"] == 1

                            # 12. Admin cannot suspend self; suspending TPO revokes TPO session
                            r_self_sus = await client.post(
                                f"/api/v1/institution/users/{admin_a.id}/suspend",
                                headers=adm_hdr,
                            )
                            assert r_self_sus.status_code == 403

                            r_sus_tpo = await client.post(
                                f"/api/v1/institution/users/{tpo_a.id}/suspend",
                                headers=adm_hdr,
                            )
                            assert r_sus_tpo.status_code == 200
                            assert (
                                await client.get("/api/v1/auth/me", headers=tpo_hdr)
                            ).status_code == 401

                            # 13. Ops outbox endpoints: College Admin denied, Platform Admin OK
                            assert (
                                await client.get("/api/v1/ops/outbox/status", headers=adm_hdr)
                            ).status_code == 403
                            r_ops = await client.get(
                                "/api/v1/ops/outbox/status", headers=plat_hdr
                            )
                            assert r_ops.status_code == 200
                            assert r_ops.json()["counts"]["pending"] >= 1

                            # 14. Verify NO plaintext tokens exist inside outbox payloads or audit
                            await set_platform_context(session)
                            outbox_rows = list(
                                (await session.execute(select(OutboxEvent))).scalars()
                            )
                            secret_rows = list(
                                (await session.execute(select(DeliverySecret))).scalars()
                            )
                            assert len(secret_rows) >= 2
                            assert any(
                                e.event_type == "auth.activation_email.requested"
                                for e in outbox_rows
                            )
                            for ev in outbox_rows:
                                assert "raw_token" not in ev.payload_json
                                assert "password" not in ev.payload_json

                            # 15. Outbox relay decrypts & delivers activation email via sandbox
                            registry = build_default_registry(settings, email_provider)
                            # Run handler directly inside this rolled-back tx for isolation
                            act_events = [
                                e
                                for e in outbox_rows
                                if e.event_type == "auth.activation_email.requested"
                            ]
                            handler = registry.get("auth.activation_email.requested")
                            assert handler is not None
                            await handler(session, act_events[-1])
                            assert len(email_provider.sent_messages) >= 1
                            delivered_tok = email_provider.sent_messages[-1].raw_token
                            assert len(delivered_tok) >= 40
                            # Ensure delivered raw token never appears in outbox or audit metadata
                            audit_meta = str(
                                [
                                    a.metadata_json
                                    for a in (
                                        await session.execute(select(AuditEvent))
                                    ).scalars()
                                ]
                            )
                            assert delivered_tok not in str([e.payload_json for e in outbox_rows])
                            assert delivered_tok not in audit_meta

                            # Archive department safely
                            r_arch = await client.post(
                                f"/api/v1/institution/departments/{dept_id}/archive",
                                headers=adm_hdr,
                            )
                            assert r_arch.status_code == 200
                            assert r_arch.json()["status"] == "archived"

                            # Dead-letter replay service check (inside same rolled-back tx)
                            act_events[0].status = OutboxStatus.DEAD_LETTER.value
                            await session.flush()
                            dls = await list_dead_letter_events(session)
                            assert any(d.id == act_events[0].id for d in dls)
                            replayed = await replay_dead_letter_event(
                                session, event_id=act_events[0].id, actor_user_id=plat_admin.id
                            )
                            assert replayed.status == OutboxStatus.PENDING.value
                            assert (await get_outbox_status_counts(session))["pending"] >= 1

                            relay_session_factory = async_sessionmaker(
                                bind=engine, class_=AsyncSession, expire_on_commit=False
                            )
                            _ = OutboxRelay(relay_session_factory, registry)

                    session.commit = original_commit  # type: ignore[method-assign]
                finally:
                    await outer_tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_provisioning_without_encryption_key_reports_unconfigured() -> None:
    settings = _test_settings(delivery_encryption_key=None)

    async def _body() -> None:
        engine = create_async_engine(settings.get_database_url(), pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        email_provider = SandboxEmailDeliveryProvider(app_env="test", capture_messages=False)
        application = create_app(settings, email_provider=email_provider)
        pw_svc = PasswordService(settings)
        auth_svc = AuthService(settings, pw_svc, email_provider)

        try:
            async with factory() as session:
                tx = await session.begin()
                try:
                    original_commit = session.commit

                    async def _flush_only() -> None:
                        await session.flush()

                    async def _override_db() -> AsyncIterator[AsyncSession]:
                        yield session

                    session.commit = _flush_only  # type: ignore[method-assign]
                    application.dependency_overrides[get_db_session] = _override_db

                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    col = College(code=f"NK-{tag}", slug=f"nk-{tag}", name="NoKey College")
                    admin = User(
                        email=f"nokey-adm-{tag}@example.edu",
                        full_name="NoKey Admin",
                        password_hash=pw_svc.hash_password("NoKeyAdmin!2026"),
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    session.add_all([col, admin])
                    await session.flush()
                    mem = InstitutionalMembership(user_id=admin.id, tenant_id=col.id)
                    session.add(mem)
                    await session.flush()
                    session.add(
                        RoleAssignment(
                            user_id=admin.id,
                            role_code=RoleCode.COLLEGE_ADMIN.value,
                            scope_type=RoleScopeType.TENANT.value,
                            tenant_id=col.id,
                            membership_id=mem.id,
                        )
                    )
                    await session.flush()
                    _, tok = await auth_svc.login(
                        session, email=admin.email, password="NoKeyAdmin!2026"
                    )
                    hdr = {"Authorization": f"Bearer {tok.access_token}"}

                    async with application.router.lifespan_context(application):
                        transport = ASGITransport(app=application)
                        async with AsyncClient(
                            transport=transport, base_url="https://testserver"
                        ) as client:
                            r = await client.post(
                                "/api/v1/institution/users",
                                headers=hdr,
                                json={
                                    "full_name": "Pending Student",
                                    "email": f"pending-{tag}@example.edu",
                                    "role_code": "student",
                                },
                            )
                            assert r.status_code == 201
                            assert r.json()["delivery_status"] == "unconfigured"

                    session.commit = original_commit  # type: ignore[method-assign]
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())
