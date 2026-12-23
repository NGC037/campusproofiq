# Phase 1.6B Security Testing Report

**Environment:** local PostgreSQL 18.3; development DB `campusproofiq`; current role `campusproof_app` (object owner). Migration head after changes: `0015_student_self_rls`.

## Completed

- Department RLS context and policies applied to student profile and all seven student-domain child tables.
- Department A mentor vs Department B student API and direct RLS assertions added to PostgreSQL integration coverage. These execute as owner and validate policy logic only.
- Student self scope is now explicitly `self`, preventing it from being mistaken for tenant-wide scope in the student policies.
- A regression found during live verification was fixed in 0015: connected student self-updates are allowed only when student type and tenant remain consistent.
- A PostgreSQL test verified self/department scope binding and that transaction-local GUCs clear at commit.
- Catalog inspection confirms ENABLE and FORCE RLS on `student_profiles` and all seven student-domain tables, with one ALL policy per table.
- Alembic metadata drift reconciled against the inspected applied schema; `alembic check` is clean.
- Local migration 0014 upgrade succeeded. Migration round-trip and full quality gates are recorded in the final report.
- Database role/ownership inventory and secret handling reviewed without changing roles or credentials.
- Exact DBA provisioning, grants, fixed RLS fixtures and reset scripts are prepared in `backend/scripts/postgres/` and documented in `DBA_EXECUTION_RUNBOOK.md`; none were executed because current role lacks authority.
- A gated non-owner test now covers tenant, department, student-self and independent-self reads; cross-tenant and cross-department write denials; RLS/FORCE/ownership flags; and ALTER TABLE/ALTER POLICY/CREATE TABLE denial.

## Blocked / skipped

- Non-owner RLS and DDL-denial tests: skipped because there is no dedicated runtime role and current application login owns the objects. Do not count owner tests as non-owner proof.
- Committed multi-connection tests: gated audit concurrency skipped because `campusproofiq_test` is absent and current role lacks cluster CREATEDB. The test refuses other database names and requires the non-owner test login.
- Concurrent consent/config/auth/provisioning/outbox/student mutation scenarios: not run without the isolated DB and non-owner test runtime.
- Exhaustive sequence/function ACL inventory requires DBA execution; read-only role, membership, ownership and database/schema CREATE inventory was obtained.

## Quality gates

- Ruff: passed.
- Strict Mypy: passed (57 source files).
- `pip check`: passed (no broken requirements).
- Full pytest: 98 passed; non-owner and committed two-connection tests are skipped pending DBA setup; 1 pytest cache warning.
- Alembic current: `0015_student_self_rls`; migration downgrade/upgrade round-trip passed; `alembic check`: no new upgrade operations detected.
- Git whitespace check: passed. `.env`, `backend/.env`, and `.venv` are ignored.
- Secret-pattern scan of changed implementation/migration/test files: no credential patterns found.

## Residual boundary

Custom transaction-local GUC context is set only by server code in normal request handling. A principal holding the runtime database credential can set custom GUCs in arbitrary SQL; RLS using app context is not a defense against a fully compromised runtime credential. Role separation and network/credential controls remain required.

The runtime can also set `app.scope`/tenant/department GUC values with arbitrary SQL. Therefore normal-path RLS policy behavior and DDL denial are testable with the proposed runtime role, but the stronger requirement to prevent context manipulation by a compromised runtime credential remains unresolved. A signed/database-verifiable context needs a separate security design; Phase 1.6B must not be called production-verified until that boundary and non-owner tests are addressed.
