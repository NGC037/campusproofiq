# CampusProof IQ — System Architecture

> **Phase:** 0 — Production-Grade Technical Architecture Proposal  
> **Status:** Proposal Pending Product Owner Confirmation on Open Stack Decisions (`OQ-001`, `OQ-002`, `OQ-008`)  
> **Target Environment:** Commercial Multi-Tenant B2B SaaS (Single College → University → Multi-University)

---

## 1. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Frontend Applications (Next.js App Router + React + TypeScript + Tailwind v4)"]
        STU["Student Portal (7 sections + Ed)"]
        TPO["T&P Officer Portal (11 sections)"]
        REC["Recruiter Portal (14 sections, Dual-Channel)"]
        ADM["College Admin / Principal (3 sections)"]
        OTH["Mentor / Dept Coord / Univ Admin / Platform Admin"]
    end

    subgraph Edge["Edge / Gateway"]
        TLS["TLS 1.3 + CDN / WAF + Security Headers"]
        API["FastAPI Modular Monolith (/api/v1)"]
    end

    subgraph Middleware["Cross-Cutting API Pipeline"]
        MW1["Auth (JWT + Rotating Refresh)"]
        MW2["Tenant Context Resolver (Server-Side)"]
        MW3["RBAC / ABAC Policy Guard"]
        MW4["Rate Limiting (Redis) + Request ID + Validation"]
    end

    subgraph Domains["Modular Domain Packages (Clean Boundaries)"]
        D1["identity_tenant"]
        D2["student_privacy (Consent Firewall)"]
        D3["evidence_verification"]
        D4["skills_taxonomy_gap"]
        D5["learning_mentorship"]
        D6["assessments_sandbox"]
        D7["eligibility_appeals"]
        D8["campus_drives_comms"]
        D9["recruiter_marketplace"]
        D10["resume_documents"]
        D11["analytics_fairness"]
        D12["governance_audit_notifications"]
    end

    subgraph Async["Asynchronous & Isolated Infrastructure (Non-Docker — Options Pending)"]
        REDIS["Redis / Cache & Rate Limit (TBD — OQ-021)"]
        WORKER["Background Worker / Task Runner (TBD — OQ-001)"]
        OUTBOX["Transactional Outbox Relay"]
        SANDBOX["Isolated Coding/SQL Execution Service (TBD — OQ-008)"]
    end

    subgraph Data["Persistent Storage"]
        PG["PostgreSQL (Native PG 18.3 Dev / Managed PG Prod) + RLS"]
        S3["Object Storage (Local Dev Adapter / Managed S3-Compatible Prod — TBD)"]
    end

    subgraph External["Provider-Abstracted External Services"]
        LLM["LLM Provider Adapter (Groq default)"]
        VOICE["Voice / STT Adapter (Deepgram optional)"]
        GH["GitHub OAuth / App (Read-Only)"]
        MAIL["Email Adapter (SES/Resend/SMTP or Sandbox)"]
    end

    Clients --> TLS --> API
    API --> Middleware --> Domains
    Domains --> PG
    Domains --> S3
    Domains --> REDIS
    PG --> OUTBOX --> WORKER
    WORKER --> REDIS
    WORKER --> SANDBOX
    WORKER --> External
    Domains --> LLM
    Domains --> VOICE
