# CampusProof IQ — Student Domain API Reference

> **Base Prefix:** `/api/v1/students`

---

## 1. Self-Service Student Endpoints (`/me/*`)

| Method & Path | Purpose |
|---|---|
| `GET /me/profile` | Full own profile, links, career preferences, and dynamic completeness. |
| `PATCH /me/personal` | Update permitted personal fields (optimistic concurrency via `expected_updated_at`). |
| `PATCH /me/academic-summary` | Update `graduation_year`. |
| `PUT /me/links` | Upsert validated external professional link (`student.profile.allowed_link_kinds`). |
| `DELETE /me/links/{kind}` | Remove external professional link. |
| `PUT /me/career-preferences` | Upsert career roles, industries, locations, employment types, and objective. |
| `GET /me/completeness` | Compute and return explainable profile completeness. |
| `GET /me/academics` | Paginated academic records (`limit`, `offset`, `include_archived`). |
| `POST /me/academics` | Create academic record (`verification_status = 'student_provided'`). |
| `PATCH /me/academics/{record_id}` | Update academic record (resets verification to `student_provided`). |
| `POST /me/academics/{record_id}/archive` | Soft-archive academic record. |
| `GET /me/skills` | Paginated dynamic student skills joined to `master_data_entries`. |
| `POST /me/skills` | Claim a master-data skill (`state = 'claimed'`). |
| `PATCH /me/skills/{student_skill_id}` | Update self-declared proficiency/experience/last_used_on. |
| `DELETE /me/skills/{student_skill_id}` | Delete claimed skill or archive non-claimed skill. |
| `GET /me/portfolio` | Paginated projects, experiences, and achievements (`record_type` filter). |
| `POST /me/portfolio` | Create project, experience, or achievement (`student_provided`). |
| `PATCH /me/portfolio/{record_id}` | Update portfolio record. |
| `POST /me/portfolio/{record_id}/archive` | Soft-archive portfolio record. |
| `GET /me/visibility` | Current visibility and active consent summary. |
| `PUT /me/visibility` | Update profile visibility (consent-gated). |
| `GET /me/consents` | Paginated append-only consent history. |
| `POST /me/consents` | Grant or withdraw consent (`institution_sharing`, `recruiter_discovery`, `marketplace`). |
| `GET /me/history` | Paginated profile change audit history. |

---

## 2. Authorized Institutional / Platform Read Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /{student_id}/profile` | Authorized tenant staff (`college_admin`, `tp_officer`, `department_coordinator`, `mentor`) or `platform_support_admin` read. Denies cross-tenant, independent students, other students, and recruiters. |
| `GET /{student_id}/completeness` | Authorized completeness read. |
| `GET /{student_id}/history` | Authorized profile audit history read. |
