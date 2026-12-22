# CampusProof IQ — Production Implementation Roadmap

> **Phase:** 0 — Sequenced Commercial SaaS Build Plan  
> **Guiding Rule:** Vertical slices built on authoritative shared records—no disconnected UI mocks, no fake integrations, no skipped security/testing gates. Every phase concludes with automated tests, cross-portal verification, and stakeholder sign-off.

---

## Phase Sequence Overview

```mermaid
flowchart LR
    P0["Phase 0: Discovery & Baseline (Current)"] --> P1["Phase 1: Core Foundation, Auth & Tenancy"]
    P1 --> P2["Phase 2: Student Profile, Consent Firewall & Admin Portal"]
    P2 --> P3["Phase 3: Evidence Ledger, GitHub & Skill Graph"]
    P3 --> P4["Phase 4: Roles, Gap Analysis, Learning & Mentoring"]
    P4 --> P5["Phase 5: Mock Drives & Coding Sandbox"]
    P5 --> P6["Phase 6: Eligibility, Appeals & Drive Orchestration"]
    P6 --> P7["Phase 7: Dual-Channel Recruiter Portal & Resumes"]
    P7 --> P8["Phase 8: Analytics, Fairness, Flight Recorder & Ed"]
    P8 --> P9["Phase 9: Hardening, Security Audit & Launch"]
```

---

## Detailed Phase Breakdown & Exit Gates

### Phase 0 — Discovery, Requirements Baseline & Technical Foundation *(Current)*
- **Deliverables:** All 12 Phase 0 documentation files approved; `OPEN_QUESTIONS.md` blocking items (`OQ-001`–`OQ-005`, `OQ-008`, `OQ-009`) resolved by Product Owner.
- **Exit Gate:** Written approval on stack decisions (Celery vs RQ, Neon/S3/Email vendors, independent student schema). Python 3.14.2 baseline confirmed (`DEC-021`).

### Phase 1 — Repository Scaffolding, Core Infrastructure, Auth & Multi-Tenancy
- **Scope:**
  - Initialize Git repo, native Windows 11 development setup (Python 3.14.2 `.venv`, FastAPI, Next.js, native PostgreSQL 18.3 service, Alembic), CI pipelines (lint, typecheck, unit, security scan). Non-Docker service decisions (`Redis`, `Worker`, `Object Storage`, `Email`) tracked in `OPEN_QUESTIONS.md`.
  - FastAPI modular monolith skeleton, Alembic baseline, PostgreSQL **RLS** with `SET LOCAL` transaction helpers, **Transactional Outbox** + worker + DLQ, structured logging, `/health/live` & `/health/ready`.
  - Auth: Argon2id, short-lived JWT + rotating revocable HTTP-only refresh cookie, activation/reset links, rate limiting, `RoleAssignment` RBAC/ABAC guards.
  - Append-only SHA-256 hash-chained `audit_events` (app role lacks `UPDATE`/`DELETE`).
  - Next.js App Router + Tailwind v4 + shadcn/ui + OpenAPI-generated typed client + auth shells.
- **Exit Gate:** Automated cross-tenant negative test suite passes (`100%` denial + audit event); token rotation/revocation tested; CI green.

### Phase 2 — College Admin (Principal) Portal, Student Core Profile & Consent Firewall
- **Scope:**
  - **College Admin Portal (3 sections):** Institutional Dashboard shell, Create Account, Bulk CSV/Excel Account Import (validate → preview → confirm → activation emails, zero passwords), Manage Users, Basic Roles, Institution Details & Academic Config, Critical Audit/Security view.
  - **Student Core Profile & Academics:** Dynamic authoritative profile, versioned academic records, DOB/under-18 minor flag + parental consent gate.
  - **Consent Service & Privacy Requests:** Granular purpose-specific consents, DPDP privacy request tracking (`access/correction/withdrawal/deletion/export/grievance`), Consent Firewall propagation infrastructure.
  - **Centralized Notification Service:** In-app notification centre + deep links + email adapter (sandbox/prod).
