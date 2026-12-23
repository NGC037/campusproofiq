"""Live PostgreSQL 18 integration tests for Phase 1.6 Student Domain.

Non-destructive guarantee:
- All tests run inside an outer PostgreSQL transaction rolled back in ``finally``
  so zero synthetic rows remain in ``campusproofiq`` dev DB.
"""

from __future__ import annotations

import asyncio
import base64
import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db.models import (
    AccountStatus,
    College,
    Department,
    InstitutionalMembership,
    MasterDataCategory,
    MasterDataEntry,
    RoleAssignment,
    RoleCode,
    RoleScopeType,
    StudentAcademicRecord,
    StudentProfile,
    StudentType,
    User,
)
from app.db.session import get_db_session
from app.db.tenant_context import (
    set_department_context,
    set_platform_context,
    set_tenant_context,
)
from app.main import create_app
from app.services.audit_service import verify_audit_chain
from app.services.auth_service import AuthService
from app.services.email_delivery import SandboxEmailDeliveryProvider
from app.services.governance_service import write_configuration
from app.services.password_service import PasswordService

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


def _run_selector(coro: object) -> None:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)  # type: ignore[arg-type]


async def _seed_user_with_role(
    session: AsyncSession,
    pw_svc: PasswordService,
    *,
    email: str,
    full_name: str,
    password: str,
    role_code: RoleCode,
    scope_type: RoleScopeType,
    tenant_id=None,
    department_id=None,
    company_ref_id=None,
) -> User:
    user = User(
        email=email,
        full_name=full_name,
        password_hash=pw_svc.hash_password(password),
        account_status=AccountStatus.ACTIVE.value,
    )
    session.add(user)
    await session.flush()

    membership_id = None
    if tenant_id is not None:
        mem = InstitutionalMembership(
            user_id=user.id,
            tenant_id=tenant_id,
            department_id=department_id,
        )
        session.add(mem)
        await session.flush()
        membership_id = mem.id

    session.add(
        RoleAssignment(
            user_id=user.id,
            role_code=role_code.value,
            scope_type=scope_type.value,
            tenant_id=tenant_id,
            department_id=department_id if scope_type == RoleScopeType.DEPARTMENT else None,
            membership_id=membership_id,
            company_ref_id=company_ref_id,
        )
    )
    await session.flush()
    return user


