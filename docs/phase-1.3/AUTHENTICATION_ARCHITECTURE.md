# CampusProof IQ — Phase 1.3 Authentication Architecture

> **Phase:** 1.3 — Authentication, Session Management & Server-Side Authorization  
> **Migration Head:** `0006_auth_sessions_rate_limits`  
> **Stack:** Python `3.14.2`, FastAPI, Pydantic v2, SQLAlchemy `2.0.59`, Psycopg `3.3.10`, Argon2id (`argon2-cffi 25.1.0`), PostgreSQL `18.3`  
> **Strict Exclusions:** Zero MFA/TOTP/SMS OTP/WebAuthn-as-MFA (`DEC-001`), zero Redis (`DEC-026`), zero Docker (`DEC-022`), zero paid email/auth vendors.

---

## 1. Account Provisioning Model (No Open Public `/register`)

CampusProof IQ uses **controlled institutional onboarding**:
- College Admin / T&P Officer creates accounts individually or via CSV/Excel bulk import (**zero passwords in spreadsheets**).
- Accounts start in `account_status = 'pending_activation'`.
- A single-use, expiring, SHA-256-hashed **activation token** (`48h` TTL) is delivered via the `EmailDeliveryProvider` interface (`SandboxEmailDeliveryProvider` in dev — **no paid provider wired**; raw tokens are **never** written to logs).
- `POST /api/v1/auth/register` is intentionally **omitted** in Phase 1.3 so unapproved public signup cannot bypass institutional governance.

---

## 2. Password Security (`app/services/password_service.py`)

- **Algorithm:** **Argon2id** (`argon2.Type.ID`) via `argon2-cffi`.
- **Configurable Defaults:** `time_cost = 3`, `memory_cost = 65536 KiB` (64 MiB), `parallelism = 4`.
- **Constant-Time Verification:** Handled natively by `PasswordHasher.verify()`.
- **Transparent Rehash Upgrade:** On successful login, `needs_rehash()` upgrades outdated hashes transparently inside the transaction.
- **Policy Validation:** Length `10–128` chars, no leading/trailing whitespace, character variety check, offline common-password blocklist, rejects email username substring.
- **Zero Exposure:** Plaintext passwords and `password_hash` are never logged or returned in API responses; `RequestValidationError` omits raw rejected inputs.

---

## 3. Token Design

| Token Type | Entropy | Storage | Default TTL | Delivery / Transport |
|---|---|---|---|---|
| **Access Token** | 256-bit CSPRNG (`secrets.token_urlsafe(32)`) | SHA-256 hex in `user_sessions.access_token_hash` | **15 minutes** | JSON `access_token` → `Authorization: Bearer <token>` |
| **Refresh Token** | 256-bit CSPRNG | SHA-256 hex in `user_sessions.token_hash` | **14 days** | `HttpOnly`, `Secure` (required in staging/prod), `SameSite=Lax`, `path=/api/v1/auth` cookie |
| **Activation Token** | 256-bit CSPRNG | SHA-256 hex in `activation_tokens.token_hash` | **48 hours** | `EmailDeliveryProvider` (single-use) |
| **Password Reset Token** | 256-bit CSPRNG | SHA-256 hex in `password_reset_tokens.token_hash` | **30 minutes** | `EmailDeliveryProvider` (single-use) |

**Why opaque hashed access tokens?** Zero JWT signing-key misconfiguration risk, zero extra crypto dependency, and **100% instant server-side revocation** on logout, password change/reset, account suspension, or refresh-token reuse detection.

---

## 4. API Endpoint Inventory (`/api/v1/auth`)

| Method & Path | Purpose | Auth | Rate Limited |
|---|---|---|---|
| `POST /api/v1/auth/activate` | Activate pending account with single-use token & set password | Public | IP |
| `POST /api/v1/auth/login` | Email/password sign-in, sets `HttpOnly` refresh cookie | Public | IP + account hash |
| `POST /api/v1/auth/refresh` | Atomic rotation of refresh cookie + new access token | Refresh cookie | IP |
| `POST /api/v1/auth/logout` | Revoke current session & clear refresh cookie | Bearer | — |
| `POST /api/v1/auth/logout-all` | Revoke all active sessions for caller | Bearer | — |
| `POST /api/v1/auth/password/forgot` | Generic reset request (zero account enumeration) | Public | IP + account hash |
| `POST /api/v1/auth/password/reset` | Consume single-use reset token, revoke all sessions | Public | IP |
| `POST /api/v1/auth/password/change` | Verify current password, update hash, revoke all sessions | Bearer | — |
| `GET /api/v1/auth/me` | Return caller profile summary, session ID & active scoped grants | Bearer | — |
| `GET /api/v1/auth/sessions` | List caller's active non-expired sessions | Bearer | — |
| `DELETE /api/v1/auth/sessions/{session_id}` | Revoke specific session owned by caller | Bearer | — |

---

## 5. Anti-Enumeration & Error Consistency

- Login returns identical `401 INVALID_CREDENTIALS` (`"Invalid email or password."`) for unknown email, wrong password, pending activation, suspended, or deactivated accounts.
- Forgot password returns identical `200` message regardless of whether the email exists or is active.
- Security-critical failure paths (`401`, `400` bad token, `429`) explicitly **commit** incremented rate-limit counters, audit logs, and family revocations before raising.
