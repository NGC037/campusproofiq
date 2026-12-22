# CampusProof IQ — Product Decisions Register

> **Phase:** 0 — Tracking Confirmed Decisions, Superseded Requirements, Exclusions & Conflicts  
> Any future scope change or product-owner clarification appends a new row here with date, rationale, and impacted documents.

---

## 1. Confirmed Decisions & Explicit Exclusions

| ID | Decision | Status | Supersedes / Source | Impacted Areas |
|---|---|---|---|---|
| `DEC-001` | **MFA is explicitly excluded** from the agreed CampusProof IQ product scope (supersedes all MFA references in original source documents, including TOTP, SMS OTP, WebAuthn-as-MFA, enrollment/verification/recovery, middleware, DB fields, APIs, UI, and config). Standard password auth, session management, RBAC, tenant isolation, rate limiting, and audit trails remain intact. | **Confirmed (Excluded)** | PO explicit instruction; **supersedes** CSD pp. 3/8/22, TPO §7.2, REC §8 | Auth, DB, Security, All Portals |
| `DEC-002` | **Commercial production SaaS standard** — NOT a hackathon demo, prototype, MVP shortcut, or UI-only app. | **Confirmed** | PO Phase 0 prompt; **supersedes** CSD 36-hour hackathon plan & "synthetic-only prod" assumptions | Architecture, Testing, Security, CI/CD, Roadmap |
| `DEC-003` | **Backend stack: Python + FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Alembic** (modular monolith). | **Confirmed** | CSD §6 + TS; **supersedes** old 51-page blueprint mention of Node.js + Prisma | Backend, OpenAPI codegen, Deployment |
| `DEC-004` | **Frontend stack: Next.js (App Router) + React + TypeScript + Tailwind CSS v4 + shadcn/ui + Recharts + TanStack Query + Zustand + React Hook Form + Zod.** | **Confirmed** | CSD §6 + TS (complementary) | Frontend, Design System |
| `DEC-005` | **Dual Resume Centre** supporting *both* (1) Original Student-Uploaded PDF (preserved, labeled unverified) and (2) Dynamic CampusProof IQ Resume (generated from approved profile, verified vs. claimed labeled, NDA/withdrawn excluded). | **Confirmed** | REC §5 + STU P2; **supersedes** `EdTech.pdf` p. 4 ("student never uploads PDF") | Student Portal, Recruiter Portal, Resume Service, Storage |
| `DEC-006` | **Dual-Channel Recruiter Portal** under ONE company account: **Campus Placement** (college-mediated, time-bound, seasonal) + **Talent Marketplace** (always-on, independent jobs, opted-in college + independent students). Separate applications, pipelines, interviews, offers & analytics. | **Confirmed** | REC Blueprint; **expands** CSD single-channel campus search | Recruiter Portal, DB Schema, RBAC, Analytics, Notifications |
| `DEC-007` | **Minimal College Admin (Principal) Portal** with exactly **3 sidebar sections**: `Dashboard`, `Users & Access`, `Administration`. Operational placement queues, verification, drives, and risk labels excluded from Principal UX. | **Confirmed** | ADM Blueprint; **supersedes** broader College Admin wording in CSD §3 | College Admin Portal, RBAC |
| `DEC-008` | **No passwords in bulk CSV/Excel imports.** Accounts created `pending_activation` and activated via secure, single-use, time-limited email links. | **Confirmed** | ADM §2.2B | Bulk Import, Auth, Email |
| `DEC-009` | **11-destination T&P Officer Portal** navigation including new dedicated `Settings & Policies` destination. | **Confirmed** | TPO Blueprint; **supersedes** earlier 10-page T&P layout | T&P Officer Portal |
| `DEC-010` | **7-destination Student Portal** navigation (`Home`, `Profile & Evidence`, `Target & Gap`, `Events`, `Drives`, `Learning`, `Privacy & Consent`). | **Confirmed** | STU Blueprint | Student Portal |
| `DEC-011` | **ATS Resume Screener replaced by Resume & Document Intelligence** — extracts claims vs. profile and flags missing evidence; never outputs unexplained employability score or auto-rejects. | **Confirmed** | TPO P3G | Evidence & Verification, AI |
| `DEC-012` | **No generic "Assign Candidates to Hiring Managers" & no Recruiter GitHub Verification page**; no permanent college student-directory access (time-bound drive-specific access only). | **Confirmed** | REC §13 | Recruiter Portal, Access Control |
| `DEC-013` | **One unified company registration & partnership approval workflow** for both self-registered and college-invited companies. Company Identity Verification (Platform Admin) ≠ College Partnership Approval (T&P Officer). | **Confirmed** | REC §3, TPO P7B | Recruiter, T&P Officer, Platform Admin |
| `DEC-014` | **Five-state Skill Verification Engine** (`Claimed`, `Observed`, `Evidence-linked`, `Verified`, `Expired`); no skill enters `Verified` without approved evidence. | **Confirmed** | ET, CSD M12, TPO P3H | Skill Graph, DB, All Portals |
| `DEC-015` | **AI-generated-code detection scores prohibited** for misconduct accusations, penalties, or rejections. | **Confirmed** | ET §4, CSD §2/§8, TPO P3D | Verification, Integrity, Fairness |
| `DEC-016` | **Human-in-the-loop mandatory** for all candidacy-affecting decisions; AI outputs stored separately; overrides require mandatory reason & audit trail. | **Confirmed** | ET, CSD, TPO | All AI agents, Review & Appeals |
| `DEC-017` | **Transactional Outbox Pattern** with idempotent consumers, retries & DLQ for all cross-portal domain events and notifications. | **Confirmed** | TPO §6.3, REC §7.3 | Backend, Workers, Notifications |
| `DEC-018` | **Provider-abstracted AI layer** (Groq LLM default, Deepgram optional voice per TS slide) — advisory only, zero vendor lock-in, graceful fallback on outage. | **Confirmed (Vendor Approval Pending)** | TS + CSD Case 18 | AI, Integrations |
| `DEC-019` | **India DPDP Act 2023 + Rules 2025 alignment** including Consent Firewall propagation, data-principal rights, breach tracking, and under-18 safeguards (no behavioral risk profiling of minors). | **Confirmed** | ET §4, CSD §8, TPO P10 | Privacy, Consent, Predictive |
| `DEC-020` | **Fairness diagnostics are advisory only** (4/5ths impact ratio benchmark + small-sample suppression; restricted demographic table). | **Confirmed** | ET §4, CSD §8/App A, TPO P9G | Analytics, Fairness, DB |
| `DEC-021` | **Python 3.14.2 development baseline** invoked via Windows Python launcher (`py -3.14 -m venv .venv`). Do not downgrade to Python 3.12 or 3.13. Dependency compatibility caveats tracked in `OPEN_QUESTIONS.md` (`OQ-002`). | **Confirmed** | PO baseline update (`py --version` → `Python 3.14.2`) | Backend, Dev Setup, CI/CD, Docker |
| `DEC-022` | **Non-Docker / non-Docker Compose architecture:** CampusProof IQ will be developed and operated without Docker or Docker Compose. Local development targets Windows 11 native tooling: Python 3.14.2 (`.venv`), FastAPI, Next.js, native PostgreSQL 18.3 Windows service, and Alembic. Production deployment must not require Docker/Compose. Non-Docker alternatives for Redis, background jobs, object storage, transactional email, malware scanning, and coding sandbox remain deferred to their corresponding phase decisions (without weakening production security). | **Confirmed** | PO explicit infrastructure decision | Local Dev, CI/CD, Testing, Sandbox, Deployment, All Services |
| `DEC-023` | **Role & Account Management Boundary (`OQ-004`):** College Admin (Principal) owns institutional account lifecycle (create, bulk import, activate/deactivate) and top-level institutional role assignments (no cross-tenant or platform escalation). T&P Officer owns placement operations, evidence/review policies, and operational placement permissions. | **Confirmed** | PO Phase 1.1 decision | RBAC, College Admin Portal, T&P Officer Portal |
| `DEC-024` | **Dual-Scope Student Schema (`OQ-005`):** Use nullable `student_profiles.tenant_id` paired with `student_type` (`college_connected` \| `independent`) and a strict database `CHECK` constraint requiring `tenant_id IS NOT NULL` for college-connected students and `tenant_id IS NULL` for independent students. | **Confirmed** | PO Phase 1.1 decision | Database Schema, RLS, Student & Marketplace |
| `DEC-025` | **PostgreSQL-Backed Transactional Outbox & Worker (`OQ-001`):** Use a PostgreSQL-backed transactional outbox relay and worker for initial asynchronous processing. Do not introduce Celery, RQ, ARQ, or an external message broker at this stage. | **Confirmed** | PO Phase 1.1 decision | Async Processing, Notifications, Workers |
| `DEC-026` | **PostgreSQL-Backed Atomic Rate Limiting (`OQ-021`):** Use PostgreSQL-backed atomic rate limiting initially. No Redis dependency for initial development. | **Confirmed** | PO Phase 1.1 decision | Security, Auth, API Rate Limiting |
| `DEC-027` | **PostgreSQL 18 Local & CI Baseline (`OQ-016`):** Target PostgreSQL 18 locally (native `postgresql-x64-18` 18.3) and in CI. Production database provider and version remain subject to future approval and compatibility verification. | **Confirmed** | PO Phase 1.1 decision | Database, Alembic, CI |
| `DEC-028` | **SQLAlchemy Database Driver (Psycopg 3):** Use **Psycopg 3** (`psycopg[binary]`) with SQLAlchemy 2.0's asynchronous interface (`postgresql+psycopg://` via `create_async_engine`) for application operations and synchronous Psycopg 3 for Alembic migrations. | **Confirmed** | PO Phase 1.1 decision | Backend DB Layer, Alembic, Windows Runtime |

