# CampusProof IQ — Phase 1.2 Database Schema

> **Phase:** 1.2 — Database Foundation, Multi-Tenant Isolation & Governance  
> **DBMS:** PostgreSQL 18.3 (local native Windows service `postgresql-x64-18`)  
> **ORM & Migrations:** SQLAlchemy `2.0.59` (typed declarative mappings) + Psycopg `3.3.10` + Alembic `1.20.1`  
> **Alembic Head:** `0005_rls_and_tenant_isolation`

---

## 1. Entity-Relationship Overview

```mermaid
erDiagram
    UNIVERSITIES ||--o{ COLLEGES : "optional parent"
    COLLEGES ||--o{ DEPARTMENTS : owns
    USERS ||--o{ INSTITUTIONAL_MEMBERSHIPS : holds
    COLLEGES ||--o{ INSTITUTIONAL_MEMBERSHIPS : scopes
    DEPARTMENTS ||--o{ INSTITUTIONAL_MEMBERSHIPS : "composite (tenant_id, id)"
    USERS ||--o{ ROLE_ASSIGNMENTS : granted
    ROLES ||--o{ ROLE_ASSIGNMENTS : defines
    COLLEGES ||--o{ ROLE_ASSIGNMENTS : scopes
    USERS ||--o| STUDENT_PROFILES : "1:1 owner"
    COLLEGES ||--o{ STUDENT_PROFILES : "nullable (DEC-024)"
    DEPARTMENTS ||--o{ STUDENT_PROFILES : "composite (tenant_id, id)"
    COLLEGES ||--o{ AUDIT_CHAIN_HEADS : scopes
    AUDIT_CHAIN_HEADS ||--o{ AUDIT_EVENTS : anchors
    COLLEGES ||--o{ OUTBOX_EVENTS : scopes
```

---

## 2. Tables, Keys, Constraints & Indexes

### 2.1 Institutional Hierarchy (`0001_institutional_hierarchy`)

| Table | Purpose | Key Columns | Constraints & Indexes |
|---|---|---|---|
| `universities` | Optional top-level parent of colleges | `id` (UUID PK), `code` (UNIQUE), `name`, `description`, `website`, `country` (`'India'`), `state`, `city`, `status`, timestamps | `CHECK (status IN ('active','inactive','suspended'))`; `ix_universities_status` |
| `colleges` | Institutional tenant root (`tenant_id`) | `id` (UUID PK), `university_id` (nullable FK → `universities.id`, `ON DELETE SET NULL`), `code` (UNIQUE), `slug` (UNIQUE), `name`, `website`, `country`, `state`, `city`, `status`, `settings_json` (JSONB), timestamps | `CHECK (status IN ('pending','active','suspended','archived'))`; `ix_colleges_university_id`, `ix_colleges_status` |
| `departments` | Tenant-scoped academic department | `id` (UUID PK), `tenant_id` (FK → `colleges.id`, `RESTRICT`), `name`, `code`, `status`, timestamps | `UNIQUE (tenant_id, code)`, **`UNIQUE (tenant_id, id)`** (enables cross-tenant-safe composite FKs!); `CHECK (status IN ('active','inactive','archived'))`; `ix_departments_tenant_status` |

### 2.2 Identity & Role Assignments (`0002_identity_and_roles`)

