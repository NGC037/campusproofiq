# CampusProof IQ — Dynamic Student Skills (`DEC-014`)

> **Phase:** 1.6  
> **Table:** `student_skills`  
> **Master Data Category:** `skill`

---

## 1. Master-Data Integration

- Skills reference `master_data_entries.id` (category `skill`, `active = true`) rather than hardcoded skill lists or free-text names.
- Tenant-scoped master-data entries cannot be referenced across tenants.

---

## 2. Five Approved Skill States (`DEC-014`)

`claimed` · `observed` · `evidence_linked` · `verified` · `expired`

- Students may add skills (`POST /api/v1/students/me/skills`) **only** in `claimed` state, and update self-declared `proficiency` (`1..5`), `experience_years` (`0..80`), and `last_used_on`.
- Students cannot self-verify skills or set `verified_at` / `verified_by_user_id`.
- Removing a `claimed` skill deletes it; non-claimed skills are soft-archived via `archived_at`.
- No opaque AI employability or proficiency scores are generated.
