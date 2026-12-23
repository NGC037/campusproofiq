"""Live PostgreSQL coverage for configuration persistence and governance RLS."""

from __future__ import annotations

import asyncio
import base64
import os
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError
from app.db.models.enums import AccountStatus
from app.db.models.governance import ConfigurationDefinition
from app.db.models.hierarchy import College, University
from app.db.models.identity import User
from app.db.tenant_context import set_platform_context, set_tenant_context, set_university_context
from app.services.governance_service import resolve_configuration, write_configuration

pytestmark = pytest.mark.postgres


def _test_settings() -> Settings:
    get_settings.cache_clear()
    base = get_settings()
    if not base.is_database_configured:
        pytest.skip("DATABASE_URL not configured; skipping live PostgreSQL tests.")
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=base.get_database_url(),
        delivery_encryption_key=base64.b64encode(os.urandom(32)).decode("ascii"),
    )


def _run(coro: object) -> None:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)  # type: ignore[arg-type]


def test_pg_configuration_versions_inheritance_conflicts_and_rls() -> None:
    settings = _test_settings()

    async def body() -> None:
        engine = create_async_engine(settings.get_database_url(), pool_size=1, max_overflow=0)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                await session.begin()
                try:
                    await set_platform_context(session)
                    suffix = uuid4().hex
                    university = University(code=f"U-{suffix}", name="Test University")
                    college_a = College(code=f"A-{suffix}", slug=f"a-{suffix}", name="A")
                    college_b = College(code=f"B-{suffix}", slug=f"b-{suffix}", name="B")
                    actor = User(
                        email=f"governance-{suffix}@example.edu",
                        full_name="Governance Test Actor",
                        password_hash=None,
                        account_status=AccountStatus.ACTIVE.value,
                    )
                    session.add_all([university, college_a, college_b, actor])
                    await session.flush()
                    college_a.university_id = university.id
                    college_b.university_id = university.id
                    definition = ConfigurationDefinition(
                        key=f"test.{suffix}",
                        data_type="integer",
                        description="Test setting",
                        allowed_scopes=["platform", "university", "tenant"],
                        default_value=3,
                        validation_schema={"minimum": 1, "maximum": 10},
                        tenant_overrides_allowed=True,
                        sensitive=False,
                        approval_required=False,
                        restart_required=False,
                        deprecated=False,
                    )
                    session.add(definition)
                    await session.flush()
                    await write_configuration(
                        session,
                        key=definition.key,
                        scope_type="platform",
                        scope_id=None,
                        value=4,
                        actor_user_id=actor.id,
                        reason="platform baseline",
                        expected_version=0,
                    )
                    await set_university_context(session, university.id, actor_user_id=actor.id)
                    await write_configuration(
                        session,
                        key=definition.key,
                        scope_type="university",
                        scope_id=university.id,
                        value=5,
                        actor_user_id=actor.id,
                        reason="university override",
                        expected_version=0,
                    )
                    await set_tenant_context(session, college_a.id)
                    await write_configuration(
                        session,
                        key=definition.key,
                        scope_type="tenant",
                        scope_id=college_a.id,
                        value=7,
                        actor_user_id=actor.id,
                        reason="tenant override",
                        expected_version=0,
                        tenant_id=college_a.id,
                    )
                    value, scope, version = await resolve_configuration(
                        session,
                        key=definition.key,
                        scopes={"university": university.id, "tenant": college_a.id},
                    )
                    assert (value, scope, version) == (7, "tenant", 1)
                    with pytest.raises(ConflictError):
                        await write_configuration(
                            session,
                            key=definition.key,
                            scope_type="tenant",
                            scope_id=college_a.id,
                            value=8,
                            actor_user_id=actor.id,
                            reason="stale update",
                            expected_version=0,
                            tenant_id=college_a.id,
                        )
                    await set_tenant_context(session, college_b.id)
                    value, scope, version = await resolve_configuration(
                        session,
                        key=definition.key,
                        scopes={"university": university.id, "tenant": college_b.id},
                    )
                    assert (value, scope, version) == (5, "university", 1)
                finally:
                    await session.rollback()
        finally:
            await engine.dispose()

    _run(body())
