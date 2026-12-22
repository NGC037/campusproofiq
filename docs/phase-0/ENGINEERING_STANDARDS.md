# CampusProof IQ — Engineering Standards & Definition of Done

> **Phase:** 0 — Commercial SaaS Quality, Architecture & Delivery Standards  
> **Core Rule:** *A feature is NEVER complete merely because its UI renders or its API returns `200 OK`.*

---

## 1. Clean Architecture & Modularity

- **Backend Module Layout:** Each domain package under `backend/app/modules/<domain>/` maintains strict layer separation:
  - `router.py` — HTTP transport, auth/permission dependencies, input/output DTOs (thin layer, zero business logic).
  - `schemas.py` — Pydantic v2 DTOs (`extra="forbid"` on mutating requests; distinct `Create`, `Update`, `Response`, `Summary` schemas).
  - `service.py` — Business rules, domain invariants, transaction orchestration, outbox event emission, audit logging.
  - `repository.py` — Parameterized SQLAlchemy queries scoped by `tenant_id` / caller context.
  - `models.py` — SQLAlchemy ORM definitions (no leaking ORM objects directly out of routers!).
  - `events.py` — Versioned domain event payload definitions.
- **No Cross-Module Table Reaching:** Module A mutates Module B's data strictly via Module B's service interface or domain events—never by importing B's private repository directly.
- **Frontend Feature Layout:** Shared primitives (`components/ui`), reusable domain widgets (`components/domain`), typed API hooks (`hooks/`), Zod validation schemas (`lib/schemas`), zero direct raw `fetch` inside page components.

---

## 2. Naming & Code Conventions

| Layer | Convention | Example |
|---|---|---|
| **Python modules/functions/vars** | `snake_case` | `eligibility_service.py`, `evaluate_policy_version()` |
| **Python classes / Pydantic DTOs** | `PascalCase` | `EligibilityPolicyCreate`, `StudentSkillResponse` |
| **TypeScript components / types** | `PascalCase` | `EvidenceReviewPanel.tsx`, `SkillStateBadge` |
| **TS hooks / utilities / vars** | `camelCase` | `useStudentSkillGraph`, `formatDenominator` |
| **PostgreSQL tables / columns** | `snake_case`, plural tables | `student_skills`, `eligibility_evaluations` |
| **REST API routes** | `/api/v1/` + plural `kebab-case` | `/api/v1/eligibility-policies/{id}/evaluate` |
| **Domain event types** | `entity.action` (past tense) | `evidence.verified`, `consent.revoked`, `offer.issued` |
| **Audit event codes** | `UPPER_SNAKE` or dotted | `ELIGIBILITY_OVERRIDE`, `CROSS_TENANT_DENIED` |
| **Environment variables** | `UPPER_SNAKE_CASE` | `DATABASE_URL`, `GROQ_API_KEY` |

---

## 3. Type Safety & API Contracts

- **Backend:** Strict Python type hints enforced via `mypy` / `pyright` (strict mode on core/services) + `ruff` lint/format.
- **Frontend:** TypeScript `strict: true`, `noUncheckedIndexedAccess: true`, ESLint + Prettier; zero untyped `any` without documented justification.
- **Contract Single Source of Truth:** FastAPI auto-generates OpenAPI 3.1 schema → CI regenerates TypeScript client types (`openapi-typescript`) and fails PR if frontend types drift from backend schema.
- **Backward Compatibility:** Breaking API changes require versioning (`/api/v2`) or deprecation window.

---

## 4. Database & Migration Discipline

- Every schema change goes through **Alembic** (`alembic revision --autogenerate`, manually inspected!).
- Zero destructive migrations in production without **expand-and-contract** pattern (add nullable → backfill → enforce → remove old column in later release).
- Every migration creating a tenant-owned table MUST include its **PostgreSQL RLS policy** and composite `(tenant_id, ...)` indexes in the same migration.
- Test both `upgrade head` and `downgrade -1` in CI against a clean isolated PostgreSQL database (CI-provisioned native PostgreSQL service or dedicated test schema/database — no Docker required).
- Never seed fake/mock institutional records into production migrations; keep dev/test seed scripts isolated under `scripts/seed/`.

---

## 5. Logging, Error Handling & Observability

- **Structured JSON Logging (`structlog`):** Include `timestamp`, `level`, `request_id`, `tenant_id`, `user_id`, `route`, `duration_ms`, `status_code`. **Strictly redact** passwords, JWTs, OAuth tokens, cookies, API keys, and sensitive PII.
- **Custom Domain Exceptions:** Map cleanly in FastAPI global exception handler to structured error responses (`400`, `401`, `403`, `404`, `409`, `422`, `429`, `500`). Never return raw SQL errors or Python stack traces to clients.
- **Correlation:** Propagate `X-Request-ID` across API → DB audit → Outbox event → Worker → External call logs.