- **Exit Gate:** Principal imports batch CSV with valid/duplicate/invalid rows; students activate via email link; deactivated account loses session immediately; Consent Firewall revokes test grant and emits audit chain.

### Phase 3 — Evidence Ledger, Verification Workspace, GitHub & Skill Graph
- **Scope:**
  - Shared **Evidence Ledger** & immutable snapshots, private S3 storage w/ signed URLs + malware scan hook.
  - Scoped read-only **GitHub OAuth/App** connector (repo selection, commit/contributor ingestion, fork detection).
  - Non-repo evidence submission (certificates, labs, competitions, projects, internships, mentor attestations).
  - **Canonical Skill Taxonomy** (`ESCO`, `O*NET`, `NSQF` versioned mappings) + **5-State Skill Verification Engine** (`Claimed`, `Observed`, `Evidence-linked`, `Verified`, `Expired` + scheduled expiry job).
  - **T&P Officer 3-Panel Evidence Review Workspace** + AI Evidence/Skill Mapping agents (bounded, Pydantic-validated, human approval gate, fallback tested).
  - Certificate verification (QR/URL/signature/manual issuer confirmation), Project Complexity & Individual Contribution, NDA/Confidentiality declarations, Authorized Code Security Scanning (redacted secrets).
- **Exit Gate:** E2E Workflow 1 (Student submits GitHub + certificate → Officer reviews → Skill moves `Verified` → Student sees update → Revoking GitHub stops sync & keeps certificate intact). Non-GitHub student reaches `Verified`.

### Phase 4 — Role Requirements, Gap Analysis, Learning Paths, Mentorship & Events
- **Scope:**
  - Role Requirements & AI JD Intelligence (draft → officer approval).
  - Student **Target & Gap** (transparent skill breakdowns, matched/missing/weak/stale).
  - **Industry Skill-Gap Profiler** (dated, sample-bounded cohort demand vs. verified skills).
  - **Learning Paths & Evidence-Producing Tasks** (completed task writes to Evidence Ledger → triggers re-verification).
  - **Student Support & Mentoring** (T&P Officer support workspace, Mentor allocation, Mentor Portal baseline UI, walkthroughs/vivas/attestations, pre/post outcome tracking).
  - **College Events** (distinct from Drives & Assigned Workshops).
- **Exit Gate:** E2E Workflow 2 (Role JD → Gap detected → Task assigned → Mentor reviews evidence → Skill verified → Gap closed). Mentor restricted strictly to assigned students.

### Phase 5 — Mock Drives, Question Bank & Isolated Coding Evaluation Sandbox
- **Scope:**
  - Question bank CRUD & versioning, AI Question Generator (draft → officer approval).
  - 3-stage **Mock Drives**: Aptitude (randomized), Machine Test (coding/SQL), Role-based AI/Structured Interview (text + optional Deepgram voice with consent).
  - Hardened isolated **Coding & SQL Evaluation Sandbox** (non-Docker isolation — separate hardened VM/OS sandbox or managed execution API per `OQ-008`: zero network/host access, CPU/RAM/time caps, non-root, test-case runner).
  - Personal Mock Drive Report (scores, weak topics, reason codes, `incomplete` ≠ `failed`, leak flagging, trend tracking).
- **Exit Gate:** Malicious/infinite-loop code submission safely killed without host/network exposure; student receives full personal report; approved results update skill observations & learning recommendations.

### Phase 6 — Eligibility Engine, Appeals, Review Inbox & Campus Drive Orchestration
- **Scope:**
  - Declarative **Versioned Eligibility Policy Builder** + read-only **Dry-Run Simulation** + deterministic evaluation with immutable input snapshot & reason codes.
  - **Eligibility Appeals** (original evaluation NEVER overwritten; linked appeal + resolution).
  - **Central Review & Approval Inbox** (mandatory reason on every override).
  - **8-Step Campus Drive Creation Wizard**, unified calendar, **Scheduling Agent** with conflict detection, Bulk Mailing templates & delivery logs.
