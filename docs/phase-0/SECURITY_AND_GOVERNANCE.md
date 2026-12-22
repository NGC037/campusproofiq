# CampusProof IQ — Security, Privacy & Governance Baseline

> **Phase:** 0 — Commercial SaaS Security & Regulatory Control Framework  
> **Disclaimer:** Technical controls support alignment with **India's DPDP Act 2023 + Rules 2025** and international fairness principles (NYC Local Law 144, EU AI Act directional guidance). Formal legal counsel review is required before processing real institutional/minor data.

---

## 1. Authentication & Session Security

| Control | Standard |
|---|---|
| **Password Hashing** | **Argon2id** (memory-hard, per-user random salt, tuned parameters benchmarked on target CPU) |
| **Password Policy** | Min 10–12 chars, breached/common password blocklist check, no forced arbitrary symbol rotations |
| **Activation & Reset Flows** | Cryptographically random 256-bit single-use token, SHA-256 hash stored in DB, short TTL (48h activation / 30m reset); **zero passwords in CSV/Excel imports or bulk emails** |
| **Access Tokens** | Short-lived JWT (15 min TTL), minimal claims (`sub`, `sid`, `role`, `tenant_id`, `exp`, `jti`), signed with strong env-managed key |
| **Refresh Tokens** | Opaque random token (7–14 day TTL), `HttpOnly`, `Secure`, `SameSite=Lax` cookie; SHA-256 hashed in `user_sessions`; **rotate on every refresh** with reuse detection revoking token family |
| **Account Deactivation / Logout** | Immediately marks `user_sessions.revoked_at` and invalidates refresh flow |
| **Brute-Force & Account Protection** | Strict Redis-backed brute-force rate limiting & progressive lockout on `/auth/login`, `/auth/reset`, `/auth/activate`; suspicious-login IP/device anomaly logging; immediate email alerts on password change/role elevation; strict server-side RBAC + narrow session TTLs |

---

## 2. Authorization, Multi-Tenant Isolation & Channel Security

- **Server-Side Enforcement Only:** Frontend menu hiding is UX only. Every API endpoint verifies `user`, `role`, `tenant_id`, `department_id`, `company_id`, `consent`, `channel`, and `expiry_window`.
- **Zero Client-Trusted Tenant IDs:** Never accept `tenant_id` from request payload/URL to switch scope unless verified against an active server-side `role_assignments` record.
- **PostgreSQL Row-Level Security (RLS):** Enabled on all tenant-owned tables using transaction-scoped `SET LOCAL app.tenant_id`, `app.user_id`, and `app.role` (safe with Neon PgBouncer transaction pooling).
- **Dual-Channel Isolation:** Recruiter queries explicitly enforce channel boundaries:
  - Campus endpoints require active `recruiter_tenant_access` with `now() BETWEEN starts_at AND expires_at`.
  - Marketplace endpoints require verified active company + `student.marketplace_opt_in = true` (+ tenant sharing permission if `college_connected`).
- **Role Escalation Guard:** College Admin (Principal) cannot grant `platform_support_admin`, `university_admin`, or cross-tenant access. Platform Support Admin has **no default unrestricted student PII access** (audited break-glass procedure only).
- **Automated Cross-Tenant Negative Testing:** CI runs mandatory tests verifying IDOR, parameter tampering, cross-tenant file URL guesses, search leaks, and expired access rejection (`403`/`404` + security audit event).

---

## 3. Input Validation, Web Vulnerability & API Protection

