# CampusProof IQ — Tenant Isolation & PostgreSQL RLS

> **Phase:** 1.2 — Fail-Closed PostgreSQL Row-Level Security  
> **Migration:** `0005_rls_and_tenant_isolation`

---

## 1. Enforcement Model

Tenant isolation is enforced **inside PostgreSQL itself** using `ENABLE ROW LEVEL SECURITY` **AND** `FORCE ROW LEVEL SECURITY` across all 8 tenant- and governance-scoped tables:

1. `colleges`
2. `departments`
3. `institutional_memberships`
4. `role_assignments`
5. `student_profiles`
6. `audit_chain_heads`
7. `audit_events`
8. `outbox_events`

Every query runs **fail-closed**: missing, blank, or malformed context returns `NULL` / `false` → **0 rows visible, writes denied**.

---

## 2. Transaction-Local Context Helpers (`app/db/tenant_context.py`)

All helpers use parameterized **`set_config(name, value, true)`** (`is_local = true`):
- SQL-injection immune (zero string interpolation).
- Automatically cleared at `COMMIT` or `ROLLBACK`, preventing tenant leakage across pooled connections.

| Function | Session Settings Applied | Intended Caller |
|---|---|---|
| `set_tenant_context(session, tenant_id)` | `app.scope='tenant'`, `app.tenant_id=<uuid>`, `app.user_id=''` | College-scoped API requests & future tenant workers |
| `set_user_context(session, user_id, tenant_id=None)` | `app.scope='self'` (or `'tenant'`), `app.user_id=<uuid>` | Independent student self-access & user own-record reads |
| `set_platform_context(session, actor_user_id=None)` | `app.scope='platform'`, `app.tenant_id=''` | Explicit platform-admin / governance / cross-tenant maintenance |
| `clear_rls_context(session)` | Resets all 3 vars to `''` | Explicit reset within a transaction |

PostgreSQL SQL helper functions (`STABLE`):
- `app_current_tenant_id()` → parses `app.tenant_id` safely; invalid/empty returns `NULL`.
- `app_current_user_id()` → parses `app.user_id` safely; invalid/empty returns `NULL`.
- `app_is_platform_scope()` → `true` iff `app.scope = 'platform'`.

---

## 3. Policy Summary

| Table | Policy | Behavior |
|---|---|---|
| `colleges` | `colleges_isolation` (`ALL`) | Tenant sees/modifies only `id = app_current_tenant_id()`; platform sees all |
| `departments` | `departments_isolation` (`ALL`) | Strict `tenant_id = app_current_tenant_id()` or platform scope |
| `institutional_memberships` | `inst_memberships_isolation` (`ALL`) | Read: tenant, own `user_id`, or platform. Write: tenant or platform |
| `role_assignments` | `role_assignments_isolation` (`ALL`) | Platform-level rows (`tenant_id IS NULL`) are **invisible** to tenant queries |
| `student_profiles` | `student_profiles_isolation` (`ALL`) | Tenant sees **only** `college_connected` rows matching its `tenant_id` — **never `independent` students**. Self-scope (`app.user_id`) sees/creates only own profile (`independent` with `tenant_id IS NULL`). Platform scope sees all |
| `audit_chain_heads` | `audit_chain_heads_isolation` (`ALL`) | Per-scope `tenant_id` match or platform scope |
| `audit_events` | `audit_events_select` (`SELECT`), `audit_events_insert` (`INSERT`) | **No `UPDATE`/`DELETE` policies** — RLS blocks mutations before triggers even execute |
| `outbox_events` | `outbox_events_isolation` (`ALL`) | Strict `tenant_id` match or platform scope |

---

## 4. Database Role Separation & Observed Local Risk

### Inspected Local Role (`campusproof_app` on `campusproofiq`)
- `rolsuper`: **`False`**
- `rolbypassrls`: **`False`**
- `rolcreatedb`: **`False`**
- `rolcreaterole`: **`False`**
- **Observed Limitation / Risk:** `campusproof_app` is currently the **database & table owner** (`owner = campusproof_app`).
  - `FORCE ROW LEVEL SECURITY` **does** enforce RLS on DML (`SELECT`/`INSERT`/`UPDATE`/`DELETE`) for table owners (verified live!).
  - **However**, a table owner can still execute DDL such as `ALTER TABLE ... DISABLE ROW LEVEL SECURITY`, `DROP POLICY`, or `DROP TRIGGER`.

### Recommended Production Role Separation (Run by DBA / Superuser)
Do **not** run runtime requests as the table owner in staging or production:
1. **`campusproof_migrator`** — Owns database, schema, tables, functions, triggers, and RLS policies. Used **only** during Alembic migrations.
2. **`campusproof_runtime`** — `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`. Granted DML only (`SELECT, INSERT, UPDATE, DELETE`) on operational tables, **`INSERT, SELECT` ONLY** on `audit_events`, and **zero DDL privileges**.
3. **`campusproof_test`** (optional) — Dedicated disposable test DB owner for CI/CD isolated tests.

See [MIGRATION_GUIDE.md](file:///C:/Users/Neha/campusproofiq/docs/phase-1.2/MIGRATION_GUIDE.md) for safe DBA SQL templates.

---

## 5. Cross-Tenant Protection Beyond RLS

- **Composite foreign keys** `(tenant_id, department_id)` → `departments(tenant_id, id)` prevent cross-tenant linking even under `platform` scope!
- **Pool hygiene:** `FORCE RLS` + `set_config(..., true)` ensures rolled-back or committed pooled connections revert to empty context on next checkout (verified live with `pool_size=1`).
- **Workers:** Future background outbox workers must explicitly invoke `set_tenant_context(session, event.tenant_id)` (or `set_platform_context` when `event.tenant_id IS NULL`) per event.
