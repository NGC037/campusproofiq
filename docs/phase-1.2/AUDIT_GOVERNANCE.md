# CampusProof IQ — Append-Only Audit Governance

> **Phase:** 1.2 — Cryptographic Hash Chain & Placement Flight Recorder Foundation  
> **Code:** `backend/app/db/models/audit.py`, `backend/app/services/audit_service.py`  
> **Migration:** `0004_audit_and_outbox` + `0005_rls_and_tenant_isolation`

---

## 1. Per-Scope Hash Chain Design

Instead of one global lock bottleneck, CampusProof IQ maintains **per-scope hash chains** via `audit_chain_heads`:
- **Platform chain:** `chain_key = 'platform'` (`tenant_id IS NULL`).
- **Tenant chains:** `chain_key = 'tenant:<uuid>'` (`tenant_id IS NOT NULL`).

Benefits:
1. Tenants verify their own audit integrity independently without seeing other tenants' logs.
2. Concurrent writes in Tenant A never contend with Tenant B's lock row.
3. `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` on `audit_chain_heads` serializes sequence assignment (`chain_seq = 1, 2, 3, ...`) within each chain so concurrent writers **cannot fork or corrupt** the chain.

---

## 2. Canonical Serialization & Hashing

Before SHA-256 hashing (`event_hash = sha256(canonical_json)`):
- All keys sorted deterministically (`sort_keys=True`), compact separators `( ',', ':' )`, UTF-8 (`ensure_ascii=False`).
- `occurred_at` normalized to UTC ISO-8601 (`timespec="microseconds"`).
- `prev_hash` for `chain_seq = 1` is `GENESIS_HASH = '0' * 64`.
- `metadata_json` is passed through **`app.core.logging.redact_value()`** *before* hashing and persistence so passwords, tokens, DSNs, cookies, API keys, and sensitive PII keys are masked (`[REDACTED]`).

Fields covered by `event_hash`:
`event_id`, `chain_key`, `chain_seq`, `actor_user_id`, `tenant_id`, `action`, `resource_type`, `resource_id`, `request_id`, `metadata_json`, `occurred_at`, `prev_hash`.

---

## 3. Defense-in-Depth Append-Only Controls

| Layer | Mechanism | Blocks |
|---|---|---|
| **Layer 1: Runtime Privileges** | Production runtime role granted `INSERT, SELECT` **only** (no `UPDATE`, `DELETE`, `TRUNCATE`) | Ordinary application SQL bugs & compromised app creds |
| **Layer 2: PostgreSQL RLS** | `audit_events` defines **only** `FOR SELECT` and `FOR INSERT` policies (`FORCE RLS`) | Silent 0-row denial on `UPDATE`/`DELETE` even for table owners |
| **Layer 3: DB Triggers** | `trg_audit_events_no_update_delete` (`BEFORE UPDATE OR DELETE`) + `trg_audit_events_no_truncate` (`BEFORE TRUNCATE`) raise `insufficient_privilege` | Mutations even if an RLS policy were misconfigured or bypassed |

---

## 4. Integrity Verification Utility

Call `verify_audit_chain(session, tenant_id=...)` (or pure `verify_event_sequence(...)` for unit/offline checks). It checks:
1. Strict sequence contiguity (`1, 2, 3, ...`) — catches deleted/missing events.
2. Exact `prev_hash` linkage — catches reordering or splicing.
3. Recomputed SHA-256 digest vs. stored `event_hash` — catches modified fields.
4. Consistency against `audit_chain_heads.last_seq` and `last_hash` — catches tail truncation.

---

## 5. Known Limitations & External Anchoring Recommendations

A database hash chain alone **cannot prevent tampering by a privileged PostgreSQL superuser or table owner** who can drop triggers, rewrite every row, and recompute the entire chain and `audit_chain_heads` row.

Recommended production mitigations (future phases — **no external service introduced now**):
1. **Periodic signed checkpoint export:** Snapshot `(chain_key, last_seq, last_hash, timestamp)` daily to write-once / WORM object storage (e.g., S3 Object Lock) outside PostgreSQL.
2. **Independent log shipping:** Stream audit events asynchronously to a separate append-only log account with distinct IAM ownership.
3. **Retention policy:** Follow statutory/institutional retention schedules approved by legal counsel (`OQ-011`). Avoid erasing structural audit hash references when handling DPDP erasure (redact PII fields before insert).
