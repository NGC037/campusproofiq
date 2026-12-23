# CampusProof IQ — Server-Side Authorization & RBAC/ABAC

> **Phase:** 1.3 — Deny-by-Default Scoped Authorization & Tenant-Context Binding  
> **Code:** `backend/app/services/authorization.py`, `backend/app/api/v1/dependencies.py`

---

## 1. Principal Loading (`authenticate_access_token`)

On every protected request:
1. Extract opaque Bearer token from `Authorization` header (reject missing/malformed with `401`).
2. Look up SHA-256 hash in `user_sessions`; verify non-revoked, refresh non-expired, access non-expired.
3. Verify `users.account_status == 'active'`.
4. Load all active (`revoked_at IS NULL`) `role_assignments` AND check linked `institutional_memberships.status == 'active'`.
5. Build immutable `AuthenticatedPrincipal` containing `ActiveRoleGrant` snapshots.

## 2. Approved Roles & Scope Matching

| Role Code | Valid Scope(s) | Key Boundary |
|---|---|---|
| `platform_support_admin` | `platform` | Explicit `require_platform_access()` required |
| `university_admin` | `university` | Scoped strictly to assigned `university_id` |
| `college_admin` | `tenant` | Institutional account lifecycle & top-level role assignments (`DEC-023`) |
| `tp_officer` | `tenant` | Placement operations, evidence/review policies & operational perms (`DEC-023`) |
| `department_coordinator` | `department` | Scoped strictly to `(tenant_id, department_id)` |
| `mentor` | `tenant` | Assigned students only (enforced in domain services in later phases) |
| `student` | `tenant` (`college_connected`) or `self` (`independent`) | Own record only; independent students **cannot** access any college tenant |
| `recruiter` | `company` | Company-scoped only; campus access requires time-bound `recruiter_tenant_access` (later phase) |

## 3. Deny-by-Default Rules

- Holding a role code **alone never grants access** — both `scope_type` AND scope ID (`tenant_id`, `department_id`, `university_id`, `company_ref_id`) AND active membership (`membership_active = True`) must match.
- `bind_authorized_rls_context(session, principal, requested_tenant_id=..., require_platform=...)` validates authorization **before** setting PostgreSQL transaction-local `set_config(..., true)`.
- Never trust a client-supplied `tenant_id` without checking `require_tenant_access()`.
- Missing required context leaves RLS variables empty → PostgreSQL denies all tenant rows.
- Transaction completion (`COMMIT` / `ROLLBACK`) automatically clears context, preventing pooled-connection leaks.
