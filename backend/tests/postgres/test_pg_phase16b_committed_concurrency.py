"""Committed multi-connection PostgreSQL tests gated to a disposable test DB."""

from __future__ import annotations

import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.tenant_context import (
    set_department_context,
    set_platform_context,
    set_user_context,
)
from app.services.audit_service import append_audit_event, verify_audit_chain

pytestmark = pytest.mark.postgres


def test_pg_transaction_local_rls_context_is_cleared_at_commit() -> None:
    async def body() -> None:
        engine = create_async_engine(get_settings().get_database_url(), pool_size=1)
        async with engine.connect() as connection:
            session = AsyncSession(bind=connection)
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
        await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())


def test_pg_phase16b_concurrent_audit_appends_commit_without_lost_chain_events() -> None:
    """Use two independent connections; never run against the development DB."""
    raw_url = os.getenv("CAMPUSPROOFIQ_TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set CAMPUSPROOFIQ_TEST_DATABASE_URL to the disposable test DB.")
    if make_url(raw_url).database != "campusproofiq_test":
        pytest.fail("Concurrency test refuses any database except campusproofiq_test.")

    async def body() -> None:
        engine = create_async_engine(raw_url, pool_size=2, max_overflow=0)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        run_id = uuid4().hex
        start = asyncio.Event()

        async def append(index: int) -> None:
            async with factory() as session:
                await start.wait()
                await set_platform_context(session)
                await append_audit_event(
                    session,
                    action="phase16b.concurrent_test",
                    resource_type="security_test",
                    resource_id=run_id,
                    metadata={"run_id": run_id, "writer": index},
                )
                await session.commit()

        try:
            tasks = [asyncio.create_task(append(i)) for i in range(2)]
            start.set()
            await asyncio.gather(*tasks)
            async with factory() as session:
                await set_platform_context(session)
                count = await session.scalar(
                    text(
                        "SELECT count(*) FROM audit_events "
                        "WHERE resource_id = :run_id AND action = 'phase16b.concurrent_test'"
                    ),
                    {"run_id": run_id},
                )
                assert count == 2
                result = await verify_audit_chain(session, tenant_id=None)
                assert result.valid
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())