---

## 2. Outdated / Superseded Items Explicitly Retired

| Old Source Statement | Where It Appeared | Replaced By |
|---|---|---|
| "Privileged roles require MFA" | CSD pp. 3/8/22, TPO §7.2, REC §8 | `DEC-001` — Superseded and removed from baseline; standard secure password auth, session management, rate limiting, RBAC, tenant isolation & audit controls apply |
| "Node.js with Prisma for the hackathon build" | CSD p. 10 (citing older 51-p blueprint) | `DEC-003` — Python + FastAPI + SQLAlchemy + Alembic |
| "36-hour schedule / hackathon demo script / P0-lite" | CSD pp. 26–27 | `DEC-002` — Production `IMPLEMENTATION_ROADMAP.md` |
| "Student never uploads PDF" | `EdTech.pdf` p. 4 | `DEC-005` — Dual Resume Centre (Uploaded unverified + Dynamic profile-backed) |
| "Legacy 10-page T&P layout / stacked Verification Queue" | Prior app design referenced in TPO doc | `DEC-009` — 11-page redesign + 3-panel Verification Workspace |
| "ATS Resume Screener" | Prior app design referenced in TPO doc | `DEC-011` — Resume & Document Intelligence |
| "Recruiter GitHub Verification page / permanent directory / generic hiring-manager assignment" | Prior app design referenced in REC doc | `DEC-012` — Removed |
| "Broad College Admin managing local placement policies & operational oversight" | CSD p. 3 | `DEC-007` — Minimal 3-section Principal Portal |
| "Synthetic data only / mock email provider forever" | CSD hackathon sections | `DEC-002` — Dev/staging sandbox adapters with production cloud adapters behind config |

