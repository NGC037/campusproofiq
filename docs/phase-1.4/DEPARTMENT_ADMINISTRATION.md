# CampusProof IQ — Department Administration

> **Phase:** 1.4  
> **Authorization:** `college_admin` (tenant-scoped only)  
> **RLS Policy:** Tenant-isolated via `departments` FORCE RLS policy (Phase 1.2)

---

## 1. Endpoints

| Method & Path | Purpose |
|---|---|
| `POST /api/v1/institution/departments` | Create a new department in the caller's tenant. |
| `GET /api/v1/institution/departments` | List departments in the caller's tenant. |
| `GET /api/v1/institution/departments/{department_id}` | Retrieve single department details. |
| `PATCH /api/v1/institution/departments/{department_id}` | Update permitted department metadata (name/status/details). |
| `POST /api/v1/institution/departments/{department_id}/archive` | Soft-archive/deactivate a department (no physical delete). |

---

## 2. Data Integrity & Security Rules

- **Unique Codes per Tenant:** Enforces uniqueness of department code within the tenant; duplicate codes return a safe conflict error (`409`).
- **Cross-Tenant Protection:** Both application-layer authorization (`college_admin` tenant check) and PostgreSQL `FORCE ROW LEVEL SECURITY` guarantee Tenant A cannot view, modify, or archive Tenant B departments.
- **No Physical Deletion:** Departments are soft-archived (`archive` endpoint) to preserve historical foreign-key integrity across memberships, import records, and future placement records.
- **Audit & Outbox:** Every creation, update, and archive writes an append-only hash-chained audit record and enqueues `institution.department.changed`.
