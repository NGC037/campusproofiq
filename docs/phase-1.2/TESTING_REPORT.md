# CampusProof IQ — Phase 1.2 Testing & Verification Report

> **Executed On:** `2026-12-23` (Windows 11 native)  
> **Runtime:** `Python 3.14.2`, `SQLAlchemy 2.0.59`, `psycopg 3.3.10`, `Alembic 1.20.1`, `PostgreSQL 18.3`  
> **Database Tested:** Local `campusproofiq` (`campusproof_app`, initially completely empty; `0` residual test rows after suite)

---

## 1. Automated Quality Gate Results

| Check | Command | Result |
|---|---|---|
| **Ruff** | `ruff check app tests migrations` | **`All checks passed!`** (`exit=0`) |
| **Mypy (strict)** | `mypy app migrations/env.py` | **`Success: no issues found in 26 source files`** (`exit=0`) |
| **Pytest (all)** | `pytest -v` | **`38 passed in 2.20s`** (`exit=0`, zero warnings) |
| **`pip check`** | `python -m pip check` | **`No broken requirements found.`** (`exit=0`) |
| **Alembic upgrade/downgrade** | `upgrade head` → inspect → `downgrade base` → `upgrade head` | **PASS** — head `0005_rls_and_tenant_isolation`; `downgrade base` left only `['alembic_version']` |

---

## 2. Test Breakdown by Category

### A. Unit Tests (`tests/unit/` — 26 tests, no DB required)
- `test_config.py` (10 passed): settings validation, `postgresql+psycopg://` enforcement, `SecretStr` masking, fail-fast `staging`/`production` rules.
- `test_errors.py` (4 passed): standardized envelope, validation input omitted, SQL/DSN hidden, stack trace hidden.
- `test_logging_redaction.py` (3 passed): JSON structured output, request ID injection, key/regex secret redaction.
- `test_audit_and_outbox_unit.py` (9 passed): metadata table set, **zero MFA columns**, exact 8 canonical roles, chain-key scoping, valid hash chain, modified-event detection, missing-event gap detection, head mismatch detection, bounded exponential backoff, error redaction/truncation.

### B. Stubbed API Tests (`tests/integration/` — 6 tests, test doubles)
- `test_health_and_app.py` (6 passed): liveness `200`, valid/invalid `X-Request-ID`, readiness `503` unconfigured, readiness `503` unavailable stub, readiness `200` ready stub.

### C. Live PostgreSQL 18.3 Integration Tests (`tests/postgres/` — 6 tests, REAL DB)
- `test_pg_live_readiness_endpoint` (**PASSED**): real `GET /api/v1/health/ready` → `200 OK` (`{"status":"ready","checks":{"database":"ok"}}`) over Psycopg 3 async + `SelectorEventLoop`.
- `test_pg_role_privileges_and_force_rls_enabled` (**PASSED**): verified `rolsuper=False`, `rolbypassrls=False`, and `relrowsecurity=True` + `relforcerowsecurity=True` on all 8 tables (`colleges`, `departments`, `institutional_memberships`, `role_assignments`, `student_profiles`, `audit_chain_heads`, `audit_events`, `outbox_events`).
- `test_pg_tenant_isolation_independent_students_and_constraints` (**PASSED**):
  - Tenant A sees only Tenant A rows (never Tenant B or independent students).
  - Cross-tenant `UPDATE` and `DELETE` affect `0` rows.
  - Platform role assignment (`tenant_id IS NULL`) invisible to Tenant A.
  - Missing/cleared RLS context returns `0` rows on `student_profiles` and `departments`.
  - Independent student self-scope (`app.user_id`) sees only own profile.
  - Case-insensitive email uniqueness (`uq_users_email_lower`) enforced.
  - `DEC-024` CHECK constraint rejects `college_connected` with `NULL tenant_id` and `independent` with non-`NULL tenant_id`.
  - Composite FK `(tenant_id, department_id)` rejects cross-tenant department assignment.
  - `NULLS NOT DISTINCT` unique index rejects duplicate active platform role assignments.
- `test_pg_pool_reuse_does_not_leak_tenant_context` (**PASSED**): single pooled connection (`pool_size=1, max_overflow=0`) retains zero `app.tenant_id` / `app.scope` after rollback.
- `test_pg_audit_append_only_triggers_and_hash_chain` (**PASSED**): append succeeds, secret metadata redacted, chain verifies `valid=True`, Tenant B cannot read Tenant A audit events, RLS blocks `UPDATE`/`DELETE` (`rowcount=0`), statement-level `TRUNCATE` raises `DBAPIError` (`append-only`), and both triggers confirmed in `pg_trigger`.
- `test_pg_outbox_atomicity_idempotency_retry_dlq_stale_and_skip_locked` (**PASSED**): rollback leaves zero rows, duplicate `idempotency_key` deduplicates, **2-connection concurrent `FOR UPDATE SKIP LOCKED` claiming** returns disjoint event IDs, error redaction works, stale claim recovers, retry transitions to `dead_letter` at `max_attempts`, and `processed` succeeds.

---

## 3. Defects Discovered & Fixed During Live PostgreSQL Testing

1. **Identity-map stale read in `outbox_service.py`:** `claim_outbox_events()` updated `attempt_count` via SQL CTE, so a subsequent `mark_outbox_failed()` in the same session read stale ORM state unless `populate_existing=True` was applied. **Fixed** in both `claim_outbox_events()` and `mark_outbox_failed()`.
2. **`backend/.env` discovery in `app/core/config.py`:** Updated `env_file` tuple to load `(_REPO_ROOT / ".env", _BACKEND_ROOT / ".env")` so local `backend/.env` works seamlessly.
3. **Audit test savepoint handling:** Trigger-raised exception aborted the savepoint; switched to explicit `sp.rollback()`.

---

## 4. Not Yet Executed (Transparent Gaps / Deferred)

- **Multi-connection committed concurrent `audit_events` stress test:** Not executed against `campusproofiq` to avoid leaving permanent synthetic rows blocked from deletion by the append-only trigger (and `campusproof_app` lacks `CREATEDB`). Execute against a dedicated disposable `campusproofiq_test` database once provisioned by a DBA (see `MIGRATION_GUIDE.md`).
- **Non-owner runtime role DDL denial test:** Current local `campusproof_app` owns `campusproofiq` (`rolcreaterole=False`). Once `campusproof_migrator` owns the schema and `campusproof_app` is stripped of ownership/DDL privileges, verify `ALTER TABLE ... DISABLE ROW LEVEL SECURITY` and `DROP POLICY` fail with `insufficient_privilege`.
