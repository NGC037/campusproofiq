# CampusProof IQ — Institutional Provisioning & User Administration

> **Phase:** 1.4  
> **Migration Head:** `0007_provisioning_and_delivery`  
> **Primary Decisions:** `DEC-001`, `DEC-008`, `DEC-022`, `DEC-023`, `DEC-024`, `DEC-025`

---

## 1. Purpose & Ownership Boundaries

Institutional provisioning enforces the separation of authority established by `DEC-023`:

- **College Admin (`college_admin`):** Owns institutional account lifecycle, department administration, bulk imports, activation link issuance/reissue, and top-level institutional role assignments strictly within their authorized tenant.
- **T&P Officer (`tp_officer`):** Explicitly denied access to `/api/v1/institution/*` account lifecycle and top-level role-assignment endpoints.
- **Platform Support Admin (`platform_support_admin`):** Kept separate from tenant-scoped provisioning; accesses outbox operational endpoints (`/api/v1/ops/outbox/*`) under explicit platform scope.
- **Tenant Derivation:** Tenant context is always derived from the authenticated administrator's active tenant grant (or validated against `X-Tenant-ID`). Callers cannot provision accounts into another college.

---

## 2. Individual Provisioning Workflow

Endpoint: `POST /api/v1/institution/users`

1. Normalizes and validates email (enforces case-insensitive uniqueness across `users`).
2. Validates `department_id` belongs to the caller's tenant (composite/tenant FK check).
3. Validates permitted institutional role code and scope (never platform or university roles; never self-escalation).
4. Creates `users` record in `account_status = "pending_activation"` with **no password** (`DEC-008`).
5. Creates `institutional_memberships` record and (for college-connected students) `student_profiles` with `student_type = "college_connected"` and non-null `tenant_id` (`DEC-024`).
6. Assigns the permitted tenant-scoped role in `role_assignments`.
7. Generates a CSPRNG activation token via existing `AuthService.issue_activation_token()` (stores SHA-256 hash only in `activation_tokens`).
8. If `DELIVERY_ENCRYPTION_KEY` is configured, encrypts the short-lived raw token using AES-256-GCM into `delivery_secrets` and enqueues `auth.activation_email.requested` in `outbox_events` with pointer key `delivery_envelope_id` (zero plaintext tokens).
9. If `DELIVERY_ENCRYPTION_KEY` is unconfigured, provisioning succeeds safely with `delivery_status = "unconfigured"` and persists no plaintext token.
10. Records append-only hash-chained audit events and enqueues `institution.user.provisioned`.

---

## 3. Institutional User Administration Endpoints

All endpoints require an active `college_admin` grant for the resolved tenant:

| Method & Path | Behavior |
|---|---|
| `POST /api/v1/institution/users` | Provision individual user (`pending_activation`, no password). |
| `GET /api/v1/institution/users` | Search/filter/paginate users within the tenant. |
| `GET /api/v1/institution/users/{user_id}` | Retrieve user profile, membership, and role details (no password/token hashes). |
| `PATCH /api/v1/institution/users/{user_id}` | Update permitted profile fields and department membership. |
| `POST /api/v1/institution/users/{user_id}/suspend` | Transition account & membership to `suspended`; immediately revokes all active sessions. |
| `POST /api/v1/institution/users/{user_id}/reactivate` | Reactivate a suspended account (rejects `pending_activation`, which must complete activation link). |
| `POST /api/v1/institution/users/{user_id}/deactivate` | Deactivate account, end membership, and immediately revoke all active sessions. |
| `POST /api/v1/institution/users/{user_id}/resend-activation` | Invalidates previous unused activation tokens, issues a new hashed token, and enqueues encrypted delivery if configured. |

### Safety Guards
- Administrators cannot suspend or deactivate their own account.
- Administrators cannot modify platform administrators.
- Raw passwords, password hashes, token hashes, and raw activation tokens are never returned by any endpoint.
- Suspending or deactivating a user immediately blocks protected API requests on the next call via session revocation and account-status verification.
