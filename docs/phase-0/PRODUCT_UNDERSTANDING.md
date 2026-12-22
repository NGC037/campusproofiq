# CampusProof IQ — Product Understanding

> **Phase:** 0 — Product Discovery, Requirements Baseline & Technical Foundation  
> **Document Status:** Baseline Draft (Pending Product Owner Sign-Off)  
> **Last Updated:** 2026-12-22  
> **Product Type:** Commercial Multi-Tenant B2B SaaS — Agentic Placement Intelligence Platform

---

## 1. Executive Summary

**CampusProof IQ** is a commercial, production-grade, consent-led, multi-tenant **Agentic Placement Intelligence Platform** designed for colleges, universities, Training & Placement (T&P) departments, mentors/assessors, students, and recruiters.

It replaces fragmented campus placement operations—static PDF resumes, spreadsheet-based eligibility filters, reactive post-season training, unverified skill claims, and uncoordinated drives—with **one authoritative, shared, auditable system of record** built around three core institutional differentiators:

1. **Evidence-to-Outcome Loop** — Every student skill claim is backed by verifiable evidence linked to canonical taxonomies (ESCO, O\*NET, NSQF). Skill gaps drive personalized, evidence-producing learning tasks and mock drives whose outcomes update the skill graph, eligibility, and placement results.
2. **Placement Flight Recorder** — Every candidacy-affecting action, AI recommendation, eligibility evaluation, human override, appeal, and recruiter access is recorded as an append-only, immutable, replayable event timeline linked to exact input snapshots and policy versions.
3. **Consent Firewall & Student Control Plane** — Students control granular, purpose-specific consents across evidence connectors, recruiter discovery, and document sharing. Withdrawal propagates across connectors, background jobs, derived views, dynamic resumes, and recruiter visibility without erasing unrelated independently sourced evidence.

**Non-Negotiable Scope Context:**
- This is a **commercial SaaS product** for real institutional adoption—not a hackathon demo, prototype, MVP shortcut, or UI-only application.
- **AI assists; humans decide.** No AI agent or predictive model may independently verify a certificate, approve/reject a candidate, modify eligibility, publish a drive, or label a student as "at-risk"/"failing" without authorized human review.

---

## 2. Source Documents Reviewed & Authority Hierarchy

Because several older documents contain hackathon-era shortcuts or superseded designs, the following precedence order applies:

| Priority | Source | Location / Form | Notes |
|---|---|---|---|
| **1 (Highest)** | Product Owner Explicit Phase 0 Instructions | Current Phase 0 request | Supersedes all older docs (e.g., commercial SaaS bar, confirmed scope exclusions in `PRODUCT_DECISIONS_REGISTER.md`) |
| **2** | Portal Redesign Blueprints (TP Officer, Recruiter, Student, College Admin) | Inline specifications in Phase 0 request | Supersede older consolidated doc where they refine scope (dual resume, Talent Marketplace, minimal Principal portal, 11-page TP Officer nav) |
| **3** | Uploaded Technical Approach / Tech Stack Slide | `media_1797961958512_0516faf0.jpg` | Confirms FastAPI, Next.js, Tailwind v4, Recharts, Neon Postgres, Groq, Deepgram, S3; contains internal Celery vs RQ discrepancy (see `OPEN_QUESTIONS.md`) |
| **4** | `CampusProof IQ - Consolidated Solution Document.pdf` (39 pp.) | Attached PDF | Primary reference for 27 modules, 23 data flows, 7 bounded agents, invariants, edge cases, DPDP/fairness design. Some sections outdated (hackathon schedule, mock providers, Node/Prisma mention, single-tenant-only student assumption, and superseded auth items recorded in `PRODUCT_DECISIONS_REGISTER.md`) |
| **5 (Baseline Problem)** | `EdTech.pdf` (6 pp.) | Attached PDF | Original problem statement (Quasar 5.0 / VPPCOE). Baseline context; some statements superseded (e.g., "student never uploads PDF") |

> **Audit Note:** Standalone workspace files `Student-and-College-Admin-Portal.txt` and `TP-Officer-and-Recruiters-Portal.txt` are not present in `c:\Users\Neha\campusproofiq`. Discovery used the complete inline portal blueprints supplied in the Phase 0 request.

