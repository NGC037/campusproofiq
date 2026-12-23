# CampusProof IQ — Student Domain Security & Row-Level Security

> **Phase:** 1.6  
> **Migration:** `0012_student_domain_foundation`

---

## 1. PostgreSQL Row-Level Security (RLS)

All 7 new student-domain tables (`student_academic_records`, `student_career_preferences`, `student_skills`, `student_portfolio_records`, `student_consents`, `student_professional_links`, `student_section_completions`) have:
- `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
- `{table}_scope_access` policy permitting access only under:
  1. `app_is_platform_scope()`, OR
  2. `tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id()`, OR
  3. `EXISTS (SELECT 1 FROM student_profiles sp WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id())`.
- Trigger `app_student_domain_tenant_matches()` enforcing `NEW.tenant_id IS NOT DISTINCT FROM student_profiles.tenant_id` on every `INSERT` or `UPDATE`.

---

## 2. Audit RLS & Provenance

- `audit_events_student_profile_history` allows students to read their own `resource_type = 'student_profile'` audit events.
- `audit_chain_heads_isolation` and `audit_events_insert` permit `self`-scoped independent student profile audit events on the `platform` chain while blocking arbitrary writes.
- Sensitive PII is never duplicated into `audit_events.metadata_json`.

---

## 3. Mass Assignment & Authorization Controls

- All request schemas use `ConfigDict(extra="forbid")`, rejecting attempts to mutate `tenant_id`, `user_id`, `student_type`, `role_code`, `account_status`, `placement_status`, or `verification_status`.
- Recruiters (`role_code = 'recruiter'`) are explicitly denied unrestricted access to `/{student_id}/*` endpoints.
- Independent students (`tenant_id IS NULL`) are invisible to all college tenant queries.