---

## 3. Identified Conflicts Pending Product Owner Resolution

*(Detailed decision options tracked in [OPEN_QUESTIONS.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/OPEN_QUESTIONS.md))*

1. **Celery vs. RQ Contradiction (`OQ-001`):** Uploaded tech stack slide says *"Redis cache + Celery jobs"* on the left and *"Redis + RQ"* on the right (CSD also says RQ). Windows dev cannot run RQ natively (`os.fork()`).
2. **Independent Students vs. College-Only Tenant Invariant (`OQ-005`):** CSD p. 13 says *"Every student belongs to exactly one tenant hierarchy"*, whereas Recruiter Marketplace requires *independently registered students*.
3. **Role/User Management Overlap (`OQ-004`):** Both College Admin (`Users & Access`) and T&P Officer (`Settings & Policies → Role & Permission Management`) mention role management — exact boundary needed to prevent privilege escalation.
4. **Target Company Fit % vs. "No Single Unexplained Percentage" (`OQ-013`):** Student Blueprint mentions *"Company-wise fit %"* while CSD warns *"no single unexplained percentage"*. Proposed resolution: show transparent ratio/breakdown alongside any summary %, never a bare opaque score.
5. **Recruiter Sidebar Count (`OQ-012`):** Recruiter spec lists 14 destinations textually but enumerates 16 clickable items (`Notifications`, `Company Profile`, `Settings & Access` listed separately under `ACCOUNT`).
6. **Missing Detailed Blueprints (`OQ-003`):** Detailed UI redesign specs exist for 4 portals (Student, T&P Officer, Recruiter, College Admin), NOT yet for **Mentor/Assessor**, **Dept Coordinator**, **University Admin**, and **Platform Support Admin**.
7. **Floating `Ed` Assistant Scope (`OQ-006`):** Mentioned in Student Blueprint + Deepgram/Groq on TS slide, not specified in CSD/`EdTech.pdf`.
8. **LeetCode Data Ingestion Feasibility (`OQ-007`):** Mentioned in `EdTech.pdf` + TS slide, but LeetCode lacks an official public OAuth API (scraping prohibited).
