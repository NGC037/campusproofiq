"""RLS and DDL checks that must run as campusproof_test_runtime."""

from __future__ import annotations

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.models.student_domain import StudentAcademicRecord
from app.db.models.students import StudentProfile
from app.db.tenant_context import set_department_context, set_tenant_context, set_user_context

pytestmark = pytest.mark.postgres

TENANT_A = UUID("a0000000-0000-4000-8000-000000000001")
TENANT_B = UUID("a0000000-0000-4000-8000-000000000002")
DEPARTMENT_A1 = UUID("a1000000-0000-4000-8000-000000000001")
USER_STUDENT_A = UUID("a2000000-0000-4000-8000-000000000001")
USER_INDEPENDENT = UUID("a2000000-0000-4000-8000-000000000003")
USER_PROBE = UUID("a2000000-0000-4000-8000-000000000005")
PROFILE_A1 = UUID("a3000000-0000-4000-8000-000000000001")
PROFILE_A2 = UUID("a3000000-0000-4000-8000-000000000002")
PROFILE_B = UUID("a3000000-0000-4000-8000-000000000003")
PROFILE_INDEPENDENT = UUID("a3000000-0000-4000-8000-000000000004")
ACADEMIC_A1 = UUID("a4000000-0000-4000-8000-000000000001")
ACADEMIC_A2 = UUID("a4000000-0000-4000-8000-000000000002")
ACADEMIC_B = UUID("a4000000-0000-4000-8000-000000000003")
ACADEMIC_INDEPENDENT = UUID("a4000000-0000-4000-8000-000000000004")


def test_pg_phase16b_nonowner_rls_isolation_and_ddl_denial() -> None:
    raw_url = os.getenv("CAMPUSPROOFIQ_TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set CAMPUSPROOFIQ_TEST_DATABASE_URL after DBA provisioning and seeding.")
    if make_url(raw_url).database != "campusproofiq_test":
        pytest.fail("Non-owner test refuses any database except campusproofiq_test.")

    async def body() -> None:
        engine = create_async_engine(raw_url, pool_size=2, max_overflow=0)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with factory() as session:
                current_user = await session.scalar(text("SELECT current_user"))
                assert current_user == "campusproof_test_runtime"
                role_flags = (
                    await session.execute(
                        text(
                            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, "
                            "rolreplication, rolinherit FROM pg_roles WHERE rolname=current_user"
                        )
                    )
                ).one()
                assert not any(role_flags)
                flags = list(
                    (
                        await session.execute(
                            text(
                                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                                "pg_get_userbyid(c.relowner) AS owner "
                                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                                "WHERE n.nspname='public' AND c.relname = ANY(:names)"
                            ),
                            {
                                "names": [
                                    "student_profiles",
                                    "student_academic_records",
                                    "student_career_preferences",
                                    "student_skills",
                                    "student_portfolio_records",
                                    "student_consents",
                                    "student_professional_links",
                                    "student_section_completions",
                                ]
                            },
                        )
                    ).all()
                )
                assert len(flags) == 8
                assert all(row.relrowsecurity and row.relforcerowsecurity for row in flags)
                assert all(row.owner != current_user for row in flags)

                await set_tenant_context(session, TENANT_A)
                tenant_a_profiles = list(
                    (
                        await session.execute(
                            select(StudentProfile.id).order_by(StudentProfile.id)
                        )
                    ).scalars()
                )
                assert tenant_a_profiles == [PROFILE_A1, PROFILE_A2]

                await set_department_context(
                    session,
                    tenant_id=TENANT_A,
                    department_id=DEPARTMENT_A1,
                    actor_user_id=USER_STUDENT_A,
                )
                department_profiles = list(
                    (
                        await session.execute(
                            select(StudentProfile.id).order_by(StudentProfile.id)
                        )
                    ).scalars()
                )
                assert department_profiles == [PROFILE_A1]
                department_academics = list(
                    (
                        await session.execute(
                            select(StudentAcademicRecord.id).order_by(StudentAcademicRecord.id)
                        )
                    ).scalars()
                )
                assert department_academics == [ACADEMIC_A1]

            async with factory() as session:
                await set_user_context(session, USER_STUDENT_A, tenant_id=TENANT_A)
                assert list(
                    (await session.execute(select(StudentProfile.id))).scalars()
                ) == [PROFILE_A1]
                assert list(
                    (await session.execute(select(StudentAcademicRecord.id))).scalars()
                ) == [ACADEMIC_A1]

            async with factory() as session:
                await set_user_context(session, USER_INDEPENDENT)
                assert list(
                    (await session.execute(select(StudentProfile.id))).scalars()
                ) == [PROFILE_INDEPENDENT]
                assert list(
                    (await session.execute(select(StudentAcademicRecord.id))).scalars()
                ) == [ACADEMIC_INDEPENDENT]

            async with factory() as session:
                await set_tenant_context(session, TENANT_B)
                assert list(
                    (await session.execute(select(StudentProfile.id))).scalars()
                ) == [PROFILE_B]

            async def expect_denied(
                statement: str, params: dict[str, object] | None = None
            ) -> None:
                async with factory() as session:
                    with pytest.raises(DBAPIError):
                        await session.execute(text(statement), params or {})
                    await session.rollback()

            async with factory() as session:
                await set_department_context(
                    session,
                    tenant_id=TENANT_A,
                    department_id=DEPARTMENT_A1,
                    actor_user_id=USER_STUDENT_A,
                )
                with pytest.raises(DBAPIError):
                    session.add(
                        StudentAcademicRecord(
                            student_profile_id=PROFILE_A2,
                            tenant_id=TENANT_A,
                            qualification="Cross department",
                            institution_name="Security fixture",
                        )
                    )
                    await session.flush()
                await session.rollback()

            async with factory() as session:
                await set_tenant_context(session, TENANT_A)
                with pytest.raises(DBAPIError):
                    session.add(
                        StudentProfile(
                            id=uuid4(),
                            user_id=USER_PROBE,
                            student_type="college_connected",
                            tenant_id=TENANT_B,
                        )
                    )
                    await session.flush()
                await session.rollback()

            await expect_denied("ALTER TABLE student_profiles DISABLE ROW LEVEL SECURITY")
            await expect_denied(
                "ALTER POLICY student_profiles_isolation ON student_profiles USING (true)"
            )
            await expect_denied("TRUNCATE TABLE student_profiles")
            await expect_denied(
                "DROP TRIGGER trg_student_consents_append_only ON student_consents"
            )
            await expect_denied("CREATE TABLE public.runtime_ddl_probe (id integer)")
        finally:
            await engine.dispose()

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(body())
