# CampusProof IQ — Phase 1.4 Testing Report

> **Executed On:** `2026-12-23` (Windows 11 native)  
> **Runtime:** `Python 3.14.2`, `SQLAlchemy 2.0.59`, `psycopg 3.3.10`, `Alembic 1.20.1`, `cryptography 51.0.1`, `openpyxl 3.1.5`, `python-multipart 0.0.37`, `PostgreSQL 18.3`  
> **Migration Head:** `0007_provisioning_and_delivery`

---

## 1. Automated Quality Gates

| Gate | Command | Result |
|---|---|---|
| Ruff lint | `ruff check app tests migrations` | `All checks passed!` (`exit=0`) |
| Mypy strict | `mypy app migrations/env.py` | `Success: no issues found in 47 source files` (`exit=0`) |
| Full Pytest suite | `pytest -v` | **`68 passed in 9.43s`** (`exit=0`, **0 warnings**) |
| Dependency check | `python -m pip check` | `No broken requirements found.` (`exit=0`) |
| Outbox CLI smoke check | `python -m app.workers.outbox_relay --once` | `claimed=0, processed=0, failed=0, recovered_stale=0` (`exit=0`) |
| Alembic round-trip (`0007`) | `upgrade head` → inspect RLS/policies → `downgrade -1` → `upgrade head` | `0007_provisioning_and_delivery (head)` (`PASS`) |
| Dev DB cleanliness | Row count across all `19` public tables | `{'alembic_version': 1, 'roles': 8}` (**0 synthetic rows**) |
| Secret & exclusion scan | Regex scan across Phase 1.4 code/migrations/tests/docs | `0` secrets; `0` MFA/Docker/Redis/Celery/broker references |
| Git ignore check | `git check-ignore -v backend/.env .env .venv` | All 3 ignored by `.gitignore` (`PASS`) |

---

## 2. Test Coverage Breakdown (68 Total)

### Unit Tests — No DB Required (51 tests)
- Retained Phase 1.1–1.3: `test_config.py` (10), `test_errors.py` (4), `test_logging_redaction.py` (3), `test_audit_and_outbox_unit.py` (9), `test_auth_unit.py` (13).
- New Phase 1.4 (`test_phase14_unit.py` — 12 tests):
  - AES-256-GCM round-trip & AAD tamper rejection
  - Safe failure when `DELIVERY_ENCRYPTION_KEY` is unconfigured
  - Key validation rejecting invalid base64 / wrong byte length
  - CSV parsing, filename traversal stripping, and formula-injection detection
  - `.xlsx` parsing smoke test on Python 3.14.2 (`openpyxl 3.1.5`)
  - Forbidden header rejection (`password`, `password_hash`, `tenant_id`, `token`)
  - Unknown columns, oversized payload, and macro-enabled workbook rejection
  - Default outbox handler registry coverage

### Stubbed API Tests — Test Doubles (6 tests)
- `test_health_and_app.py` (6 passed).

### Live PostgreSQL 18.3 Integration Tests — REAL DB (11 tests)
- Retained Phase 1.2 (`test_pg_phase12_integration.py` — 6 tests).
- Retained Phase 1.3 (`test_pg_phase13_auth.py` — 3 tests; httpx cookie warning eliminated via `client.cookies.clear()` + explicit `Cookie` header on reuse test).
- New Phase 1.4 (`test_pg_phase14_institution.py` — 2 tests):
  1. `test_pg_phase14_provisioning_imports_departments_and_rbac_boundaries` (**PASSED**): `tp_officer` denied provisioning/department endpoints (`403`); department create/update/list/archive (`200`); individual provisioning (`pending_activation`, zero password); CSV preview writes zero users; `partial_success` confirm + idempotent re-confirm; cross-tenant suspension denied (`403`); suspension immediately invalidates active access token (`401`); `/api/v1/ops/outbox/status` denied to college admin (`403`), allowed to platform admin (`200`); zero plaintext raw tokens in outbox payloads or audit metadata; outbox activation handler decrypts AES-256-GCM envelope and dispatches via `SandboxEmailDeliveryProvider`.
  2. `test_pg_provisioning_without_encryption_key_reports_unconfigured` (**PASSED**): provisioning succeeds safely when `DELIVERY_ENCRYPTION_KEY` is unset, reports `unconfigured`, and persists zero plaintext tokens.

---

## 3. Real Bugs Caught & Fixed During Phase 1.4 Live Testing

1. **Outbox payload redaction collision:** `enqueue_outbox_event()` calls `redact_value()`, which redacted `delivery_secret_id` and `activation_token_id` to `"[REDACTED]"`, breaking `UUID()` parsing in the relay handler. Fixed by renaming non-secret pointer keys to `delivery_envelope_id` and `activation_record_id` while keeping the strict redactor completely intact.
2. **Department update `MissingGreenlet`:** `update_department()` flushed without explicitly setting `dept.updated_at`, leaving SQLAlchemy's `onupdate=func.now()` attribute expired when `_map_dept()` serialized it after flush. Fixed by assigning `dept.updated_at = datetime.now(UTC)` before `flush()`.
3. **Phase 1.3 refresh-reuse test cookie matching:** Replaced deprecated per-request `cookies=` with `client.cookies.clear()` + explicit `Cookie` header to reliably transmit the old refresh token with zero httpx deprecation warnings.
4. **Ruff / Mypy cleanup:** Added `openpyxl.*` to `[tool.mypy.overrides]`, narrowed `existing_idents: set[str]`, wrapped long lines, used `contextlib.suppress(NotImplementedError)` for Windows signal handler fallback, and cleaned test imports/bytes literals.

---

## 4. Transparent Gaps & Carried-Forward Security Debt

- **Email Delivery:** Only `SandboxEmailDeliveryProvider` is implemented; **no real emails are transmitted**. Production email provider selection remains deferred (`OQ-023`).
- **Database Role Separation:** Local `campusproof_app` still owns the `campusproofiq` database and tables (`FORCE RLS` enforces DML isolation, but owners retain DDL rights). Apply DBA separation SQL from `docs/phase-1.2/MIGRATION_GUIDE.md` before staging/production.
- **Disposable Test DB:** `campusproof_app` lacks `CREATEDB`, so committed multi-connection concurrent refresh-rotation / import-race stress tests remain deferred until a disposable `campusproofiq_test` database is provisioned.
- **Encrypted Secret Retention Cleanup:** A scheduled maintenance command to purge expired/consumed `delivery_secrets` rows should be added when operational scheduling is configured.