| Threat (OWASP Top 10 / API) | Mitigation |
|---|---|
| **SQL Injection** | Parameterized SQLAlchemy 2.0 ORM/Core queries exclusively; zero string-interpolated SQL |
| **Broken Object Level Auth (IDOR)** | UUIDv4/v7 non-sequential IDs + mandatory owner/tenant/assignment/channel policy check on every fetch |
| **XSS / CSRF** | React escaping (ban unsafe `dangerouslySetInnerHTML`), strict CSP headers, `HttpOnly` + `SameSite` cookies + CSRF token / Origin verification for cookie-mutating endpoints |
| **SSRF (Certificate URLs / Webhooks)** | Strict allowlist / DNS-resolution blocking of private IP ranges (`10.0.0.0/8`, `127.0.0.0/8`, `169.254.169.254`, `172.16.0.0/12`, `192.168.0.0/16`, IPv6 local), redirect caps, short timeouts |
| **Prompt Injection (Email/PDF/GitHub)** | Delimit external content strictly as untrusted data; Pydantic-validated structured JSON outputs; AI has zero direct DB write, shell, or arbitrary HTTP tool access |
| **Mass Assignment** | Strict Pydantic request DTOs with `extra="forbid"`; explicit field mapping to SQLAlchemy models |
| **CORS & Security Headers** | Explicit origin allowlist (no wildcard `*` with credentials), HSTS, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY` |
| **Rate Limiting** | Redis sliding-window limits per IP, user, and tenant (stricter on auth, AI, uploads, search, exports) |

---

## 4. Secure File Handling & Object Storage

- **Private-by-Default Buckets:** Zero public S3 URLs. All downloads use short-lived pre-signed URLs (e.g., 60–300 sec) issued *after* server-side authorization, consent check, and `resume_access_logs` / `audit_events` write.
- **Upload Validation:** Verify actual file magic bytes (not just filename extension), enforce strict MIME allowlist (PDF, PNG/JPEG for certs, CSV/XLSX for bulk import), enforce size limits, strip dangerous metadata, store under random UUID object keys (never user-supplied paths).
- **Malware Scanning:** Integrate a non-Docker malware-scanning pipeline (native OS AV daemon, cloud AV API, or storage-integrated scanner — pending `OQ-024`) before moving uploads from quarantine prefix to active evidence storage (required before production launch; production security must not be weakened).
- **CSV / Excel Injection Safety:** Prefix formula-triggering cells (`=`, `+`, `-`, `@`) on exports; validate imports strictly without executing macros.
- **Path Traversal & Zip Bombs:** Reject nested archives exceeding size/file-count limits.

---

## 5. Secrets Management & Encryption

- **In Transit:** TLS 1.2/1.3 across all external and internal service hops (`sslmode=require` to Neon PostgreSQL).
- **At Rest:** Database disk encryption + S3 server-side encryption (SSE-S3 / SSE-KMS).
- **Application-Level Field Encryption:** Envelope encryption (AES-256-GCM using KMS/env master key with key version ID for rotation) for sensitive connector tokens (`connector_accounts.encrypted_token`) and restricted identifiers.
- **Zero Secrets in Repo/Logs:** `.env` gitignored; `.env.example` contains variable **names only**; structured logger automatically redacts `Authorization`, `Cookie`, `password`, `token`, `secret`, `api_key`.
- **Production Secret Store:** Cloud Secret Manager / Vault / encrypted platform secrets (GitHub Actions Secrets for CI/CD).

---

## 6. DPDP Act 2023 + Rules 2025 & Consent Firewall

| Principle | Platform Implementation |
|---|---|
| **Notice & Specific Consent** | Plain-language versioned privacy notices (`notice_version`); granular purpose-specific toggles (GitHub repos, campus visibility, marketplace visibility, resume sharing, voice interview) |
| **Purpose Limitation** | Every API read/search checks active purpose grant (e.g., fairness demographics cannot be queried for recruiter matching) |
| **Easy Withdrawal & Consent Firewall** | One-click revocation in Student Privacy Centre triggers: (1) immediate DB revoke, (2) connector token invalidation, (3) queued ingestion job cancellation, (4) derived view reassessment, (5) recruiter search suppression, (6) dynamic resume invalidation/regeneration, (7) student + officer alert, (8) preservation of unrelated independent evidence & immutable audit trail |
| **Data-Principal Rights** | Self-service `PrivacyRequest` workflow: access, correction, withdrawal, erasure/deletion (with statutory retention explanation), data export, and grievance tracking |
| **Children / Under-18 Safeguards** | DOB-derived `is_minor` flag gates external sharing on **verifiable parental consent** and **completely disables behavioral monitoring & automated predictive risk signals** |
| **Retention & Deletion** | Configurable retention TTLs per data class (raw uploads, temp exports, revoked tokens, inactive accounts, logs). Legal counsel confirms statutory periods pre-launch |
| **Breach Notification** | `security_incidents` tracking workflow with severity triage, affected tenant/data mapping, containment steps, and stakeholder/board notification records |

---

## 7. AI Governance, Fairness & Integrity Safeguards

- **Advisory Only:** AI outputs stored separately in `ai_suggestions` with confidence, prompt/model version, and limitations.
- **No AI-Code Detection Penalties:** Explicitly banned from using AI-generated-code detection scores to penalize, reject, or flag students for misconduct.
- **No Unexplained Scores / Labels:** No universal employability score; no bare "Rejected"; no unapproved predictive risk labels exposed to students or recruiters.
- **Fairness Diagnostics:** Restricted `student_demographics` table used exclusively for authorized aggregate diagnostics (4/5ths impact ratio benchmark + group rates). Small cohorts suppressed (`n < threshold`, configurable). Alerts trigger human investigation—never automated adjustments.
- **Coding Sandbox Hardening:** Isolated non-Docker execution environment (`DEC-022`, runtime pending `OQ-008`) with zero network/host access, unprivileged execution identity, restricted filesystem, CPU/RAM/PID/timeout caps, and output truncation. Never execute untrusted code inside the FastAPI process.

---

## 8. Placement Flight Recorder (Tamper-Evident Audit)

- **Append-Only Enforcement:** Application PostgreSQL role has `INSERT, SELECT` ONLY on `audit_events` (`REVOKE UPDATE, DELETE`).
- **Tamper Evidence:** Sequential per-tenant (or global) SHA-256 hash chain (`row_hash = sha256(prev_hash || canonical_payload_json || timestamp || actor_id)`). Periodic verifier job checks chain integrity and alerts on mismatch.
- **Captured Events:** Auth successes/failures, session revocations, role changes, tenant config, consent grants/revocations, evidence submissions/reviews/snapshots, skill transitions, AI executions, eligibility policies/evaluations, approvals/overrides, appeals, recruiter searches, resume views/downloads, exports, cross-tenant denials, and breach events.
- **Replay Capability:** Reconstructs chronological decision timeline referencing immutable snapshots and policy versions.

---

## 9. Backup, Recovery & Incident Response

- **RPO / RTO Targets (Commercial SaaS Baseline — Confirm `OQ-011`):**
  - Target RPO: ≤ 15 minutes (Neon PITR / WAL archiving).
  - Target RTO: ≤ 4 hours (automated native/managed-host redeploy + verified restore runbook).
- **Restore Drills:** Quarterly test restores to isolated staging environment with integrity verification (including audit hash chain check).
- **Incident Response Playbook:** Detect (metrics/alerts) → Triage (`SEV-1`–`SEV-4`) → Contain (revoke compromised keys/company/sessions) → Eradicate → Notify (DPDP / affected tenants) → Recover → Post-Incident Review (`security_incidents`).