def test_pg_student_full_profile_academics_skills_portfolio_completeness_and_history() -> None:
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
                    college = College(code=f"ST-{tag}", slug=f"st-{tag}", name="Student College")
                    session.add(college)
                    await session.flush()

                    dept = Department(tenant_id=college.id, name="Computer Engg", code="CSE")
                    session.add(dept)
                    await session.flush()

                    # Look up seeded 'skill' master data category & add a skill entry
                    skill_cat = (
                        await session.execute(
                            select(MasterDataCategory).where(MasterDataCategory.code == "skill")
                        )
                    ).scalar_one()
                    py_skill = MasterDataEntry(
                        category_id=skill_cat.id,
                        scope_type="platform",
                        scope_id=None,
                        code=f"python-{tag}",
                        display_name="Python",
                        active=True,
                        sort_order=1,
                        metadata_json={},
                    )
                    session.add(py_skill)
                    await session.flush()

                    stu_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"stu-{tag}@example.edu",
                        full_name="Asha Student",
                        password="StudentPass!2026",
                        role_code=RoleCode.STUDENT,
                        scope_type=RoleScopeType.TENANT,
                        tenant_id=college.id,
                        department_id=dept.id,
                    )
                    stu_profile = StudentProfile(
                        user_id=stu_user.id,
                        student_type=StudentType.COLLEGE_CONNECTED.value,
                        tenant_id=college.id,
                        department_id=dept.id,
                        institutional_student_id=f"STU-{tag}",
                    )
                    session.add(stu_profile)
                    await session.flush()

                    _, stu_tok = await auth_svc.login(
                        session, email=stu_user.email, password="StudentPass!2026"
                    )
                    hdr = {"Authorization": f"Bearer {stu_tok.access_token}"}

                    async with application.router.lifespan_context(application):
                        transport = ASGITransport(app=application)
                        async with AsyncClient(
                            transport=transport, base_url="https://testserver"
                        ) as client:
                            # 1. Read own profile (completeness starts at 0%)
                            r0 = await client.get("/api/v1/students/me/profile", headers=hdr)
                            assert r0.status_code == 200
                            assert r0.json()["completeness"]["overall_percentage"] == 0

                            # 2. Mass assignment rejected
                            r_ma = await client.patch(
                                "/api/v1/students/me/personal",
                                headers=hdr,
                                json={"display_name": "Asha", "tenant_id": str(uuid4())},
                            )
                            assert r_ma.status_code == 422

                            # 3. Update personal info + academic summary
                            r_p = await client.patch(
                                "/api/v1/students/me/personal",
                                headers=hdr,
                                json={
                                    "display_name": "Asha Patil",
                                    "city": "Mumbai",
                                    "country_code": "in",
                                },
                            )
                            assert r_p.status_code == 200
                            assert r_p.json()["country_code"] == "IN"
                            stale_ts = r_p.json()["updated_at"]

                            r_as = await client.patch(
                                "/api/v1/students/me/academic-summary",
                                headers=hdr,
                                json={"graduation_year": 2027},
                            )
                            assert r_as.status_code == 200

                            # Optimistic concurrency conflict using stale updated_at
                            r_conf = await client.patch(
                                "/api/v1/students/me/personal",
                                headers=hdr,
                                json={
                                    "city": "Pune",
                                    "expected_updated_at": stale_ts,
                                },
                            )
                            assert r_conf.status_code == 409

                            # 4. Links validated via Phase 1.5 dynamic config
                            r_bad_link = await client.put(
                                "/api/v1/students/me/links",
                                headers=hdr,
                                json={"kind": "blocked_site", "url": "https://example.com"},
                            )
                            assert r_bad_link.status_code == 400
                            r_good_link = await client.put(
                                "/api/v1/students/me/links",
                                headers=hdr,
                                json={"kind": "github", "url": "https://github.com/asha"},
                            )
                            assert r_good_link.status_code == 200

                            # 5. Academic record create -> update -> verify student_provided
                            r_ac = await client.post(
                                "/api/v1/students/me/academics",
                                headers=hdr,
                                json={
                                    "qualification": "B.E. Computer Engineering",
                                    "institution_name": "VPP College",
                                    "department_id": str(dept.id),
                                    "score": 8.9,
                                    "grading_scale": "CGPA-10",
                                },
                            )
                            assert r_ac.status_code == 201
                            assert r_ac.json()["verification_status"] == "student_provided"

                            # 6. Career preferences
                            r_car = await client.put(
                                "/api/v1/students/me/career-preferences",
                                headers=hdr,
                                json={
                                    "preferred_roles": ["Backend Engineer"],
                                    "full_time_interested": True,
                                },
                            )
                            assert r_car.status_code == 200

                            # 7. Dynamic skill claim (starts in claimed state)
                            r_sk = await client.post(
                                "/api/v1/students/me/skills",
                                headers=hdr,
                                json={"skill_entry_id": str(py_skill.id), "proficiency": 4},
                            )
                            assert r_sk.status_code == 201
                            assert r_sk.json()["state"] == "claimed"

                            # 8. Portfolio project + achievement
                            r_proj = await client.post(
                                "/api/v1/students/me/portfolio",
                                headers=hdr,
                                json={
                                    "record_type": "project",
                                    "title": "Placement Portal",
                                    "is_team": False,
                                    "technologies": ["Python", "FastAPI"],
                                    "external_url": "https://github.com/asha/portal",
                                },
                            )
                            assert r_proj.status_code == 201
                            assert r_proj.json()["verification_status"] == "student_provided"

                            # Unbacked evidence references fail closed (no evidence system exists).
                            r_evidence = await client.post(
                                "/api/v1/students/me/academics",
                                headers=hdr,
                                json={
                                    "qualification": "B.E.",
                                    "institution_name": "Student College",
                                    "evidence_reference_id": str(uuid4()),
                                },
                            )
                            assert r_evidence.status_code == 400
                            assert (
                                r_evidence.json()["error"]["code"]
                                == "EVIDENCE_REFERENCE_UNAVAILABLE"
                            )

                            # 9. Completeness should now be 100%
                            r_comp = await client.get(
                                "/api/v1/students/me/completeness", headers=hdr
                            )
                            assert r_comp.status_code == 200
                            assert r_comp.json()["overall_percentage"] == 100

                            # 10. Override completeness config at tenant scope -> reflected live!
                            await set_tenant_context(session, college.id)
                            await write_configuration(
                                session,
                                key="student.profile.completeness",
                                scope_type="tenant",
                                scope_id=college.id,
                                value={
                                    "sections": {
                                        "personal": {
                                            "weight": 50,
                                            "required": ["display_name", "bio"],
                                        },
                                        "skills": {
                                            "weight": 50,
                                            "required": ["claimed_skill"],
                                        },
                                    }
                                },
                                actor_user_id=stu_user.id,
                                reason="Require bio at tenant",
                                expected_version=0,
                                tenant_id=college.id,
                            )
                            r_comp2 = await client.get(
                                "/api/v1/students/me/completeness", headers=hdr
                            )
                            assert r_comp2.status_code == 200
                            assert r_comp2.json()["overall_percentage"] == 50
                            assert r_comp2.json()["config_scope"] == "tenant"

                            # 11. Profile history & audit hash chain intact
                            r_hist = await client.get("/api/v1/students/me/history", headers=hdr)
                            assert r_hist.status_code == 200
                            assert r_hist.json()["total"] >= 5

                            await set_tenant_context(session, college.id)
                            res = await verify_audit_chain(session, tenant_id=college.id)
                            assert res.valid, res.reason

                    session.commit = original_commit  # type: ignore[method-assign]
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())