```

---

## 2. Architectural Style Rationale: Modular Monolith First

A **modular monolith** in Python/FastAPI + async workers + isolated sandbox service is the optimal commercial SaaS architecture for CampusProof IQ because:
- **Strong transactional consistency:** Evidence approval → Skill state transition → Gap recalculation → Outbox event + Audit event happen inside clean PostgreSQL ACID transactions (impossible to keep simple with premature microservices).
- **Single authoritative record:** Zero duplicated student/eligibility/offer databases across portals.
- **Clear extraction seams:** Each domain module (`evidence_verification`, `assessments_sandbox`, `analytics_fairness`, etc.) communicates via typed service interfaces and domain events, allowing selective extraction later (e.g., `coding_sandbox` is already isolated for security).
- **Operational simplicity & cost:** Lower infra footprint, simpler observability, faster migrations, stronger tenant-isolation guarantees.

---

## 3. Frontend Architecture

| Concern | Decision | Rationale |
|---|---|---|
| **Framework** | **Next.js (App Router) + React + TypeScript (strict)** | Confirmed by CSD + Tech Stack Slide; SSR/RSC for shells, CSR for rich interactive workspaces |
| **Styling & Components** | **Tailwind CSS v4 + shadcn/ui** | Confirmed by TS + CSD; verify exact shadcn/ui Tailwind v4 compatibility in Phase 1 setup |
| **Charts** | **Recharts** | Confirmed by Tech Stack Slide; accessible responsive charts for dashboards & heatmaps |
| **Server State** | **TanStack Query v5** | Caching, invalidation, optimistic UX where safe, loading/error states, retry policy |
| **Client UI State** | **Zustand (lightweight)** | Sidebar collapse, active filters, wizard drafts—never duplicating server entities |
| **Forms & Validation** | **React Hook Form + Zod** | Mirrors backend Pydantic contracts; accessible inline errors |
| **Portal Separation** | Route groups inside one monorepo frontend app: `/(auth)`, `/(student)`, `/(tp-officer)`, `/(recruiter)`, `/(college-admin)`, `/(mentor)`, `/(university-admin)`, `/(platform-admin)` | One shared design system, shared auth/API client, zero duplicate components, strict server/middleware route guards (backend still enforces real security!) |
| **Shared Design System** | `src/components/ui` (primitives), `src/components/domain` (SkillBadge, EvidenceTimeline, DualResumeCard, FitBreakdown, FlightRecorderTimeline, ConsentToggle, IntegrationStatusBadge) | Enforces visual consistency & prevents contradictory status labels across portals |
| **API Client** | Typed client generated from FastAPI **OpenAPI 3.1 schema** (`openapi-typescript` + fetch wrapper) | Eliminates frontend/backend drift; automatic token refresh on `401`; propagates `X-Request-ID` |
| **Accessibility & Responsiveness** | WCAG AA contrast, keyboard navigation, ARIA labels, visible focus rings, tested at `360px`, `768px`, `1024px`, `1440px`, `1920px` | Required by Student Blueprint & commercial SaaS bar |

### Proposed Clean Workspace Structure (for Phase 1)
```text
campusproofiq/
├── docs/phase-0/                     # Phase 0 baseline documents (this deliverable)
├── backend/                          # Python 3.14.2 + FastAPI modular monolith
│   ├── app/
│   │   ├── main.py                   # App factory, routers, exception handlers, lifespan
│   │   ├── core/                     # config, security, db, rls, logging, telemetry, errors
│   │   ├── modules/                  # Domain modules (router, schemas, service, repository, models, events)
│   │   │   ├── identity_tenant/
│   │   │   ├── student_privacy/
│   │   │   ├── evidence_verification/
│   │   │   ├── skills_taxonomy_gap/
│   │   │   ├── learning_mentorship/
│   │   │   ├── assessments_sandbox/
│   │   │   ├── eligibility_appeals/
│   │   │   ├── campus_drives_comms/
│   │   │   ├── recruiter_marketplace/
│   │   │   ├── resume_documents/
│   │   │   ├── analytics_fairness/
│   │   │   └── governance_audit_notifications/
│   │   ├── ai/                       # Bounded agent adapters, prompt versions, schemas, fallbacks
│   │   ├── integrations/             # GitHub, Email, Storage, Deepgram, Groq, OCR adapters
│   │   └── workers/                  # Async job definitions & transactional outbox relay
│   ├── migrations/                   # Alembic versioned migrations (+ RLS policies)
│   ├── tests/                        # unit/, integration/, security_tenant/, contract/
│   └── pyproject.toml
├── frontend/                         # Next.js App Router + TS + Tailwind v4
│   ├── src/app/                      # Role-grouped routes
│   ├── src/components/               # ui/, layout/, domain/
│   ├── src/lib/                      # api-client, auth, schemas, formatters
│   ├── src/hooks/                    # TanStack Query hooks by domain
│   ├── src/stores/                   # Lightweight Zustand UI stores
│   └── tests/                        # Vitest + Playwright E2E
├── sandbox/                          # Isolated coding & SQL runner boundary (non-Docker — OQ-008)
├── infra/                            # Non-Docker setup scripts, process configs, CI workflows
└── README.md
```

---

## 4. Backend Architecture & API Standards

- **Runtime:** **Python 3.14.2** (target development environment, invoked via Windows Python launcher `py`).
  - **Virtual environment setup (Windows):**
    ```bat
    py -3.14 -m venv .venv
    .venv\Scripts\activate
    python --version
    ```
    Expected output: `Python 3.14.2`
  - **Compatibility status:** Live PyPI metadata check (2026-12-22, no packages installed) confirmed Python 3.14 wheels/pure-Python distributions exist for the core FastAPI stack; specific caveats (`openpyxl`, `pyzbar`, `pytesseract`, `httptools` trove classifier, `weasyprint` native libs vs. pure-Python `reportlab`, and `rq` POSIX `os.fork()` on Windows) are tracked in [OPEN_QUESTIONS.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/OPEN_QUESTIONS.md) (`OQ-002`). Do **not** downgrade to Python 3.12 or 3.13.
- **Framework:** FastAPI + Pydantic v2 + SQLAlchemy 2.0 (async `asyncpg` or sync `psycopg3` — confirm in Phase 1) + Alembic.
- **API Versioning:** Prefix all endpoints with `/api/v1/...`. Breaking changes require `/api/v2`.
- **Standard API Contract:**
  - Consistent error envelope: `{ "error": { "code", "message", "details", "request_id" } }`.
  - Cursor or deterministic offset pagination with explicit `total` and `page_size` bounds (`max=100`).
  - Idempotency keys (`Idempotency-Key` header) required on sensitive mutations (bulk imports, offers, consent revocations, appeal submissions, resume uploads).
- **Primary API Route Groups:**

| Prefix | Domain |
|---|---|
| `/api/v1/auth` | Login, refresh, logout, activation, password reset, `/me` |
| `/api/v1/tenants` | Universities, colleges, departments, seasons, institution config, bulk import |
| `/api/v1/students` | Profiles, academics, targets, dual resumes, privacy settings, minor status |
| `/api/v1/consents` | Grant, list, revoke (Consent Firewall), privacy requests |
| `/api/v1/evidence` | Upload, ledger, snapshots, 3-panel review, credential/complexity/contribution/NDA/security |
| `/api/v1/connectors` | GitHub OAuth/App link, repo selection, sync, revoke; connector health |
| `/api/v1/skills` & `/api/v1/taxonomy` | Canonical skills, ESCO/O\*NET/NSQF versioned mappings, state engine |
| `/api/v1/roles` & `/api/v1/gaps` | Campus requirements, role approval, JD extraction, student & industry gaps |
| `/api/v1/learning` & `/api/v1/mentors` | Paths, tasks, interventions, mentor assignments, walkthroughs/vivas |
| `/api/v1/events` | Open college events & registrations (distinct from drives/workshops) |
| `/api/v1/assessments` & `/api/v1/mock-drives` | Question banks, mock drives, attempts, code submissions, AI interview |
| `/api/v1/eligibility` & `/api/v1/appeals` | Policies, versions, simulation, evaluations, appeals |
| `/api/v1/approvals` | Central human-in-the-loop review inbox & overrides |
| `/api/v1/drives` & `/api/v1/comms` | Campus drives, calendar/clash check, scheduling agent, bulk mail, inbox parsing (P2) |
| `/api/v1/recruiter/campus` | Partnerships, requirements, drives, candidates, shortlists, interviews, offers |
| `/api/v1/recruiter/marketplace` | Marketplace jobs, discovery, saved candidates, contact requests, pipeline, interviews, offers |
| `/api/v1/notifications` | Shared cross-portal inbox, read status, delivery tracking |
| `/api/v1/analytics` & `/api/v1/fairness` | Placement, cohort, mock, learning, fairness diagnostics, accreditation exports |
| `/api/v1/audit` & `/api/v1/incidents` | Placement Flight Recorder, access logs, AI automation logs, breach management |
| `/api/v1/integrations` & `/api/v1/health` | Live/readiness probes, per-integration status (`Active/Sandbox/Disconnected/Degraded`) |

---

## 5. Authentication, Authorization & Tenant Isolation

- **Token Architecture:** Short-lived JWT access token (e.g., 15 min, signed Ed25519 or RS256/HS256 via env secret) + rotating opaque refresh token (e.g., 7–14 days, HTTP-only, `Secure`, `SameSite=Lax`, hashed in PostgreSQL `user_sessions` table for instant revocation).
- **Authorization Pipeline:** FastAPI dependency enforces:
  1. Valid active user session (not deactivated / not revoked).
  2. Server-derived `tenant_id` (from active `RoleAssignment`, **never** trusting raw client body/query `tenant_id` without membership verification).
  3. Permission check (`resource:action` policy table).
  4. Resource/ABAC check (own student record, assigned mentor student, time-bound active `recruiter_tenant_access`, active student `consent_record`, channel separation check).
- **PostgreSQL Row-Level Security (RLS):** Transaction-scoped `SET LOCAL app.tenant_id = ...` / `app.user_id = ...` / `app.role = ...` inside every DB transaction (compatible with **Neon PgBouncer transaction pooling**!).

---

## 6. Event-Driven Architecture (Transactional Outbox Pattern)

To guarantee cross-portal consistency without losing events or blocking requests:
1. Domain service writes authoritative state change **AND** inserts row into `outbox_events` (`event_id`, `event_type`, `aggregate_type`, `aggregate_id`, `tenant_id`, `payload_json`, `version`, `idempotency_key`, `status=pending`) in the **same PostgreSQL transaction**.
2. Dedicated **Outbox Relay** polls/listens (`FOR UPDATE SKIP LOCKED`) and dispatches events to background workers.
3. Consumers are **idempotent** (tracked via `processed_events(event_id, consumer_name)`).
4. Transient failures retry with exponential backoff + jitter; exhausted jobs move to a **Dead-Letter Queue (DLQ)** with alert in Governance & Audit.
5. Failed notification email **never** rolls back evidence verification, eligibility evaluation, or offer recording.

---

## 7. AI & Bounded Agentic Architecture

All AI calls route through `app/ai/` **Provider Abstraction Layer** (swappable adapters for Groq default LLM, Deepgram optional STT/TTS, or future enterprise/self-hosted models — zero vendor lock-in):

| Bounded Agent / Service | Allowed Input | Output Schema (Pydantic-validated) | Human Gate Required? |
|---|---|---|---|
| **1. Evidence Agent** | Permitted evidence snapshot / repo metadata | Extracted claims, files, observations, confidence, limitations | **Yes** — Officer/Mentor approves before `Verified` |
| **2. Skill Mapping Agent** | Observations + taxonomy catalog | Candidate ESCO/O\*NET/NSQF codes, confidence, rationale | **Yes** — Reviewer confirms low-confidence mappings |
| **3. Gap Agent** | Verified/evidence-linked skills + role spec | Matched/missing/weak/stale skill breakdown | Advisory (deterministic core + narrative) |
| **4. Learning Path Agent** | Skill gap + mock drive weaknesses | Proposed evidence-producing tasks & milestones | Officer/Mentor review when assigned as intervention |
| **5. Assessment Agent** | Approved role + rubric template | Draft aptitude/coding/interview questions | **Yes** — Officer approves before publishing to bank |
| **6. Scheduling Agent** | Constraints (rooms, exams, availability) | Proposed conflict-free drive/interview slots | **Yes** — Officer confirms schedule |
| **7. Reporting Agent** | Pre-computed approved metrics JSON | Plain-language narrative draft citing denominators | **Yes** — Draft labeled clearly; source metrics immutable |
| **Resume & Document Intelligence** | Uploaded resume PDF text | Draft claims diff vs profile + missing evidence alerts | **Yes** — Never auto-verifies or auto-rejects |
| **Predictive Support Signal** *(Module 25)* | Non-minor cohort metrics | Support indicator factors + uncertainty interval | **Yes** — Officer-only, never recruiter or unapproved student |
| **Ed Assistant** *(Student — P2)* | Student's own permitted profile/gaps/tasks | Conversational guidance + deep links | Strictly read-only, bounded tool allowlist (`OQ-006`) |

**Mandatory AI Guardrails:**
- **Structured JSON outputs** strictly validated by Pydantic; invalid responses discarded & logged.
- **Prompt-injection defense:** Untrusted external inputs (emails, uploaded PDFs, GitHub READMEs, code comments) delimited strictly as data, never executable instructions; zero unrestricted shell/DB tool access.
- **Audit logging:** Every invocation logs `agent_name`, `prompt_version`, `model_id`, `tenant_id`, `input_refs`, `output_json`, `confidence`, `latency_ms`, `token_usage`, `cost_estimate`, `human_reviewer_id`, `outcome` in `ai_execution_logs`.
- **Rate limits & budgets:** Per-tenant token/request quotas and cost monitoring dashboards.
- **Fallback:** On timeout/429/invalid schema → log error, display `"AI advisory temporarily unavailable"`, keep deterministic CRUD/rules/drives running seamlessly.

---

## 8. Background Worker & Coding Sandbox Isolation (Non-Docker)

- **Infrastructure Decision (`DEC-022`):** CampusProof IQ operates **without Docker or Docker Compose** in development and production.
- **Native Development Baseline (Windows 11):** Python **3.14.2** (`.venv` via `py -3.14`), FastAPI (`uvicorn`), Next.js (`pnpm`/`npm`), **native PostgreSQL 18.3 Windows service** (`postgresql-x64-18`), and Alembic migrations.
- **Services Requiring Separate Phase Decisions (Do Not Auto-Select):**
  - **Cache / Rate Limiting / Broker (`OQ-021`):** Managed cloud Redis, native Windows-compatible Redis fork (e.g., Memurai), or PostgreSQL-backed rate-limiting/locking for early dev (no Docker).
  - **Background Job Processing (`OQ-001`):** Native Windows-compatible options include **Celery** (`--pool=solo` on Windows dev, standard worker on Linux host/PaaS), PostgreSQL-backed outbox/task worker (e.g., `SKIP LOCKED` relay), or **ARQ/Taskiq** if async-first. Note: **RQ** relies on POSIX `os.fork()` and is **incompatible with native Windows**.
  - **Coding & SQL Evaluation Sandbox (`OQ-008`):** Untrusted code must **never** execute inside the FastAPI process. Non-Docker production isolation options to evaluate in Phase 5 include a **managed code-execution sandbox API** (e.g., hosted Judge0 / cloud sandbox service, subject to budget & DPA), a **dedicated hardened OS/VM worker** (e.g., Linux VM with restricted user, `systemd`/cgroups/AppArmor/Bubblewrap, no network, CPU/RAM/time caps), or **microVM/serverless isolated execution** outside the app host. Local dev fallback: manual/mentor review flow or clearly labeled dev-only disabled sandbox flag.
- **PDF Generation Note:** `weasyprint` requires native Pango/Cairo/GDK-PixBuf OS libraries on Windows; evaluate native GTK runtime installation vs. pure-Python **`reportlab`** as a simpler Windows-native option during Phase 7.

---

## 9. Deployment, Observability & Environment Separation (Non-Docker)

| Environment | Non-Docker Approach | Data Policy |
|---|---|---|
| **Local Dev (Windows 11 Native)** | Python 3.14.2 `.venv` + FastAPI, Next.js dev server, **native PostgreSQL 18.3 Windows service** (`postgresql-x64-18`), Alembic. Redis/worker/storage/email/AV/sandbox use deferred dev-safe adapters (`OQ-001`, `OQ-008`, `OQ-009`, `OQ-021`). | Synthetic seed data only; no real student PII |
| **Staging / UAT** | Managed non-Docker application hosting (e.g., native Python/ASGI PaaS or Linux VM with `systemd` + reverse proxy) + managed PostgreSQL branch + staging storage/email adapters (vendors TBD) | Anonymized/test institutional data; automated E2E + security tests |
| **Production** | Native Python/ASGI deployment (managed PaaS or hardened Linux VM w/ `systemd`, Gunicorn/Uvicorn, Nginx/Caddy) + Next.js hosting + **managed PostgreSQL** (e.g., Neon or equivalent w/ PITR) + managed/private object storage, email, AV, and isolated sandbox service (**no Docker/Compose required**; vendors pending `OQ-009`) | Encrypted at rest + TLS 1.3; strict secret manager; real PII under DPDP governance |

**Non-Docker Production Deployment Approaches to Evaluate (`OQ-009`):**
1. **Managed Application Hosting (PaaS):** Native Python buildpack/runtime hosting for FastAPI & workers + managed frontend hosting for Next.js + managed PostgreSQL/Redis/object storage (lowest ops burden; no Docker required).
2. **Native Linux VM / Bare-Metal Hosting:** `systemd`-managed Python 3.14 venv processes (FastAPI/Uvicorn + worker) and Node.js Next.js behind Nginx/Caddy TLS reverse proxy, paired with managed PostgreSQL & object storage (full OS control for institutional/on-prem deployments).
3. **Hybrid Enterprise / Institutional Deployment:** Dedicated managed PostgreSQL + S3-compatible storage with per-college isolation and native process deployment.

*(No paid hosting vendor is selected or locked in during Phase 0.)*

**Observability Stack:**
- Structured JSON logs (`structlog`) with `request_id`, `tenant_id`, `user_id` (no PII/secrets/tokens).
- Health probes: `/api/v1/health/live` (process up) and `/api/v1/health/ready` (DB + Redis + storage connectivity).
- Metrics (OpenTelemetry / Prometheus compatible): HTTP latency, error rates, queue depth/DLQ count, AI latency/token usage, auth failures, cross-tenant denial count.
- Error tracking & alerting (e.g., Sentry/equivalent — optional paid service, approve before enabling).
