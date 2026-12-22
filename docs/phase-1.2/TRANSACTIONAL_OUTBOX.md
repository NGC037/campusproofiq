# CampusProof IQ — PostgreSQL Transactional Outbox

> **Phase:** 1.2 — Durable Event Persistence Without External Brokers (`DEC-017`, `DEC-025`)  
> **Code:** `backend/app/db/models/outbox.py`, `backend/app/services/outbox_service.py`  
> **Note:** No background worker daemon is implemented in Phase 1.2.

---

## 1. Event Lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending : enqueue_outbox_event()
    pending --> processing : claim_outbox_events() [SKIP LOCKED]
    failed --> processing : claim_outbox_events() [next_retry_at <= now]
    processing --> processed : mark_outbox_processed()
    processing --> failed : mark_outbox_failed() [attempt < max_attempts]
    processing --> dead_letter : mark_outbox_failed() [attempt >= max_attempts]
    processing --> failed : recover_stale_claims() [locked_at expired]
    processing --> dead_letter : recover_stale_claims() [attempts exhausted]
```

---

## 2. Guarantees & Semantics

| Property | Implementation |
|---|---|
| **Atomicity** | `enqueue_outbox_event(session, ...)` writes inside the caller's existing DB transaction. If business state rolls back, the outbox event rolls back too. |
| **Idempotency** | `UNIQUE (idempotency_key)` + `INSERT ... ON CONFLICT DO NOTHING RETURNING` returns `(existing_event, False)` on duplicate keys without raising or creating duplicate rows. |
| **Concurrency Safety** | `claim_outbox_events()` uses PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` inside an atomic CTE `UPDATE` so sibling workers never claim the same event. Uses `populate_existing=True` to avoid stale SQLAlchemy identity-map reads. |
| **Bounded Backoff** | `min(base_seconds * 2**(attempt_count - 1), max_seconds)` (default `10s` base, `3600s` cap). |
| **Dead-Letter State** | Transitions to `dead_letter` once `attempt_count >= max_attempts` (default `5`), stopping infinite retries while preserving error diagnostics. |
| **Stale Claim Recovery** | `recover_stale_claims(session, stale_after_seconds=300)` reclaims rows stuck in `processing` (e.g., crashed worker) back to `failed` or `dead_letter`. |
| **Secret Hygiene** | `payload_json` sanitized via `redact_value()`; `last_error` sanitized via `redact_text()` and truncated to 500 chars. |
| **Tenant Scoping** | `outbox_events` enforces `FORCE ROW LEVEL SECURITY` (`tenant_id = app_current_tenant_id() OR app_is_platform_scope()`). |

---

## 3. Indexes

- `ix_outbox_events_claimable`: partial index `(next_retry_at, created_at) WHERE status IN ('pending', 'failed')` — keeps claiming fast even with millions of historical `processed` rows.
- `ix_outbox_events_stale_locks`: partial index `(locked_at) WHERE status = 'processing'`.
- `ix_outbox_events_tenant_status`: `(tenant_id, status, created_at)`.