- **Exit Gate:** E2E Workflow 4 (Policy v1 evaluated → student appeals → officer resolves with new linked record → original preserved). Replay of stored snapshot reproduces byte-identical evaluation. Calendar detects overlapping rooms/exams/drives.

### Phase 7 — Dual-Channel Recruiter Portal & Dual Resume Centre
- **Scope:**
  - Unified **Company Registration** (self-reg + college invite → Platform Admin verification + single T&P Officer partnership approval + time-bound `recruiter_tenant_access`).
  - **Campus Placement Workspace** (Partnerships, Requirements, Drives, Drive Candidates, Interviews & Selection, Placement Offers synced with Student & T&P Officer through joining status).
  - **Talent Marketplace Workspace** (Independent student registration + opt-in policy, Marketplace Jobs, Explainable Candidate Discovery, Saved Candidates, Contact Requests w/ masked contact until accepted, Independent Pipeline w/ embedded Interviews & Offers).
  - **Dual Resume Centre** (Original Uploaded PDF unverified + Dynamic Profile-Backed PDF w/ NDA/revoked exclusion, ResumeAccessLog) + **Resume & Document Intelligence** (replaces legacy ATS screener).
  - **Dual-Channel Hiring Analytics** (strictly separated Campus vs. Marketplace).
- **Exit Gate:** All 32 Recruiter QA items pass; expired college access blocks campus reads while leaving Marketplace active; contact details hidden pre-acceptance; revoking consent blocks future resume downloads & suppresses recruiter views.

### Phase 8 — Analytics, Fairness Diagnostics, Flight Recorder, Extra Portals & Extensions
- **Scope:**
  - Full **T&P Officer Analytics & Reports** (Placement, Cohort Skills, Learning Effectiveness, **Advisory Predictive Support Signals** w/ minor exclusion, **Fairness Diagnostics** w/ 4/5ths benchmark + small-sample suppression, **NAAC/NIRF-style Accreditation Exports**, optional achievement-only leaderboards).
  - **Placement Flight Recorder UI** (full visual decision replay), Privacy/Breach Management UI, Settings & Policies (all tabs + Integrations Health panel).
  - Dedicated UI completions for **Department Coordinator**, **University Admin**, **Platform Support Admin** portals (following UI spec approval `OQ-003`).
  - **Optional P2 Enhancements (gated by approval):** Floating **Ed** Chat + Voice (`OQ-006`), Email-to-Drive Inbox Parsing (`OQ-010`), Open Badges 3.0 / W3C VC JSON-LD export, `pgvector` semantic search enhancement, SIS/ERP/LMS custom connectors.
- **Exit Gate:** All 20 TP Officer acceptance checklist items pass end-to-end across live multi-role test accounts; Flight Recorder replays complete student decision history.

### Phase 9 — Production Hardening, Security/Load Testing & Institutional Launch
- **Scope:**
  - External/internal OWASP & penetration test (tenant isolation, IDOR, SSRF, sandbox escape, upload validation, prompt injection).
  - Load/performance testing (concurrent mock drives, bulk imports, search, analytics, outbox throughput).
  - Accessibility (`WCAG AA`, keyboard nav) & responsive audit (`360/768/1024/1440/1920px`).
  - Disaster recovery drill (Neon PITR restore + audit hash-chain verification).
  - Legal DPDP review & signed DPAs (Groq, Deepgram, Email, Cloud Storage).
  - Production monitoring, alerting, runbooks, and phased institutional onboarding (pilot college → university → multi-tenant).
- **Exit Gate:** Zero critical/high security findings; DR drill passed; legal sign-off completed; runbooks & SLO dashboards live.