---

## 3. Core Problems Solved

| Problem Domain | Status Quo Pain | CampusProof IQ Solution |
|---|---|---|
| **Trust** | Unverified claims in static PDF resumes | Evidence-gated Skill Graph with 5 explicit states (`Claimed`, `Observed`, `Evidence-linked`, `Verified`, `Expired`), provenance, confidence, and freshness |
| **Timing** | Reactive training after hiring season begins | Proactive cohort skill-gap heatmaps, Industry Skill-Gap Profiler, pre-season interventions, and mock drives |
| **Matching** | Keyword filtering / opaque scores | Explainable, reason-coded recruiter matching against verified skills and approved role specifications |
| **Workflow** | Disconnected spreadsheets, emails, forms | Unified versioned eligibility rules, scheduling clash checks, appeals, drives, interviews, and offers on shared records |
| **Governance** | Black-box AI, weak privacy & audit | Bounded advisory AI, mandatory human approval gates, Consent Firewall, DPDP-aligned controls, fairness diagnostics, Placement Flight Recorder |

---

## 4. Product Principles & System Invariants

These invariants must hold true across every backend service, portal, background job, and AI agent:

1. **Single Authoritative Record:** One Student Profile, one Evidence Ledger, one Skill Graph, one Role/Drive/Offer record per business event—shared across all authorized portals. No duplicate shadow tables or disconnected portal silos.
2. **Evidence Before Verification:** No skill may enter `Verified` without a linked evidence/verification record satisfying policy. Stale/expired evidence cannot silently remain `Verified`.
3. **Narrow Claims Before Broad Labels:** Repository presence alone does not verify skill mastery for every team member. Complexity and individual contribution are evaluated separately. AI-generated-code detection scores are **never** used to penalize or reject students.
4. **Human Approval Before Candidacy Impact:** AI outputs are stored separately from verified facts and human decisions. Every candidacy-affecting action requires an authorized human actor.
5. **Versioned Rules Before Decisions:** Eligibility policies, taxonomy mappings, and assessment rubrics are immutable once used. Every evaluation records exact policy version + immutable input snapshot + reason codes.
6. **Appeals Never Erase History:** An appeal links to the original evaluation snapshot and records its own review, evidence, and resolution without overwriting the original decision.
7. **Consent Withdrawal Propagates End-to-End:** Revoking consent disables connector tokens, stops queued jobs, reassesses derived views, suppresses restricted recruiter visibility, refreshes dynamic resumes, and preserves audit history—without erasing unrelated independently sourced evidence.
8. **Strict Channel Separation:** In the Recruiter Portal, **Campus Placement** (college-mediated, seasonal, time-bound) and **Talent Marketplace** (independent, always-on) share candidate intelligence services but **never** merge applications, pipelines, interviews, offers, or analytics.
9. **Dual Resume Integrity:** Both original uploaded PDF resumes (explicitly marked unverified) and dynamically generated CampusProof IQ resumes (clearly distinguishing verified vs. claimed skills and excluding NDA/withdrawn items) are supported when authorized.
10. **No Universal Employability Score / Bare Rejection:** Students never see a bare "Rejected" or unapproved predictive risk label; recruiters never see opaque AI-only rankings or internal T&P notes.
11. **Tenant Isolation & Server-Side Enforcement:** Every request resolves tenant/scope server-side from the authenticated session, enforced at both API and PostgreSQL layers (RLS + service guards).
12. **Append-Only Auditability:** All critical reads, writes, approvals, overrides, exports, consents, and AI executions produce immutable audit events.

---

## 5. End-to-End Domain Architecture (27 Logical Modules + Redesign Additions)

