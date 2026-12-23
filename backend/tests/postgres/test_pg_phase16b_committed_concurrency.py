"""Committed multi-connection PostgreSQL tests gated to a disposable test DB."""

from __future__ import annotations

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.tenant_context import (
    set_department_context,
    set_platform_context,
    set_tenant_context,
    set_user_context,
)
from app.services.audit_service import append_audit_event, verify_audit_chain

pytestmark = pytest.mark.postgres


def test_pg_transaction_local_rls_context_is_cleared_at_commit() -> None:
    async def body() -> None:
        test_url = os.getenv("CAMPUSPROOFIQ_TEST_DATABASE_URL")
        db_url = test_url or get_settings().get_database_url()
        if test_url and make_url(test_url).database != "campusproofiq_test":
            pytest.fail("Context-reset test refuses any test URL except campusproofiq_test.")
        engine = create_async_engine(db_url, pool_size=1)
        async with engine.connect() as connection:
            session = AsyncSession(bind=connection)
            if test_url:
                current_user = await session.scalar(text("SELECT current_user"))
                assert current_user == "campusproof_test_runtime"
            await set_user_context(session, uuid4(), tenant_id=uuid4())
            self_scope = await session.scalar(
                text("SELECT current_setting('app.scope', true)")
            )
            assert self_scope == "self"
            await set_department_context(
                session,
                tenant_id=uuid4(),
                department_id=uuid4(),
                actor_user_id=uuid4(),
            )
            scope = await session.scalar(text("SELECT current_setting('app.scope', true)"))
            assert scope == "department"
            await session.commit()
            cleared = await connection.scalar(
                text("SELECT COALESCE(current_setting('app.scope', true), '')")
            )
            department = await connection.scalar(
                text("SELECT COALESCE(current_setting('app.department_id', true), '')")
            )
            assert cleared == ""
            assert department == ""
            await session.close()
            async with engine.connect() as pooled_connection:
                pooled_scope = await pooled_connection.scalar(
                    text("SELECT COALESCE(current_setting('app.scope', true), '')")
                )
                pooled_department = await pooled_connection.scalar(
                    text("SELECT COALESCE(current_setting('app.department_id', true), '')")
                )
                assert pooled_scope == ""
                assert pooled_department == ""
        await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())


def test_pg_phase16b_concurrent_audit_appends_commit_without_lost_chain_events() -> None:
    """Use two independent connections; never run against the development DB."""
    raw_url = os.getenv("CAMPUSPROOFIQ_TEST_DATABASE_URL")
    tenant_raw = os.getenv("CAMPUSPROOFIQ_TEST_TENANT_ID")
    if not raw_url:
        pytest.skip("Set CAMPUSPROOFIQ_TEST_DATABASE_URL to the disposable test DB.")
    if not tenant_raw:
        pytest.skip("Set CAMPUSPROOFIQ_TEST_TENANT_ID to the seeded test tenant UUID.")
    if make_url(raw_url).database != "campusproofiq_test":
        pytest.fail("Concurrency test refuses any database except campusproofiq_test.")
    tenant_id = UUID(tenant_raw)

    async def body() -> None:
        engine = create_async_engine(raw_url, pool_size=2, max_overflow=0)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        run_id = uuid4().hex
        start = asyncio.Event()

        async with factory() as session:
            await set_platform_context(session)
            platform_head_before = await session.scalar(
                text("SELECT last_seq FROM audit_chain_heads WHERE chain_key = 'platform'")
            )
            await session.commit()

        async def append(index: int) -> None:
            async with factory() as session:
                await start.wait()
                if await session.scalar(text("SELECT current_user")) != "campusproof_test_runtime":
                    pytest.fail("Concurrency test must use campusproof_test_runtime.")
                await set_tenant_context(session, tenant_id)
                await append_audit_event(
                    session,
                    action="phase16b.concurrent_test",
                    resource_type="security_test",
                    resource_id=run_id,
                    # Omitting tenant_id exercises selection from the active
                    # transaction-local tenant context.
                    metadata={"run_id": run_id, "writer": index},
                )
                await session.commit()

        try:
            tasks = [asyncio.create_task(append(i)) for i in range(2)]
            start.set()
            await asyncio.gather(*tasks)
            async with factory() as session:
                if await session.scalar(text("SELECT current_user")) != "campusproof_test_runtime":
                    pytest.fail("Audit verification must use campusproof_test_runtime.")
                await set_tenant_context(session, tenant_id)
                count = await session.scalar(
                    text(
                        "SELECT count(*) FROM audit_events "
                        "WHERE resource_id = :run_id AND action = 'phase16b.concurrent_test'"
                    ),
                    {"run_id": run_id},
                )
                assert count == 2
                chain_rows = (
                    await session.execute(
                        text(
                            "SELECT DISTINCT chain_key, tenant_id FROM audit_events "
                            "WHERE resource_id = :run_id"
                        ),
                        {"run_id": run_id},
                    )
                ).all()
                assert len(chain_rows) == 1
                assert chain_rows[0].chain_key == f"tenant:{tenant_id}"
                assert chain_rows[0].tenant_id == tenant_id
                result = await verify_audit_chain(session, tenant_id=tenant_id)
                assert result.valid

            async with factory() as session:
                await set_platform_context(session)
                platform_head_after = await session.scalar(
                    text("SELECT last_seq FROM audit_chain_heads WHERE chain_key = 'platform'")
                )
                assert platform_head_after == platform_head_before
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())


def test_pg_platform_audit_append_requires_explicit_platform_context() -> None:
    raw_url = os.getenv("CAMPUSPROOFIQ_TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set CAMPUSPROOFIQ_TEST_DATABASE_URL to the disposable test DB.")
    if make_url(raw_url).database != "campusproofiq_test":
        pytest.fail("Platform audit test refuses any database except campusproofiq_test.")

    async def body() -> None:
        engine = create_async_engine(raw_url, pool_size=1, max_overflow=0)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        run_id = uuid4().hex
        try:
            async with factory() as session:
                current_user = await session.scalar(text("SELECT current_user"))
                assert current_user == "campusproof_test_runtime"
                with pytest.raises(
                    ValueError,
                    match="explicit platform or authorized university context",
                ):
                    await append_audit_event(
                        session,
                        action="phase16b.platform_context_required",
                        resource_type="security_test",
                        resource_id=run_id,
                    )
                await session.rollback()
                await set_platform_context(session)
                event = await append_audit_event(
                    session,
                    action="phase16b.platform_context_required",
                    resource_type="security_test",
                    resource_id=run_id,
                )
                assert event.chain_key == "platform"
                assert event.tenant_id is None
                await session.commit()
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())
