# CampusProof IQ — Profile Completeness Engine

> **Phase:** 1.6  
> **Configuration Key:** `student.profile.completeness` (Phase 1.5 registry)  
> **Persistence Table:** `student_section_completions`

---

## 1. Dynamic Configuration & Inheritance

- Completeness rules are **never hardcoded**. They are resolved at runtime via `resolve_configuration(session, key="student.profile.completeness", scopes={"department": ..., "tenant": ..., "university": ...})`.
- Supports `college_connected` vs `independent` differences via `independent_overrides` (e.g., independent students are not required to supply `graduation_year`).
- Tenant or university administrators can override section weights and required fields using Phase 1.5 governance APIs without code changes.

---

## 2. Explainable Calculation

- Returns `overall_percentage` (weighted sum of completed sections), `completed_sections`, `incomplete_sections`, `optional_sections`, per-section `missing_fields`, actionable `guidance`, and `config_scope` / `config_version`.
- Snapshots are persisted in `student_section_completions` after relevant profile, academic, career, or skill updates.
- Profile completeness **never** represents skill verification, employability, or placement eligibility.
