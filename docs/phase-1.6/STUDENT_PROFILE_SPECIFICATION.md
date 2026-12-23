# CampusProof IQ — Student Profile Specification

> **Phase:** 1.6  
> **Model:** `StudentProfile`, `StudentCareerPreferences`, `StudentProfessionalLink`

---

## 1. Personal & Academic Summary Fields

- **Personal (`PATCH /api/v1/students/me/personal`):** `display_name`, `legal_name`, `profile_photo_ref` (path-traversal guarded), `bio`, `city`, `state_or_region`, `country_code` (2-letter uppercase ISO), `preferred_language`, `availability_status`.
- **Academic Summary (`PATCH /api/v1/students/me/academic-summary`):** `graduation_year` (`1990..2100`).
- **Protected Fields (Mass-Assignment Blocked):** `user_id`, `tenant_id`, `department_id`, `student_type`, `institutional_student_id`, `placement_status`, `is_minor`, `profile_visibility` (managed only via `/me/visibility`), and `account_status`.
- **Optimistic Concurrency:** Optional `expected_updated_at` returns `409 Conflict` if stale.

---

## 2. Career Preferences & Professional Links

- **Career Preferences (`PUT /api/v1/students/me/career-preferences`):** `preferred_roles`, `preferred_industries`, `preferred_locations`, `employment_types` (deduplicated & length-bounded), `internship_interested`, `full_time_interested`, `higher_education_interested`, `objective`, `available_from`.
- **Professional Links (`PUT /api/v1/students/me/links`, `DELETE /api/v1/students/me/links/{kind}`):**
  - Allowed `kind` values are resolved dynamically from Phase 1.5 config `student.profile.allowed_link_kinds` (default `["linkedin", "github", "portfolio", "other"]`).
  - URLs must use `http://` or `https://` with a valid host and no control characters (`javascript:`, `data:`, `file:` rejected).
