# CampusProof IQ — Transactional Outbox Relay

> **Phase:** 1.4  
> **Decisions:** `DEC-017`, `DEC-022` (no Docker), `DEC-025` (no Redis/Celery/broker)  
> **Service:** `backend/app/services/outbox_relay.py`  
> **CLI Entrypoint:** `backend/app/workers/outbox_relay.py`

---

## 1. Design Principles

- **Standalone Process:** The relay does **not** auto-start inside FastAPI worker processes. It runs as an explicit native Python CLI command suitable for Windows Task Scheduler, NSSM/Windows Service, or managed worker processes.
- **Windows Async Compatibility:** Uses `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)` for Psycopg 3 async support on Windows 11.
- **PostgreSQL-Only Coordination:** Reuses Phase 1.2 `outbox_service.py` primitives (`FOR UPDATE SKIP LOCKED`, bounded exponential backoff retries, dead-letter transitions, and stale claim recovery).

---

## 2. CLI Usage (Native Windows)

Run from `backend/` with `.venv` activated:

```powershell
# Process one bounded batch and exit (local verification / scheduled job)
python -m app.workers.outbox_relay --once

# Continuous polling loop with graceful shutdown
python -m app.workers.outbox_relay --poll --worker-id outbox-relay-1
```

Exit code is `0` on clean completion/shutdown and `1` if `DATABASE_URL` is unconfigured.

---

## 3. Configuration Settings

| Environment Variable | Default | Bounds | Purpose |
|---|---|---|---|
| `OUTBOX_BATCH_SIZE` | `25` | `1..200` | Events claimed per poll cycle. |
| `OUTBOX_POLL_INTERVAL_SECONDS` | `2.0` | `>0.1..300.0` | Sleep interval between empty polls. |
| `OUTBOX_STALE_AFTER_SECONDS` | `300` | `30..86400` | Threshold for recovering stuck `processing` claims. |

---

## 4. Registered Event Handlers

- `auth.activation_email.requested`: Decrypts `DeliverySecret` (referenced by payload key `delivery_envelope_id`), checks that the linked `ActivationToken` is still unused/non-invalidated (never invalidating a valid token during retries), dispatches through `EmailDeliveryProvider`, and marks `consumed_at`.
- `institution.user.provisioned`
- `institution.department.changed`
- `institution.user.suspended`
- `institution.user.active`
- `institution.user.deactivated`

All handlers are idempotent so safe retries and dead-letter replays do not duplicate side effects.

---

## 5. Operational Endpoints (Platform Admins Only)

Mounted under `/api/v1/ops/outbox` — **denied** to `college_admin`, `tp_officer`, and all tenant-scoped roles:

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/ops/outbox/status` | Aggregate event counts by processing status. |
| `GET /api/v1/ops/outbox/dead-letters` | Paginated inspection of `dead_letter` events (sanitized payloads/error summaries). |
| `POST /api/v1/ops/outbox/dead-letters/{event_id}/replay` | Safely resets a dead-letter event back to `pending` for retry. |

---

## 6. Structured Logging

Relay runs emit structured logs containing event IDs, correlation/request IDs, and batch counts (`claimed`, `processed`, `failed`, `recovered_stale`). Raw tokens, emails, and secrets are automatically redacted by `app.core.logging`.
