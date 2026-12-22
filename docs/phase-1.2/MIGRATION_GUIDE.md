# CampusProof IQ — Alembic Migration & Database Role Guide

> **Phase:** 1.2 — PostgreSQL 18.3 Migration Operations & Role Separation  
> **Driver:** Synchronous Psycopg 3 (`postgresql+psycopg://`) via `backend/migrations/env.py`

---

## 1. Revision History

| Revision | Revises | Scope |
|---|---|---|
| `0001_institutional_hierarchy` | *(base)* | `universities`, `colleges`, `departments` (+ composite unique `(tenant_id, id)`) |
| `0002_identity_and_roles` | `0001` | `roles` (seeded w/ 8 roles), `users`, `institutional_memberships`, `role_assignments` (`NULLS NOT DISTINCT`) |
| `0003_student_profiles` | `0002` | `student_profiles` + `DEC-024` CHECK constraint & composite dept FK |
| `0004_audit_and_outbox` | `0003` | `audit_chain_heads`, `audit_events` (+ append-only triggers), `outbox_events` |
| `0005_rls_and_tenant_isolation` | `0004` | Fail-closed RLS helper functions + `ENABLE` & `FORCE ROW LEVEL SECURITY` + policies on 8 tables |

---

## 2. Running Migrations (Native Windows 11)

Ensure `backend\.env` (or root `.env`) contains your `DATABASE_URL=postgresql+psycopg://...` and `.venv` is activated:

```bat
cd backend
..\.venv\Scripts\python.exe -m alembic current
..\.venv\Scripts\python.exe -m alembic upgrade head
```

Rollback one logical revision (test on disposable DB before production!):

```bat
..\.venv\Scripts\python.exe -m alembic downgrade -1
```

> **Note:** On **production** databases containing live data, avoid destructive `downgrade` operations; prefer forward-fix expand-and-contract migrations.

---

## 3. Recommended Production / Staging Role Separation SQL (Execute as DBA / Superuser)

The local development role `campusproof_app` currently has `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`, **but owns the `campusproofiq` database**. For strict production role separation (and creating a disposable `campusproofiq_test` DB), a DBA/superuser should run SQL equivalent to the following (replace placeholders locally — **never commit passwords**):

```sql
-- 1. Create dedicated schema/migration owner role
CREATE ROLE campusproof_migrator LOGIN PASSWORD '<STRONG_MIGRATOR_PASSWORD>'
    NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

-- 2. Transfer ownership of database and public schema to migrator
ALTER DATABASE campusproofiq OWNER TO campusproof_migrator;
ALTER SCHEMA public OWNER TO campusproof_migrator;

-- 3. (If tables already exist) Reassign object ownership to migrator
REASSIGN OWNED BY campusproof_app TO campusproof_migrator;

-- 4. Lock down runtime role (campusproof_app) privileges
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM campusproof_app;
GRANT USAGE ON SCHEMA public TO campusproof_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON
    universities, colleges, departments, users,
    institutional_memberships, role_assignments,
    student_profiles, audit_chain_heads, outbox_events
TO campusproof_app;

GRANT SELECT ON roles TO campusproof_app;

-- Append-only: INSERT + SELECT ONLY on audit_events!
REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM campusproof_app;
GRANT SELECT, INSERT ON audit_events TO campusproof_app;

-- Helper functions execution
GRANT EXECUTE ON FUNCTION app_current_tenant_id(), app_current_user_id(), app_is_platform_scope()
TO campusproof_app;

-- 5. Optional disposable test database for CI / committed concurrency tests
CREATE DATABASE campusproofiq_test OWNER campusproof_migrator;
```

After separating roles, run `alembic upgrade head` using **`campusproof_migrator`**, and run the FastAPI application using **`campusproof_app`**.

---

## 4. Environment File Resolution

`app.core.config.Settings` loads environment files in order (`repo_root/.env`, then `backend/.env`), with OS environment variables taking highest precedence. Both `.env` paths are ignored by Git.