---

## 6. Testing Strategy & Required Coverage

| Test Layer | Tooling | Mandatory Scope |
|---|---|---|
| **Unit Tests** | `pytest` / `Vitest` | Skill state machine invariants, eligibility deterministic evaluator, fairness suppression math, Consent Firewall rules, JD/resume parser edge cases, CSV validation |
| **Integration Tests** | `pytest` + dedicated test PostgreSQL DB (+ configured cache/storage adapters) | Full API → DB → RLS → Outbox → Worker round-trips, Alembic upgrade/downgrade, signed URLs (local dev adapter or staging S3), idempotent event replay |
| **Security & Tenant Isolation Tests** | Dedicated `tests/security_tenant/` suite | **100% of tenant endpoints** tested for cross-tenant read/write/export IDOR, role escalation, expired recruiter access, revoked token reuse, masked pre-acceptance contact, NDA leak prevention, SSRF & upload magic-byte rejection |
| **AI Contract & Fallback Tests** | Mocked LLM provider adapters | Malformed JSON handling, prompt-injection delimiter checks, timeout graceful fallback, minor exclusion from predictive signals |
| **End-to-End (E2E) Tests** | **Playwright** | Multi-role browser tests across Student, T&P Officer, Mentor, Recruiter, College Admin covering all core workflows (`WF-01`–`WF-16`) + responsive breakpoints (`360–1920px`) |
| **Accessibility Tests** | `axe-core` in Playwright | Automated WCAG AA violations check on key portal views + keyboard focus checks |
| **Sandbox Security Tests** | Dedicated sandbox test harness | Infinite loop kill, RAM limit kill, network blocked (`ECONNREFUSED`/`ENETUNREACH`), host fs blocked |

---

## 7. Security Testing & CI/CD Pipeline

Every Pull Request must pass:
1. **Formatting & Linting:** `ruff check`, `ruff format --check`, `eslint`, `prettier --check`.
2. **Type Checks:** `mypy` / `pyright` (backend), `tsc --noEmit` (frontend).
3. **OpenAPI Drift Check:** Generated TS types match committed spec.
4. **Secret Scanning:** `gitleaks` / `trufflehog` (blocks commits containing secrets!).
5. **Dependency Vulnerability Scanning:** `pip-audit`, `pnpm audit` (fail on Critical/High unmitigated).
6. **SAST:** `bandit` / `semgrep`.
7. **Automated Tests:** Unit, Integration, Tenant Isolation negative tests, Sandbox tests, smoke E2E.
8. **Human Code Review:** Min 1 peer review; security-sensitive modules (auth, RLS, consent, eligibility, sandbox, billing) require senior/lead approval.

---

## 8. Environment Separation & Release Management

- **Local (`dev`)** → **Staging (`uat`)** → **Production (`prod`)**. Never test against production DB or reuse prod API keys locally.
- Feature flags for gradual rollout (e.g., `FEATURE_ED_ASSISTANT`, `FEATURE_EMAIL_PARSING`, `FEATURE_MARKETPLACE`).
- Versioned, reproducible release artifacts (locked Python dependencies + built Next.js output) promoted identically from Staging → Production via CI/CD (**non-Docker deployment per `DEC-022`**).
- Written rollback runbook for every release (DB expand-and-contract guarantees safe app rollback).

---

## 9. Definition of Done (DoD)

A feature/requirement is marked **Complete** ONLY when **all** of the following hold true:
- [ ] Matches accepted Requirement ID & Acceptance Criteria in `REQUIREMENTS_CATALOG.md`.
- [ ] Operates on authoritative shared backend records (zero duplicate/mock shadow state).
- [ ] Server-side auth, RBAC/ABAC, tenant RLS, channel separation, and consent guards implemented & tested.
- [ ] Input validation (Pydantic + Zod), error handling, loading/empty/error/disabled UI states complete.
- [ ] Domain events emit via Transactional Outbox; critical actions append to `audit_events` (Flight Recorder).
- [ ] Unit + Integration + cross-portal/negative security tests written and passing in CI.
- [ ] Responsive (`360–1920px`) and keyboard-accessible with visible focus states.
- [ ] Zero hardcoded secrets, zero unapproved paid API lock-ins, honest integration status indicators.
- [ ] Documentation & OpenAPI schema updated; peer review approved.
