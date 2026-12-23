# DBA execution runbook — Phase 1.6B.1

This package provisions only new roles and `campusproofiq_test`. It does not alter the existing development database, `campusproof_app`, passwords, or ownership. Read and approve both SQL files before DBA execution.

## 1. Inspect and provision

Run from PowerShell with an authorized DBA connection (credentials supplied by the DBA client, never command-line text or source files):

```powershell
psql -X -v ON_ERROR_STOP=1 -d postgres -f backend/scripts/postgres/provision_campusproofiq_test.sql
```

The script fails closed if any named role has unexpected attributes/memberships or the test database exists with another owner. It creates `campusproof_migrator`, `campusproof_runtime`, and `campusproof_test_runtime` without passwords, all NOSUPERUSER/NOBYPASSRLS/NOCREATEDB/NOCREATEROLE/NOINHERIT. The DBA provisions credentials through the approved out-of-band secret process. No runtime role is granted membership in the migration role.

## 2. Migrate and grant

Use the migration-owner credential injected by the DBA to apply the current Alembic head to `campusproofiq_test`. Then execute:

```powershell
psql -X -v ON_ERROR_STOP=1 -d campusproofiq_test -f backend/scripts/postgres/grant_campusproof_runtime.sql
psql -X -v ON_ERROR_STOP=1 -d campusproofiq_test -f backend/scripts/postgres/seed_campusproofiq_test_rls.sql
```

The grants are explicit by table: append-only ledgers get SELECT/INSERT only, ordinary application tables receive only listed DML, and runtime receives no table/schema/database ownership or DDL. The script fails if sequences appear, requiring review. Runtime and test roles are scoped to the disposable database in this package.

## 3. Configure tests and run

Inject a test-only URL whose user is `campusproof_test_runtime` and database is exactly `campusproofiq_test` as `CAMPUSPROOFIQ_TEST_DATABASE_URL`. Set `CAMPUSPROOFIQ_TEST_TENANT_ID` to `a0000000-0000-4000-8000-000000000001`. Never print or commit the URL. Run:

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q tests/postgres/test_pg_phase16b_nonowner_rls.py tests/postgres/test_pg_phase16b_committed_concurrency.py
```

Both suites check the database name; the non-owner suite also asserts `current_user = campusproof_test_runtime`. They test department/tenant/self visibility, cross-scope writes, forced RLS metadata, and DDL/policy denial. Existing development tests still run separately using the local configuration and are not non-owner evidence.

## 4. Reset the disposable database

Audit events are append-only and cannot be deleted individually without breaking the evidence trail. After collecting test results, remove every fixture and audit row by dropping only the dedicated test database:

```powershell
psql -X -v ON_ERROR_STOP=1 -d postgres -f backend/scripts/postgres/reset_campusproofiq_test.sql
```

The reset script only targets the exact `campusproofiq_test` name and refuses an unexpected owner. Re-run provisioning to recreate a clean test DB. Do not substitute `campusproofiq`.

## Verification queries

The provisioning and grant scripts print/permit inspection of role flags and ownership. The DBA should also verify:

```sql
SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolbypassrls, rolinherit
FROM pg_roles
WHERE rolname IN ('campusproof_migrator','campusproof_runtime','campusproof_test_runtime');

SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY c.relname;

SELECT member.rolname AS member, granted.rolname AS granted_role
FROM pg_auth_members m JOIN pg_roles member ON member.oid=m.member
JOIN pg_roles granted ON granted.oid=m.roleid
WHERE member.rolname IN ('campusproof_runtime','campusproof_test_runtime')
   OR granted.rolname IN ('campusproof_runtime','campusproof_test_runtime');
```

Expected: all runtime flags false except `rolcanlogin`; test tables are owned by `campusproof_migrator`; all student tables show `relrowsecurity=true` and `relforcerowsecurity=true`; runtime roles have no role memberships. Any exception blocks test evidence pending review.

## Context trust limitation

RLS request context uses transaction-local custom PostgreSQL settings. Application code derives these from authenticated grants and does not accept request tenant/department IDs. A holder of the database runtime credential can issue arbitrary SQL and set custom GUCs directly; PostgreSQL GUCs alone cannot cryptographically prove the end-user identity. The test suite verifies isolation under correctly bound server contexts and DDL denial, not resilience to a fully compromised runtime credential. A database-verifiable signed-context design would require a separately reviewed security architecture before claiming that stronger property.