def test_pg_student_rls_independent_isolation_consent_and_cross_tenant_denial() -> None:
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
                    col_a = College(code=f"CA-{tag}", slug=f"ca-{tag}", name="College A")
                    col_b = College(code=f"CB-{tag}", slug=f"cb-{tag}", name="College B")
                    session.add_all([col_a, col_b])
                    await session.flush()
                    dept_a = Department(tenant_id=col_a.id, name="Department A", code="DA")
                    dept_b = Department(tenant_id=col_a.id, name="Department B", code="DB")
                    session.add_all([dept_a, dept_b])
                    await session.flush()

                    # College A student + T&P officer
                    stu_a_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"stua-{tag}@example.edu",
                        full_name="Student A",
                        password="Password!2026",
                        role_code=RoleCode.STUDENT,
                        scope_type=RoleScopeType.TENANT,
                        tenant_id=col_a.id,
                    )
                    stu_a_prof = StudentProfile(
                        user_id=stu_a_user.id,
                        student_type=StudentType.COLLEGE_CONNECTED.value,
                        tenant_id=col_a.id,
                        department_id=dept_a.id,
                    )
                    stu_b_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"stub-{tag}@example.edu",
                        full_name="Student B",
                        password="Password!2026",
                        role_code=RoleCode.STUDENT,
                        scope_type=RoleScopeType.TENANT,
                        tenant_id=col_a.id,
                    )
                    stu_b_prof = StudentProfile(
                        user_id=stu_b_user.id,
                        student_type=StudentType.COLLEGE_CONNECTED.value,
                        tenant_id=col_a.id,
                        department_id=dept_b.id,
                    )
                    mentor = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"mentor-{tag}@example.edu",
                        full_name="Department A Mentor",
                        password="Password!2026",
                        role_code=RoleCode.MENTOR,
                        scope_type=RoleScopeType.DEPARTMENT,
                        tenant_id=col_a.id,
                        department_id=dept_a.id,
                    )
                    tpo_a = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"tpoa-{tag}@example.edu",
                        full_name="TPO A",
                        password="Password!2026",
                        role_code=RoleCode.TP_OFFICER,
                        scope_type=RoleScopeType.TENANT,
                        tenant_id=col_a.id,
                    )
                    # College B admin
                    adm_b = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"admb-{tag}@example.edu",
                        full_name="Admin B",
                        password="Password!2026",
                        role_code=RoleCode.COLLEGE_ADMIN,
                        scope_type=RoleScopeType.TENANT,
                        tenant_id=col_b.id,
                    )
                    # Independent adult student
                    ind_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"ind-{tag}@example.edu",
                        full_name="Independent Student",
                        password="Password!2026",
                        role_code=RoleCode.STUDENT,
                        scope_type=RoleScopeType.SELF,
                    )
                    ind_prof = StudentProfile(
                        user_id=ind_user.id,
                        student_type=StudentType.INDEPENDENT.value,
                        tenant_id=None,
                    )
                    # Independent minor student
                    minor_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"minor-{tag}@example.edu",
                        full_name="Minor Student",
                        password="Password!2026",
                        role_code=RoleCode.STUDENT,
                        scope_type=RoleScopeType.SELF,
                    )
                    minor_prof = StudentProfile(
                        user_id=minor_user.id,
                        student_type=StudentType.INDEPENDENT.value,
                        tenant_id=None,
                        is_minor=True,
                    )
                    # Recruiter user
                    rec_user = await _seed_user_with_role(
                        session,
                        pw_svc,
                        email=f"rec-{tag}@example.edu",
                        full_name="Recruiter",
                        password="Password!2026",
                        role_code=RoleCode.RECRUITER,
                        scope_type=RoleScopeType.COMPANY,
                        company_ref_id=uuid4(),
                    )
                    session.add_all([stu_a_prof, stu_b_prof, ind_prof, minor_prof])
                    await session.flush()
                    session.add_all(
                        [
                            StudentAcademicRecord(
                                student_profile_id=stu_a_prof.id,
                                tenant_id=col_a.id,
                                qualification="A",
                                institution_name="College A",
                            ),
                            StudentAcademicRecord(
                                student_profile_id=stu_b_prof.id,
                                tenant_id=col_a.id,
                                qualification="B",
                                institution_name="College A",
                            ),
                        ]
                    )
                    await session.flush()

                    _, stu_a_tok = await auth_svc.login(
                        session, email=stu_a_user.email, password="Password!2026"
                    )
                    _, tpo_a_tok = await auth_svc.login(
                        session, email=tpo_a.email, password="Password!2026"
                    )
                    _, mentor_tok = await auth_svc.login(
                        session, email=mentor.email, password="Password!2026"
                    )
                    _, adm_b_tok = await auth_svc.login(
                        session, email=adm_b.email, password="Password!2026"
                    )
                    _, ind_tok = await auth_svc.login(
                        session, email=ind_user.email, password="Password!2026"
                    )
                    _, minor_tok = await auth_svc.login(
                        session, email=minor_user.email, password="Password!2026"
                    )
                    _, rec_tok = await auth_svc.login(
                        session, email=rec_user.email, password="Password!2026"
                    )

                    ind_hdr = {"Authorization": f"Bearer {ind_tok.access_token}"}
                    minor_hdr = {"Authorization": f"Bearer {minor_tok.access_token}"}
                    tpo_a_hdr = {"Authorization": f"Bearer {tpo_a_tok.access_token}"}
                    mentor_hdr = {"Authorization": f"Bearer {mentor_tok.access_token}"}
                    adm_b_hdr = {"Authorization": f"Bearer {adm_b_tok.access_token}"}
                    stu_a_hdr = {"Authorization": f"Bearer {stu_a_tok.access_token}"}
                    rec_hdr = {"Authorization": f"Bearer {rec_tok.access_token}"}

                    async with application.router.lifespan_context(application):
                        transport = ASGITransport(app=application)
                        async with AsyncClient(
                            transport=transport, base_url="https://testserver"
                        ) as client:
                            # 1. Independent student creates academic record & consent
                            r_ind_ac = await client.post(
                                "/api/v1/students/me/academics",
                                headers=ind_hdr,
                                json={
                                    "qualification": "B.Sc.",
                                    "institution_name": "Open Univ",
                                },
                            )
                            assert r_ind_ac.status_code == 201

                            # Cannot set recruiter_discoverable without consent
                            r_vis_no = await client.put(
                                "/api/v1/students/me/visibility",
                                headers=ind_hdr,
                                json={"profile_visibility": "recruiter_discoverable"},
                            )
                            assert r_vis_no.status_code == 400

                            # Grant consent -> enable visibility -> withdraw -> auto-downgrades!
                            r_c1 = await client.post(
                                "/api/v1/students/me/consents",
                                headers=ind_hdr,
                                json={"purpose": "recruiter_discovery", "status": "granted"},
                            )
                            assert r_c1.status_code == 201
                            consent_id = r_c1.json()["id"]

                            r_vis_ok = await client.put(
                                "/api/v1/students/me/visibility",
                                headers=ind_hdr,
                                json={"profile_visibility": "recruiter_discoverable"},
                            )
                            assert r_vis_ok.status_code == 200
                            assert r_vis_ok.json()["profile_visibility"] == "recruiter_discoverable"

                            r_c2 = await client.post(
                                "/api/v1/students/me/consents",
                                headers=ind_hdr,
                                json={"purpose": "recruiter_discovery", "status": "withdrawn"},
                            )
                            assert r_c2.status_code == 201
                            r_vis_after = await client.get(
                                "/api/v1/students/me/visibility", headers=ind_hdr
                            )
                            assert r_vis_after.json()["profile_visibility"] == "private"

                            # 2. Minor blocked from external discovery consent
                            r_minor = await client.post(
                                "/api/v1/students/me/consents",
                                headers=minor_hdr,
                                json={"purpose": "recruiter_discovery", "status": "granted"},
                            )
                            assert r_minor.status_code == 403

                            # 3. Cross-tenant & independent student access boundaries
                            # TPO A CAN read College A student
                            assert (
                                await client.get(
                                    f"/api/v1/students/{stu_a_prof.id}/profile",
                                    headers=tpo_a_hdr,
                                )
                            ).status_code == 200
                            assert (
                                await client.get(
                                    f"/api/v1/students/{stu_a_prof.id}/profile",
                                    headers=mentor_hdr,
                                )
                            ).status_code == 200
                            assert (
                                await client.get(
                                    f"/api/v1/students/{stu_b_prof.id}/profile",
                                    headers=mentor_hdr,
                                )
                            ).status_code == 403
                            # TPO A CANNOT read independent student
                            assert (
                                await client.get(
                                    f"/api/v1/students/{ind_prof.id}/profile",
                                    headers=tpo_a_hdr,
                                )
                            ).status_code == 403
                            # Admin B CANNOT read College A student
                            assert (
                                await client.get(
                                    f"/api/v1/students/{stu_a_prof.id}/profile",
                                    headers=adm_b_hdr,
                                )
                            ).status_code == 403
                            # Student A CANNOT read independent student
                            assert (
                                await client.get(
                                    f"/api/v1/students/{ind_prof.id}/profile",
                                    headers=stu_a_hdr,
                                )
                            ).status_code == 403
                            # Recruiter CANNOT read College A or independent student unrestricted
                            assert (
                                await client.get(
                                    f"/api/v1/students/{stu_a_prof.id}/profile",
                                    headers=rec_hdr,
                                )
                            ).status_code == 403

                            # 4. Direct PG RLS: Department A cannot see Department B student rows.
                            await set_tenant_context(session, col_a.id)
                            await set_department_context(
                                session,
                                tenant_id=col_a.id,
                                department_id=dept_a.id,
                                actor_user_id=mentor.id,
                            )
                            visible_profiles = list(
                                (
                                    await session.execute(
                                        select(StudentProfile).where(
                                            StudentProfile.id.in_(
                                                [stu_a_prof.id, stu_b_prof.id]
                                            )
                                        )
                                    )
                                ).scalars()
                            )
                            assert [row.id for row in visible_profiles] == [stu_a_prof.id]
                            seen_acad = list(
                                (await session.execute(select(StudentAcademicRecord))).scalars()
                            )
                            assert [row.student_profile_id for row in seen_acad] == [stu_a_prof.id]
                            sp_dept_write = await session.begin_nested()
                            session.add(
                                StudentAcademicRecord(
                                    student_profile_id=stu_b_prof.id,
                                    tenant_id=col_a.id,
                                    qualification="Unauthorized",
                                    institution_name="College A",
                                )
                            )
                            with pytest.raises(
                                DBAPIError,
                                match="row-level security|tenant does not match student profile",
                            ):
                                await session.flush()
                            await sp_dept_write.rollback()

                            # 5. Append-only trigger rejects consent UPDATE/DELETE
                            await set_platform_context(session)
                            sp = await session.begin_nested()
                            with pytest.raises(DBAPIError, match="append-only"):
                                await session.execute(
                                    text("DELETE FROM student_consents WHERE id = :id"),
                                    {"id": consent_id},
                                )
                            await sp.rollback()

                    session.commit = original_commit  # type: ignore[method-assign]
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    _run_selector(_body())
