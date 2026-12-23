# CampusProof IQ — PostgreSQL-Backed Atomic Rate Limiting

> **Phase:** 1.3 — `DEC-026` Implementation (Zero Redis)  
> **Code:** `backend/app/services/rate_limit_service.py`  
> **Table:** `rate_limit_buckets` (`0006_auth_sessions_rate_limits`)

---

## 1. Atomic Fixed-Window Algorithm

Single-statement PostgreSQL `INSERT ... ON CONFLICT (bucket_key) DO UPDATE ... RETURNING attempt_count, expires_at` guarantees:
- **Zero lost increments** under concurrent requests across one or multiple FastAPI instances (verified live with 5 concurrent async connections → exact `[1, 2, 3, 4, 5]`).
- Automatic window reset when `expires_at <= now()`.
- No external Redis dependency.

## 2. Default Configurable Limits

| Endpoint | Namespace(s) | Default Limit | Window |
|---|---|---|---|
| `POST /auth/login` | `login:ip`, `login:acct` | `10` | `300s` (5 min) |
| `POST /auth/activate` | `activate:ip` | `10` | `900s` (15 min) |
| `POST /auth/password/forgot` | `forgot:ip`, `forgot:acct` | `5` | `900s` (15 min) |
| `POST /auth/password/reset` | `reset:ip` | `10` | `900s` (15 min) |
| `POST /auth/refresh` | `refresh:ip` | `30` | `300s` (5 min) |

Exceeded requests return HTTP **`429 Too Many Requests`** with standardized error envelope and integer **`Retry-After`** header.

## 3. Privacy & Cleanup

- Keys are **SHA-256 truncated digests** (`<namespace>:<sha256[:32]>`) — raw emails, IPs, passwords, and tokens are **never** stored in `rate_limit_buckets`.
- Call `cleanup_expired_rate_limits(session)` periodically (future scheduled job / maintenance task) to keep table compact.

## 4. Proxy & Client-IP Trust Assumptions

- `TRUST_PROXY_HEADERS` defaults to **`false`** (uses direct TCP peer `request.client.host`).
- `X-Forwarded-For` is trusted **only** when `TRUST_PROXY_HEADERS=true` **AND** the immediate peer IP is listed in `TRUSTED_PROXY_IPS`. This prevents spoofed `X-Forwarded-For` headers from bypassing IP rate limits.
