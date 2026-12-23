# CampusProof IQ — Session Security & Token Rotation

> **Phase:** 1.3 — `user_sessions` Lifecycle & Threat Mitigations

---

## 1. Rotation Family & Reuse Detection

Every login generates a unique `family_id`. Every `POST /api/v1/auth/refresh` executes inside a row-locked PostgreSQL transaction (`SELECT ... FROM user_sessions WHERE token_hash = :hash FOR UPDATE`):

1. **Valid active refresh token:**
   - Creates a **new** `user_sessions` row sharing the same `family_id`.
   - Atomically marks the old row `revoked_at = now()`, `revocation_reason = 'rotated'`, `replaced_by_session_id = new.id`.
   - Old access token and old refresh token immediately become invalid.
2. **Reused rotated refresh token:**
   - Immediately **revokes every active session sharing `family_id`** with `revocation_reason = 'token_reuse_detected'`.
   - Persists `auth.refresh_token_reuse_detected` to the append-only audit hash chain.
   - Commits revocation & audit event, then returns generic `401 INVALID_REFRESH_TOKEN`.
3. **Concurrent refresh requests:**
   - Row lock (`FOR UPDATE`) serializes concurrent callers: winner rotates and succeeds; loser sees `revocation_reason = 'rotated'` and triggers reuse protection.

## 2. Revocation Triggers

| Trigger | Scope Revoked | `revocation_reason` |
|---|---|---|
| `POST /auth/logout` | Current session | `logout` |
| `POST /auth/logout-all` | All user sessions | `logout_all` |
| `DELETE /auth/sessions/{id}` | Specified owned session | `user_revoked` |
| `POST /auth/password/change` | All user sessions | `password_changed` |
| `POST /auth/password/reset` | All user sessions | `password_reset` |
| Refresh reuse detected | Entire `family_id` | `token_reuse_detected` |
| Account suspended/deactivated | Checked on every request & refresh | `account_suspended` / `account_deactivated` |

## 3. Cookie Hardening

- `HttpOnly = True` (unreachable from JS / mitigates XSS token theft).
- `Secure = True` by default (enforced mandatory in `staging` & `production` by `Settings`).
- `SameSite = "lax"` (`SameSite = "none"` forbidden without `Secure = True`).
- `Path = "/api/v1/auth"` (cookie is never transmitted to non-auth API endpoints).
- Refresh token is **never** included in JSON response bodies.

## 4. Data Minimization & RLS

- `ip_address` (`String(45)`) and `user_agent` (truncated to `256` chars) stored solely for user session-management visibility & incident response.
- `user_sessions` and `password_reset_tokens` enforce `FORCE ROW LEVEL SECURITY` scoped to `user_id = app_current_user_id() OR app_is_platform_scope()`.
- `activation_tokens` enforces `FORCE ROW LEVEL SECURITY` scoped to `tenant_id = app_current_tenant_id() OR app_is_platform_scope()`.
