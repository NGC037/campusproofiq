# CampusProof IQ — Projects, Experience & Achievements

> **Phase:** 1.6  
> **Table:** `student_portfolio_records`

---

## 1. Unified Portfolio Model

`student_portfolio_records` stores structured student records across three `record_type` values:
- `project` — title, role, description, team/individual flag (`is_team`), `technologies`, `starts_on`/`ends_on`, `external_url`, `evidence_reference_id`.
- `experience` — internships, employment, volunteering (`category_entry_id` validated against `experience_type` master data), `organization`, `role`, duration, `technologies`.
- `achievement` — certifications and awards (`category_entry_id` validated against `achievement_category` master data), `organization` (issuer), `credential_identifier`, `external_url` (credential URL), issue/expiry dates (`starts_on`/`ends_on`).

---

## 2. Verification & Provenance

- All student-created/edited records carry `verification_status = 'student_provided'` and `source = 'student'`.
- Presence of an `external_url` or `credential_identifier` never marks a record as verified.
- Records are soft-archived via `POST /api/v1/students/me/portfolio/{record_id}/archive`.