| Domain Group | Modules / Capabilities |
|---|---|
| **Identity, Access & Tenancy** | Identity, Authentication & Roles (M01); Tenant, University, College & Department Management (M02); Bulk Account Import (College Admin addition) |
| **Student Profile & Privacy** | Student Profile & Academic Records (M03); Consent & Privacy Control Plane / Consent Firewall (M04); Under-18 DPDP Safeguards |
| **Evidence & Verification** | Evidence Connectors & Ingestion (M05); Evidence Ledger & Normalization (M06); Credential Verification (M07 — QR/URL/signature/manual issuer); Project Complexity & Individual Contribution (M08); Confidentiality & NDA/IP Protection (M09); Code Security Scanning (M10) |
| **Skills & Taxonomy** | Canonical Skill Taxonomy + ESCO/O\*NET/NSQF Versioned Mapping (M11); Skill Proof & Verification State Engine (M12 — 5 states + expiry) |
| **Intelligence & Learning** | Role & Company Requirement Management (M13); Industry Skill-Gap Profiler (M14); Student Gap Analysis (M15); Learning Paths & Evidence-Producing Tasks (M16); Mentorship & Interventions (expanded); Campus Events (Student Portal addition) |
| **Assessments & Sandbox** | Mock Drive & Assessment Management (M17 — Aptitude, Coding/SQL, AI Mock Interview); Coding Evaluation Sandbox (M26) |
| **Eligibility, Drives & Approvals** | Declarative Versioned Eligibility Engine & Appeals (M18); T&P Review, Approval & Override Inbox (M19); Drive Scheduling & Communications / Bulk Mail (M20); Email Inbox Parsing Integration (M27) |
| **Dual-Channel Recruitment** | Company Registration, Verification & College Partnerships (added); Recruiter Candidate Search & Explainable Matching (M21); Campus Placement Drives/Interviews/Offers; Independent Talent Marketplace (Jobs, Discovery, Saved Candidates, Contact Requests, Pipeline, Interviews, Offers — added) |
| **Documents & Assistant** | Dynamic Resume Generation + Dual Resume Centre (M24, updated); Resume & Document Intelligence (replaces legacy ATS Screener); Floating **Ed** Chat + Voice Assistant (Student Portal addition — scope confirmation pending) |
| **Governance, Analytics & Audit** | Fairness Diagnostics, Cohort/Placement Analytics, Accreditation Exports (M22); Audit & Placement Flight Recorder (M23); Advisory Predictive Support Signals (M25); Centralized Cross-Portal Notification Service |

---

## 6. User Roles & Portals Overview

| Role | Portal / Workspace | Data Scope | Primary Function |
|---|---|---|---|
| **Student** (`college_connected` or `independent`) | Student Portal (7 sections) | Own record only | Dynamic profile, evidence submission, consents, target roles/gaps, events, company/mock drives, learning, appeals, Ed assistant, offers |
| **T&P Officer** | T&P Officer Portal (11 sections) | Assigned college tenant | End-to-end placement operations: directory, evidence verification, mentoring/interventions, roles & eligibility, drives/assessments, recruiters/comms, review/appeals, analytics, governance/audit, settings |
| **Mentor / Assessor** | Mentor Portal *(dedicated UI spec pending)* | Assigned students & evaluations | Evidence attestation, supervised walkthroughs/vivas, practical assessments, intervention plans & progress review |
| **Recruiter** | Recruiter Portal (14 sections, dual-channel) | Company workspace + approved time-bound college drives + opted-in marketplace pool | Company onboarding, Campus Placement (partnerships, requirements, drives, candidates, interviews, offers) + Talent Marketplace (jobs, discovery, saved, contacts, pipeline, interviews, offers) |
| **College Administrator (Principal)** | College Admin Portal (3 sections, minimal) | Assigned college tenant (summary + accounts) | High-level placement overview & consolidated reports, individual/bulk account onboarding (CSV/Excel, activation links), basic role access, institution settings, critical audit/security alerts |
| **Department Coordinator** | Department Scope *(dedicated UI spec pending)* | Assigned department cohort | Cohort monitoring, support follow-up, department-level reports |
| **University Administrator** | University Scope *(dedicated UI spec pending)* | All colleges under university | Cross-college metrics/heatmaps, hierarchy & policy governance, university-level accreditation reports |
| **Platform Support / Main Admin** | Platform Admin Scope *(dedicated UI spec pending)* | Platform infrastructure & company verification (no unrestricted student PII) | Tenant onboarding, platform-level company verification, connectors, security & incident oversight, restricted audited support |

---

## 7. Non-Goals & Explicit Exclusions

