# CampusProof IQ — Student Academic Records

> **Phase:** 1.6  
> **Table:** `student_academic_records`

---

## 1. Capabilities

- Supports multiple structured qualifications per student (`GET/POST /api/v1/students/me/academics`, `PATCH`, `POST .../archive`).
- Fields: `qualification`, `institution_name`, `department_id` (validated against student's tenant via composite FK `(tenant_id, department_id)`), `specialization`, `starts_on`, `ends_on` (`ends_on >= starts_on`), `completion_status` (`in_progress`, `completed`, `withdrawn`), `score` (`0..1000`), `grading_scale`, `academic_year`, `semester`, `evidence_reference_id`.
- Soft archival via `archived_at` preserves historical academic records.

---

## 2. Verification Integrity

- Student-submitted or student-edited records always enter `verification_status = 'student_provided'` and `source = 'student'`.
- Students cannot set `verification_status` to `verified` or `under_review`.
- Editing a previously verified record resets `verification_status` back to `student_provided`.
