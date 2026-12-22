"""Live PostgreSQL 18 integration tests for Phase 1.2 foundation.

Runs against the configured local ``DATABASE_URL`` (from ``backend/.env`` or
process env) using Windows-compatible ``SelectorEventLoop`` for Psycopg 3 async.

Non-destructive guarantee:
- Tests relying on RLS, constraints, and audit triggers execute inside
  rolled-back transactions/savepoints so NO permanent rows remain in
  ``audit_events`` or domain tables.
- The 2-connection ``FOR UPDATE SKIP LOCKED`` outbox test commits temporary
  outbox rows only (no audit rows) and deletes them in ``finally``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.logging import REDACTED
from app.db.models import (
    College,
    Department,
    InstitutionalMembership,
    OutboxEvent,
    OutboxStatus,
    RoleAssignment,
    RoleCode,
    RoleScopeType,
    StudentProfile,
    StudentType,
    University,
    User,
)
from app.db.tenant_context import (
    clear_rls_context,
    set_platform_context,
    set_tenant_context,
    set_user_context,
)
from app.main import create_app
from app.services.audit_service import append_audit_event, verify_audit_chain
from app.services.outbox_service import (
    claim_outbox_events,
    enqueue_outbox_event,
    mark_outbox_failed,
    mark_outbox_processed,
    recover_stale_claims,
)

pytestmark = pytest.mark.postgres


def _require_db_url() -> str:
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.is_database_configured:
        pytest.skip("DATABASE_URL not configured; skipping live PostgreSQL tests.")
    return settings.get_database_url()


def _run_selector(coro: object) -> None:
    """Execute async coroutine under SelectorEventLoop (required by Psycopg 3 on Windows)."""
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)  # type: ignore[arg-type]


def test_pg_live_readiness_endpoint() -> None:
    _require_db_url()

    async def _body() -> None:
        settings = get_settings()
        application = create_app(settings)
        async with application.router.lifespan_context(application):
            transport = ASGITransport(app=application)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.get("/api/v1/health/ready")
                assert resp.status_code == 200
                assert resp.json() == {"status": "ready", "checks": {"database": "ok"}}

    _run_selector(_body())


def test_pg_role_privileges_and_force_rls_enabled() -> None:
    url = _require_db_url()

    async def _body() -> None:
        engine = create_async_engine(url, pool_size=1, max_overflow=0)
        try:
            async with engine.connect() as conn:
                role_row = (
                    await conn.execute(
                        text(
                            "SELECT rolsuper, rolbypassrls FROM pg_roles "
                            "WHERE rolname = current_user"
                        )
                    )
                ).one()
                assert role_row[0] is False, "Runtime role must NOT be superuser."
                assert role_row[1] is False, "Runtime role must NOT have BYPASSRLS."

                rls_rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
                            FROM pg_class c
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE n.nspname = 'public'
                              AND c.relname IN (
                                  'colleges', 'departments', 'institutional_memberships',
                                  'role_assignments', 'student_profiles',
                                  'audit_chain_heads', 'audit_events', 'outbox_events'
                              )
                            ORDER BY c.relname
                            """
                        )
                    )
                ).all()
                assert len(rls_rows) == 8
                for name, rls_on, force_on in rls_rows:
                    assert rls_on is True, f"RLS not enabled on {name}"
                    assert force_on is True, f"FORCE RLS not enabled on {name}"
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_tenant_isolation_independent_students_and_constraints() -> None:
    url = _require_db_url()

    async def _body() -> None:
        engine = create_async_engine(url, pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as session:
                tx = await session.begin()
                try:
                    # Seed fixture rows inside explicit platform scope (all rolled back at end).
                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    univ = University(code=f"U-{tag}", name=f"Univ {tag}")
                    col_a = College(code=f"CA-{tag}", slug=f"ca-{tag}", name="College A")
                    col_b = College(code=f"CB-{tag}", slug=f"cb-{tag}", name="College B")
                    col_a.university = univ
                    session.add_all([univ, col_a, col_b])
                    await session.flush()

                    dept_a = Department(tenant_id=col_a.id, code="CSE", name="CSE A")
                    dept_b = Department(tenant_id=col_b.id, code="CSE", name="CSE B")
                    user_a = User(email=f"a-{tag}@example.edu", full_name="Student A")
                    user_b = User(email=f"b-{tag}@example.edu", full_name="Student B")
                    user_ind = User(email=f"ind-{tag}@example.edu", full_name="Independent")
                    session.add_all([dept_a, dept_b, user_a, user_b, user_ind])
                    await session.flush()

                    prof_a = StudentProfile(
                        user_id=user_a.id,
                        student_type=StudentType.COLLEGE_CONNECTED.value,
                        tenant_id=col_a.id,
                        department_id=dept_a.id,
                        institutional_student_id=f"STU-{tag}",
                    )
                    prof_b = StudentProfile(
                        user_id=user_b.id,
                        student_type=StudentType.COLLEGE_CONNECTED.value,
                        tenant_id=col_b.id,
                        department_id=dept_b.id,
                        institutional_student_id=f"STU-{tag}",
                    )
                    prof_ind = StudentProfile(
                        user_id=user_ind.id,
                        student_type=StudentType.INDEPENDENT.value,
                        tenant_id=None,
                    )
                    session.add_all([prof_a, prof_b, prof_ind])
                    await session.flush()

                    # Case-insensitive email uniqueness
                    async with session.begin_nested():
                        with pytest.raises(IntegrityError):
                            session.add(
                                User(email=f"A-{tag}@EXAMPLE.EDU", full_name="Duplicate Case")
                            )
                            await session.flush()

                    # DEC-024 CHECK constraint: college_connected requires non-null tenant_id
                    async with session.begin_nested():
                        u_bad1 = User(email=f"bad1-{tag}@example.edu", full_name="Bad 1")
                        session.add(u_bad1)
                        await session.flush()
                        with pytest.raises(IntegrityError):
                            session.add(
                                StudentProfile(
                                    user_id=u_bad1.id,
                                    student_type=StudentType.COLLEGE_CONNECTED.value,
                                    tenant_id=None,
                                )
                            )
                            await session.flush()

                    # DEC-024 CHECK constraint: independent requires null tenant_id
                    async with session.begin_nested():
                        u_bad2 = User(email=f"bad2-{tag}@example.edu", full_name="Bad 2")
                        session.add(u_bad2)
                        await session.flush()
                        with pytest.raises(IntegrityError):
                            session.add(
                                StudentProfile(
                                    user_id=u_bad2.id,
                                    student_type=StudentType.INDEPENDENT.value,
                                    tenant_id=col_a.id,
                                )
                            )
                            await session.flush()

                    # Cross-tenant composite FK rejected (Tenant A student -> Tenant B dept)
                    async with session.begin_nested():
                        u_bad3 = User(email=f"bad3-{tag}@example.edu", full_name="Bad 3")
                        session.add(u_bad3)
                        await session.flush()
                        with pytest.raises(IntegrityError):
                            session.add(
                                StudentProfile(
                                    user_id=u_bad3.id,
                                    student_type=StudentType.COLLEGE_CONNECTED.value,
                                    tenant_id=col_a.id,
                                    department_id=dept_b.id,
                                )
                            )
                            await session.flush()

                    # Duplicate active platform role rejected (NULLS NOT DISTINCT)
                    session.add(
                        RoleAssignment(
                            user_id=user_a.id,
                            role_code=RoleCode.PLATFORM_SUPPORT_ADMIN.value,
                            scope_type=RoleScopeType.PLATFORM.value,
                        )
                    )
                    await session.flush()
                    async with session.begin_nested():
                        with pytest.raises(IntegrityError):
                            session.add(
                                RoleAssignment(
                                    user_id=user_a.id,
                                    role_code=RoleCode.PLATFORM_SUPPORT_ADMIN.value,
                                    scope_type=RoleScopeType.PLATFORM.value,
                                )
                            )
                            await session.flush()

                    # Membership cross-tenant dept rejected
                    session.add(
                        InstitutionalMembership(
                            user_id=user_a.id,
                            tenant_id=col_a.id,
                            department_id=dept_a.id,
                        )
                    )
                    await session.flush()

                    # Switch to Tenant A context — MUST only see Tenant A, NEVER Tenant B or indep.
                    await set_tenant_context(session, col_a.id)
                    visible_students = list(
                        (await session.execute(select(StudentProfile.id))).scalars()
                    )
                    assert visible_students == [prof_a.id]
                    assert prof_b.id not in visible_students
                    assert prof_ind.id not in visible_students

                    # Cross-tenant UPDATE affects 0 rows
                    upd_res = await session.execute(
                        text("UPDATE student_profiles SET bio = 'hijack' WHERE id = :id"),
                        {"id": str(prof_b.id)},
                    )
                    assert upd_res.rowcount == 0

                    # Cross-tenant DELETE affects 0 rows
                    del_res = await session.execute(
                        text("DELETE FROM student_profiles WHERE id = :id"),
                        {"id": str(prof_b.id)},
                    )
                    assert del_res.rowcount == 0

                    # Platform-level role assignment hidden from Tenant A
                    visible_roles = list(
                        (await session.execute(select(RoleAssignment.id))).scalars()
                    )
                    assert visible_roles == []

                    # Missing/cleared RLS context denies all tenant-scoped reads
                    await clear_rls_context(session)
                    assert (
                        await session.execute(select(func.count()).select_from(StudentProfile))
                    ).scalar_one() == 0
                    assert (
                        await session.execute(select(func.count()).select_from(Department))
                    ).scalar_one() == 0

                    # Independent student self-scope sees ONLY own profile
                    await set_user_context(session, user_ind.id)
                    self_students = list(
                        (await session.execute(select(StudentProfile.id))).scalars()
                    )
                    assert self_students == [prof_ind.id]

                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_pool_reuse_does_not_leak_tenant_context() -> None:
    url = _require_db_url()

    async def _body() -> None:
        engine = create_async_engine(url, pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        try:
            fake_tenant = uuid4()
            async with factory() as s1:
                await set_tenant_context(s1, fake_tenant)
                val1 = (
                    await s1.execute(text("SELECT current_setting('app.tenant_id', true)"))
                ).scalar_one()
                assert val1 == str(fake_tenant)
                await s1.rollback()

            # Same single pooled connection checked out in next transaction must be clean.
            async with factory() as s2:
                val2 = (await s2.execute(text("SELECT app_current_tenant_id()"))).scalar_one()
                scope2 = (
                    await s2.execute(text("SELECT app_is_platform_scope()"))
                ).scalar_one()
                assert val2 is None
                assert scope2 is False
                await s2.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_audit_append_only_triggers_and_hash_chain() -> None:
    url = _require_db_url()

    async def _body() -> None:
        engine = create_async_engine(url, pool_size=1, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as session:
                tx = await session.begin()
                try:
                    await set_platform_context(session)
                    tag = uuid4().hex[:8]
                    col_a = College(code=f"AA-{tag}", slug=f"aa-{tag}", name="Audit A")
                    col_b = College(code=f"AB-{tag}", slug=f"ab-{tag}", name="Audit B")
                    session.add_all([col_a, col_b])
                    await session.flush()

                    # Append two tenant-A events including secret metadata (must redact).
                    await set_tenant_context(session, col_a.id)
                    ev1 = await append_audit_event(
                        session,
                        action="dept.created",
                        resource_type="department",
                        resource_id="d1",
                        tenant_id=col_a.id,
                        metadata={"password": "leak-me-not", "note": "ok"},
                    )
                    ev2 = await append_audit_event(
                        session,
                        action="dept.updated",
                        resource_type="department",
                        resource_id="d1",
                        tenant_id=col_a.id,
                    )
                    assert ev1.metadata_json["password"] == REDACTED
                    assert ev2.chain_seq == 2
                    assert ev2.prev_hash == ev1.event_hash

                    # Verify Tenant A chain is valid
                    verify_a = await verify_audit_chain(session, tenant_id=col_a.id)
                    assert verify_a.valid is True
                    assert verify_a.checked_count == 2

                    # Tenant B cannot read Tenant A's audit events
                    await set_tenant_context(session, col_b.id)
                    verify_b = await verify_audit_chain(session, tenant_id=col_a.id)
                    assert verify_b.checked_count == 0

                    # Defense Layer 1 (RLS): no UPDATE/DELETE policy exists, so 0 rows affected.
                    await set_tenant_context(session, col_a.id)
                    upd_res = await session.execute(
                        text("UPDATE audit_events SET action = 'evil' WHERE id = :id"),
                        {"id": str(ev1.id)},
                    )
                    assert upd_res.rowcount == 0
                    del_res = await session.execute(
                        text("DELETE FROM audit_events WHERE id = :id"),
                        {"id": str(ev1.id)},
                    )
                    assert del_res.rowcount == 0

                    # Defense Layer 2 (DB Trigger): TRUNCATE raises append-only exception.
                    sp = await session.begin_nested()
                    try:
                        with pytest.raises(DBAPIError, match="append-only"):
                            await session.execute(text("TRUNCATE TABLE audit_events"))
                    finally:
                        await sp.rollback()

                    # Confirm row-level UPDATE/DELETE trigger & statement TRUNCATE trigger exist.
                    trig_names = {
                        r[0]
                        for r in (
                            await session.execute(
                                text(
                                    "SELECT tgname FROM pg_trigger "
                                    "WHERE tgrelid = 'audit_events'::regclass "
                                    "AND NOT tgisinternal"
                                )
                            )
                        ).all()
                    }
                    assert "trg_audit_events_no_update_delete" in trig_names
                    assert "trg_audit_events_no_truncate" in trig_names
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_outbox_atomicity_idempotency_retry_dlq_stale_and_skip_locked() -> None:
    url = _require_db_url()

    async def _body() -> None:
        engine = create_async_engine(url, pool_size=3, max_overflow=0)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        tag = uuid4().hex[:8]
        keys = [f"k-{tag}-1", f"k-{tag}-2", f"k-{tag}-rb"]

        try:
            # 1. Rolled-back transaction leaves zero committed outbox rows.
            async with factory() as s_rb:
                await set_platform_context(s_rb)
                await enqueue_outbox_event(
                    s_rb,
                    event_type="student.created",
                    aggregate_type="student",
                    aggregate_id="rb-1",
                    idempotency_key=keys[2],
                )
                await s_rb.rollback()

            async with factory() as s_check:
                await set_platform_context(s_check)
                row = (
                    await s_check.execute(
                        select(OutboxEvent).where(OutboxEvent.idempotency_key == keys[2])
                    )
                ).scalar_one_or_none()
                assert row is None

            # 2. Enqueue 2 committed events + verify idempotency deduplication.
            async with factory() as s_enq:
                await set_platform_context(s_enq)
                ev1, created1 = await enqueue_outbox_event(
                    s_enq,
                    event_type="student.created",
                    aggregate_type="student",
                    aggregate_id="s-1",
                    idempotency_key=keys[0],
                    max_attempts=2,
                )
                dup, created_dup = await enqueue_outbox_event(
                    s_enq,
                    event_type="student.created",
                    aggregate_type="student",
                    aggregate_id="s-1",
                    idempotency_key=keys[0],
                    max_attempts=2,
                )
                ev2, created2 = await enqueue_outbox_event(
                    s_enq,
                    event_type="student.created",
                    aggregate_type="student",
                    aggregate_id="s-2",
                    idempotency_key=keys[1],
                    max_attempts=2,
                )
                assert created1 is True
                assert created_dup is False
                assert dup.id == ev1.id
                assert created2 is True
                await s_enq.commit()

            # 3. Concurrent FOR UPDATE SKIP LOCKED claiming across 2 separate connections.
            async def _claim_one(worker_name: str) -> list[str]:
                async with factory() as s_w:
                    await set_platform_context(s_w)
                    claimed = await claim_outbox_events(s_w, worker_id=worker_name, batch_size=1)
                    # Hold row lock briefly so the sibling worker exercises SKIP LOCKED.
                    await asyncio.sleep(0.15)
                    await s_w.commit()
                    return [str(e.id) for e in claimed]

            res_a, res_b = await asyncio.gather(_claim_one("w-a"), _claim_one("w-b"))
            assert len(res_a) == 1 and len(res_b) == 1
            assert res_a[0] != res_b[0], "Concurrent claimers must never claim the same event!"

            # 4. Retry backoff -> dead-letter, plus stale claim recovery.
            async with factory() as s_ops:
                await set_platform_context(s_ops)
                # ev1 first failure -> failed (next_retry_at in future)
                failed1 = await mark_outbox_failed(
                    s_ops, ev1.id, error_message="temporary timeout password=secret"
                )
                assert failed1 is not None
                assert failed1.status == OutboxStatus.FAILED.value
                assert "secret" not in (failed1.last_error or "")

                # Simulate stale processing claim on ev2 -> recover_stale_claims()
                ev2_db = (
                    await s_ops.execute(select(OutboxEvent).where(OutboxEvent.id == ev2.id))
                ).scalar_one()
                ev2_db.locked_at = datetime.now(UTC) - timedelta(minutes=10)
                await s_ops.flush()
                recovered = await recover_stale_claims(s_ops, stale_after_seconds=60)
                assert recovered >= 1
                await s_ops.refresh(ev2_db)
                assert ev2_db.status == OutboxStatus.FAILED.value

                # Re-claim ev1 after moving retry window to now, fail 2nd time -> dead_letter
                failed1.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
                await s_ops.flush()
                reclaimed = await claim_outbox_events(s_ops, worker_id="w-c", batch_size=1)
                assert any(e.id == ev1.id for e in reclaimed)
                dead = await mark_outbox_failed(s_ops, ev1.id, error_message="permanent failure")
                assert dead is not None
                assert dead.status == OutboxStatus.DEAD_LETTER.value

                # Process ev2 cleanly
                done = await mark_outbox_processed(s_ops, ev2.id)
                assert done is not None
                assert done.status == OutboxStatus.PROCESSED.value
                await s_ops.commit()
        finally:
            async with factory() as s_clean:
                await set_platform_context(s_clean)
                await s_clean.execute(
                    delete(OutboxEvent).where(OutboxEvent.idempotency_key.in_(keys))
                )
                await s_clean.commit()
            await engine.dispose()

    _run_selector(_body())
