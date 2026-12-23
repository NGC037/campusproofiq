# CampusProof IQ — Student Domain Architecture (Phase 1.6)

> **Phase:** 1.6  
> **Migration Head:** `0012_student_domain_foundation`  
> **Key Decisions:** `DEC-001`, `DEC-014`, `DEC-016`, `DEC-019`, `DEC-022`, `DEC-023`, `DEC-024`

---

## 1. Modular Monolith Layout

- **ORM Models:**
  - `backend/app/db/models/students.py` (`StudentProfile`, extended with personal & visibility fields)
  - `backend/app/db/models/student_domain.py` (`StudentAcademicRecord`, `StudentCareerPreferences`, `StudentSkill`, `StudentPortfolioRecord`, `StudentConsent`, `StudentProfessionalLink`, `StudentSectionCompletion`)
- **Schemas (DTOs):** `backend/app/schemas/student.py` (strict `extra="forbid"` request validation, safe URL validation, pagination envelope)
- **Service Layer:** `backend/app/services/student_service.py` (`StudentService` + pure `compute_completeness_snapshot`)
- **API Layer:** `backend/app/api/v1/students.py` (mounted at `/api/v1/students`)
- **Database Migration:** `backend/migrations/versions/0012_student_domain_foundation.py`

---

## 2. Student Identity & Lifecycle (`DEC-024`)

- Every student has at most one `student_profiles` row (`user_id` unique FK).
- `college_connected` students require a non-null `tenant_id` (`colleges.id`); `independent` students must have `tenant_id IS NULL`.
- Tenant association and `student_type` cannot be altered through student profile editing endpoints.
- Account lifecycle (`pending_activation`, `active`, `suspended`, `deactivated`) remains governed by Phase 1.3 `AuthService` and Phase 1.4 `InstitutionService`.