| Table | Purpose | Key Columns | Constraints & Indexes |
|---|---|---|---|
| `roles` | Canonical 8-role catalog (seeded in migration) | `code` (PK), `display_name`, `scope_type`, `description`, `is_system`, `created_at` | `CHECK (scope_type IN ('platform','university','tenant','department','company','self'))` |
| `users` | Core identity (**zero MFA columns**) | `id` (UUID PK), `email`, `password_hash` (nullable until activation), `full_name`, `phone` (nullable), `account_status`, `email_verified_at`, `activated_at`, timestamps | Case-insensitive **`uq_users_email_lower`** on `lower(email)`; `CHECK (account_status IN ('pending_activation','active','suspended','deactivated'))`; `ix_users_account_status` |
| `institutional_memberships` | User ↔ university/college/dept link | `id` (UUID PK), `user_id` (`CASCADE`), `university_id`, `tenant_id`, `department_id`, `institutional_identifier`, `status`, `joined_at`, `ended_at`, timestamps | Composite FK `(tenant_id, department_id)` → `departments(tenant_id, id)`; `CHECK (department_id IS NULL OR tenant_id IS NOT NULL)`; `CHECK (tenant_id IS NOT NULL OR university_id IS NOT NULL)`; partial unique indexes `uq_inst_memberships_user_tenant`, `uq_inst_memberships_user_univ`, `uq_inst_memberships_tenant_ident` |
| `role_assignments` | Scoped RBAC assignments | `id` (UUID PK), `user_id` (`CASCADE`), `role_code` (FK → `roles.code`), `scope_type`, `university_id`, `tenant_id`, `department_id`, `membership_id`, `company_ref_id`, `granted_by_user_id`, `granted_at`, `revoked_at`, timestamps | Composite FK `(tenant_id, department_id)` → `departments(tenant_id, id)`; strict `ck_role_assignments_scope_columns_match`; **`uq_role_assignments_active`** with PostgreSQL **`NULLS NOT DISTINCT`** (`WHERE revoked_at IS NULL`) blocking duplicate active roles even with nullable scopes |

**Seeded Platform Roles (8 approved roles):**
`platform_support_admin` (`platform`), `university_admin` (`university`), `college_admin` (`tenant`), `tp_officer` (`tenant`), `department_coordinator` (`department`), `mentor` (`tenant`), `student` (`self`), `recruiter` (`company`).

### 2.3 Student Profiles (`0003_student_profiles` — `DEC-024`)

| Table | Key Columns | Constraints & Indexes |
|---|---|---|
| `student_profiles` | `id` (UUID PK), `user_id` (**UNIQUE** FK → `users.id`), `student_type` (`college_connected \| independent`), `tenant_id` (**nullable** FK → `colleges.id`), `department_id`, `institutional_student_id`, `graduation_year`, `bio`, `availability_status`, `placement_status`, `is_minor`, timestamps | **`ck_student_profiles_tenant_matches_student_type`** (`college_connected` ⇒ `tenant_id IS NOT NULL`; `independent` ⇒ `tenant_id IS NULL`); `ck_student_profiles_dept_requires_tenant`; composite FK `(tenant_id, department_id)` → `departments(tenant_id, id)`; `ck_student_profiles_graduation_year_range` (`1990–2100`); partial unique `uq_student_profiles_tenant_inst_id` |

### 2.4 Audit & Transactional Outbox (`0004_audit_and_outbox`)

| Table | Purpose | Key Constraints & Indexes |
|---|---|---|
| `audit_chain_heads` | Per-scope hash-chain lock head (`'platform'` or `'tenant:<uuid>'`) | PK `chain_key`; `ck_audit_chain_heads_chain_key_matches_tenant`; `last_seq >= 0`; `char_length(last_hash) = 64` |
| `audit_events` | Immutable append-only audit log | `UNIQUE (chain_key, chain_seq)`; `chain_seq >= 1`; `prev_hash` & `event_hash` len `64`; `ix_audit_events_tenant_occurred`, `ix_audit_events_resource`, `ix_audit_events_request_id`; **triggers blocking `UPDATE`, `DELETE`, and `TRUNCATE`** |
| `outbox_events` | Durable atomic domain event queue (`DEC-017`, `DEC-025`) | `UNIQUE (idempotency_key)`; `status` CHECK (`pending`, `processing`, `processed`, `failed`, `dead_letter`); partial hot indexes `ix_outbox_events_claimable` & `ix_outbox_events_stale_locks`; `ix_outbox_events_tenant_status` |

---

## 3. ORM Source Locations

- `backend/app/db/base.py` — `Base`, `UUIDPrimaryKeyMixin`, `TimestampMixin`, deterministic naming convention
- `backend/app/db/models/enums.py` — `StrEnum` canonical values
- `backend/app/db/models/hierarchy.py` — `University`, `College`, `Department`
- `backend/app/db/models/identity.py` — `RoleDefinition`, `User`, `InstitutionalMembership`, `RoleAssignment`
- `backend/app/db/models/students.py` — `StudentProfile`
- `backend/app/db/models/audit.py` — `AuditChainHead`, `AuditEvent`, `GENESIS_HASH`
- `backend/app/db/models/outbox.py` — `OutboxEvent`
