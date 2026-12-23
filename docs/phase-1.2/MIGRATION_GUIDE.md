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

## 3. DBA Role Separation and Disposable Test Database

Do not use the historical sample for role provisioning: broad `REASSIGN OWNED` and incomplete table grants are not a safe ownership migration plan. The reviewed staged package is under [`backend/scripts/postgres`](../../backend/scripts/postgres/): `provision_campusproofiq_test.sql` creates only new isolated roles and the disposable test database; after applying migrations as the migration owner, `grant_campusproof_runtime.sql` applies explicit table/function grants. `seed_campusproofiq_test_rls.sql` seeds fixed RLS fixtures. The reset script drops only the database with the expected name and owner.

The scripts do not change `campusproofiq`, `campusproof_app`, existing passwords, or existing ownership. A DBA must provision login credentials out-of-band, apply migrations using `campusproof_migrator`, then configure runtime/test URLs without committing them. Existing production ownership transfer requires a separate object inventory and approved cutover plan.

---

## 4. Environment File Resolution

`app.core.config.Settings` loads environment files in order (`repo_root/.env`, then `backend/.env`), with OS environment variables taking highest precedence. Both `.env` paths are ignored by Git.