| Item | Status | Reason |
|---|---|---|
| **Automatic hiring / rejection by AI** | **Prohibited** | Violates human-oversight invariant (`EdTech.pdf`, Consolidated Doc) |
| **Universal employability score / ATS auto-reject** | **Prohibited** | Explicitly replaced by explainable skill evidence & Resume Intelligence |
| **AI-generated-code detection penalties** | **Prohibited** | Unreliable; fairness & integrity policy forbids penalizing students on detector scores |
| **Permanent recruiter access to college directory** | **Excluded** | Replaced by time-bound, drive-specific access records |
| **Generic "Assign Candidates to Hiring Managers"** | **Excluded** | Explicitly removed in Recruiter Portal specification |
| **Recruiter-facing GitHub Verification page** | **Excluded** | GitHub analysis belongs to shared intelligence / T&P verification only |
| **Operational placement queues in Principal Portal** | **Excluded** | Explicitly excluded to keep College Admin Portal minimal (3 sections) |
| **Passwords inside CSV/Excel bulk import files** | **Prohibited** | Users must activate via secure time-limited email links |
| **Unverified legal/compliance guarantees** | **Non-claim** | Software supports DPDP / NAAC / NIRF alignment; cannot guarantee legal compliance or placement uplift |
| **Hackathon shortcuts (synthetic-only production, mock creds)** | **Superseded** | Production SaaS standard applies; sandbox adapters permitted only in dev/staging or unconfigured environments with explicit status labels |

---

## 8. Key Commercial & Operational Nuances

- **Business Model (hypothesis from Consolidated Doc, unverified market quote):** Institution-paid B2B SaaS (placement office buyer), optional usage add-ons (assessments, AI, sandbox, messaging), enterprise integrations/SSO/private deployment, optional institution-controlled recruiter/marketplace services.
- **Scale Target:** Single college → University (multi-college) → Multi-university SaaS, supporting both college-connected students and independently registered Talent Marketplace candidates.
- **Regulatory Context:** India DPDP Act 2023 + Rules 2025 (primary). Fairness diagnostics informed by four-fifths impact-ratio benchmark (advisory diagnostic, not a legal pass/fail verdict in India) and directional principles from EU AI Act / NYC Local Law 144. Formal legal review required before commercial go-live with real student/minor data.
- **Accessibility & Responsiveness:** Keyboard navigation, visible focus states, WCAG AA contrast target, responsive across `360px`, `768px`, `1024px`, `1440px`, and `1920px`.

---

## 9. Companion Phase 0 Documents

- [REQUIREMENTS_CATALOG.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/REQUIREMENTS_CATALOG.md) — Complete ID'd requirements with acceptance criteria
- [PORTAL_AND_ROLE_MATRIX.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/PORTAL_AND_ROLE_MATRIX.md) — Navigation, RBAC/ABAC, data visibility & cross-portal matrix
- [WORKFLOW_CATALOG.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/WORKFLOW_CATALOG.md) — 16+ end-to-end workflows with preconditions, DB effects, events & edge cases
- [SYSTEM_ARCHITECTURE.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/SYSTEM_ARCHITECTURE.md) — Frontend, backend, AI, event-driven & deployment architecture
- [DATABASE_ARCHITECTURE.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/DATABASE_ARCHITECTURE.md) — Entities, ERD, RLS, dual-channel & versioning schema
- [SECURITY_AND_GOVERNANCE.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/SECURITY_AND_GOVERNANCE.md) — Security baseline, DPDP, Consent Firewall & Flight Recorder
- [INTEGRATION_REGISTER.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/INTEGRATION_REGISTER.md) — External APIs, paid service analysis, credentials & failure modes
- [PRODUCT_DECISIONS_REGISTER.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/PRODUCT_DECISIONS_REGISTER.md) — Confirmed decisions, outdated items, conflicts & exclusions
- [IMPLEMENTATION_ROADMAP.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/IMPLEMENTATION_ROADMAP.md) — Phased production build sequence & exit gates
- [ENGINEERING_STANDARDS.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/ENGINEERING_STANDARDS.md) — Clean architecture, testing, CI/CD & definition of done
- [OPEN_QUESTIONS.md](file:///C:/Users/Neha/campusproofiq/docs/phase-0/OPEN_QUESTIONS.md) — Decisions requiring product owner / legal approval before Phase 1
