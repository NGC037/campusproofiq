# CampusProof IQ — Database Architecture

> **Phase:** 0 — Logical & Physical Relational Data Model Blueprint  
> **DBMS:** PostgreSQL (Local native Windows service detected: **PostgreSQL 18.3** `postgresql-x64-18`; Production target: managed PostgreSQL such as **Neon PostgreSQL** or equivalent, pending `OQ-009`/`OQ-016` — **no Docker**)  
> **Migrations:** Alembic (versioned, forward/backward tested, zero destructive auto-sync)

---

## 1. Core Data Architecture Principles

1. **Single System of Record:** One authoritative PostgreSQL schema shared across all portals—never separate databases per portal.
2. **Tenant-Aware Isolation (`tenant_id` + RLS):** Every college-scoped table carries `tenant_id UUID NOT NULL` with composite FK integrity and PostgreSQL Row-Level Security (RLS) driven by transaction-local `SET LOCAL app.tenant_id`.
3. **Dual-Scope Student Support (Critical Discovery):** To support *both* `college_connected` students (under college governance) AND `independent` Talent Marketplace students (`REC Mod B`), `student_profiles.tenant_id` is **nullable** *only when* `student_type = 'independent'`, enforced by a `CHECK` constraint:
   ```sql
   CHECK (
     (student_type = 'college_connected' AND tenant_id IS NOT NULL) OR
     (student_type = 'independent' AND tenant_id IS NULL)
   )
   ```
   *(Pending final PO confirmation: `OQ-005` — alternative option is a dedicated `student_tenant_memberships` join table or platform-owned sentinel scope.)*
4. **Strict Channel Separation:** Campus Placement and Talent Marketplace records **never** share mutable status rows. Separate tables (`campus_applications`, `campus_shortlists`, `campus_interviews`, `campus_offers` vs. `marketplace_applications`, `marketplace_pipeline_entries`, `marketplace_interviews`, `marketplace_offers`) with explicit `channel` discriminator on `recruitment_outcomes`.
5. **Immutable Versioning & Append-Only Histories:** Policies (`eligibility_policies`), taxonomy mappings (`taxonomy_mappings`), evidence snapshots (`evidence_snapshots`), evaluations (`eligibility_evaluations`), appeals (`appeals`), skill state events (`student_skill_events`), and audit logs (`audit_events`) are **never overwritten**.
6. **Separation of AI Suggestions from Facts:** AI outputs live in `ai_suggestions` / `ai_execution_logs`, never mutating verified fields directly without a human review record or deterministic engine policy.
7. **Neon PgBouncer Compatibility:** Because managed Neon uses PgBouncer transaction pooling, RLS session variables MUST use `SET LOCAL` inside explicit DB transactions—never connection-level `SET`.

---

## 2. High-Level Entity-Relationship Diagram

```mermaid
erDiagram
    UNIVERSITIES ||--o{ TENANTS : contains
    TENANTS ||--o{ DEPARTMENTS : has
    TENANTS ||--o{ PLACEMENT_SEASONS : runs
    USERS ||--o{ ROLE_ASSIGNMENTS : holds
    USERS ||--o| STUDENT_PROFILES : owns
    USERS ||--o| RECRUITER_ACCOUNTS : operates
    COMPANIES ||--o{ RECRUITER_ACCOUNTS : employs
    COMPANIES ||--o| COMPANY_VERIFICATIONS : verified_by
    COMPANIES ||--o{ COLLEGE_PARTNERSHIPS : partners
    TENANTS ||--o{ COLLEGE_PARTNERSHIPS : approves
    COLLEGE_PARTNERSHIPS ||--o{ RECRUITER_TENANT_ACCESS : grants_timebound

    STUDENT_PROFILES ||--o{ ACADEMIC_RECORDS : has
    STUDENT_PROFILES ||--o{ CONSENT_RECORDS : controls
    STUDENT_PROFILES ||--o{ EVIDENCE_RECORDS : submits
    EVIDENCE_RECORDS ||--o{ EVIDENCE_SNAPSHOTS : captures
    EVIDENCE_RECORDS ||--o{ EVIDENCE_REVIEWS : reviewed_by
    STUDENT_PROFILES ||--o{ STUDENT_SKILLS : possesses
    SKILLS ||--o{ STUDENT_SKILLS : canonical
    SKILLS ||--o{ TAXONOMY_MAPPINGS : maps_to
    STUDENT_SKILLS ||--o{ SKILL_EVIDENCE_LINKS : proven_by
    EVIDENCE_RECORDS ||--o{ SKILL_EVIDENCE_LINKS : supports

    TENANTS ||--o{ CAMPUS_JOB_REQUIREMENTS : reviews
    COMPANIES ||--o{ CAMPUS_JOB_REQUIREMENTS : submits
    CAMPUS_JOB_REQUIREMENTS ||--o{ PLACEMENT_DRIVES : drives
    ELIGIBILITY_POLICIES ||--o{ ELIGIBILITY_EVALUATIONS : evaluates_with
    STUDENT_PROFILES ||--o{ ELIGIBILITY_EVALUATIONS : evaluated_in
    ELIGIBILITY_EVALUATIONS ||--o{ APPEALS : appealed_by
    PLACEMENT_DRIVES ||--o{ CAMPUS_APPLICATIONS : receives
    CAMPUS_APPLICATIONS ||--o{ CAMPUS_OFFERS : yields

    COMPANIES ||--o{ MARKETPLACE_JOBS : posts
    MARKETPLACE_JOBS ||--o{ MARKETPLACE_APPLICATIONS : receives
    STUDENT_PROFILES ||--o{ MARKETPLACE_CONTACT_REQUESTS : receives
    MARKETPLACE_JOBS ||--o{ MARKETPLACE_OFFERS : yields

    STUDENT_PROFILES ||--o{ UPLOADED_RESUMES : uploads
    STUDENT_PROFILES ||--o{ DYNAMIC_RESUMES : generates
    STUDENT_PROFILES ||--o{ AUDIT_EVENTS : logged_in
```

---

## 3. Complete Domain Entity Catalog

### 3.1 Identity, Tenancy & Bulk Onboarding
| Table | Key Columns & Purpose | Key Constraints / Notes |
|---|---|---|
| `universities` | `id`, `name`, `code`, `status` | Optional parent hierarchy for multi-college |
| `tenants` | `id`, `university_id` (null ok), `name`, `slug`, `logo_key`, `settings_json`, `status`, `storage_prefix` | One row per college tenant |
| `departments` | `id`, `tenant_id`, `name`, `code`, `status` | `UNIQUE(tenant_id, code)` |
| `academic_years` / `batches` | `id`, `tenant_id`, `label`, `starts_on`, `ends_on`, `is_current` | Active year & graduation cohort |
| `placement_seasons` | `id`, `tenant_id`, `academic_year_id`, `name`, `starts_on`, `ends_on`, `status` | Scopes drives, access windows, KPIs |
| `users` | `id`, `email`, `password_hash` (Argon2id), `full_name`, `status` (`pending_activation|active|suspended|deactivated`), `email_verified_at` | `UNIQUE(lower(email))` |
| `user_sessions` | `id`, `user_id`, `refresh_token_hash`, `user_agent`, `ip_hash`, `expires_at`, `revoked_at` | Supports immediate logout/deactivation revocation |
| `activation_tokens` | `id`, `user_id`, `purpose` (`activate|reset_password|verify_email`), `token_hash`, `expires_at`, `used_at` | Single-use, short TTL |
| `role_assignments` | `id`, `user_id`, `role`, `tenant_id` (null for global/independent), `department_id`, `company_id`, `granted_by`, `revoked_at` | Scoped RBAC source of truth |
| `import_jobs` / `import_job_rows` | `id`, `tenant_id`, `uploaded_by`, `file_key`, `status`, `row_num`, `validation_status`, `error_json`, `created_user_id` | Supports Principal CSV/Excel bulk import preview + retry |

### 3.2 Student Profile, Demographics, Consent & Privacy
| Table | Key Columns & Purpose | Key Constraints / Notes |
|---|---|---|
| `student_profiles` | `id`, `user_id`, `tenant_id` (nullable per CHECK), `student_type`, `institutional_id`, `department_id`, `batch_id`, `dob`, `is_minor`, `parental_consent_status`, `availability_status`, `marketplace_opt_in`, `placement_status` | `UNIQUE(tenant_id, institutional_id)` where college-connected |
| `student_demographics` | `student_id`, `tenant_id`, `gender`, `category`, `college_tier`, `legal_basis` | **Strictly isolated table**; restricted to Fairness Engine & authorized roles only; never joined in recruiter queries |
| `academic_records` | `id`, `student_id`, `tenant_id`, `semester`, `sgpa`, `cgpa`, `active_backlogs`, `total_backlogs`, `source`, `is_verified`, `verified_by`, `synced_at`, `version` | Versioned academic provenance |
| `consent_records` | `id`, `student_id`, `tenant_id`, `purpose`, `scope_json`, `data_categories`, `notice_version`, `status` (`granted|revoked|expired`), `granted_at`, `expires_at`, `revoked_at` | Powers Consent Firewall |
| `connector_accounts` | `id`, `student_id`, `tenant_id`, `provider` (`github|mailbox`), `external_account_id`, `encrypted_token`, `scopes`, `status` (`active|revoked|error`), `last_synced_at` | Read-only tokens encrypted via app/KMS key |
| `privacy_requests` | `id`, `student_id`, `tenant_id`, `request_type` (`access|correction|withdrawal|deletion|export|grievance`), `status`, `sla_due_at`, `resolution_notes`, `resolved_by` | DPDP data-principal rights tracking |

### 3.3 Evidence Ledger, Verification & Skill Graph
| Table | Key Columns & Purpose | Key Constraints / Notes |
|---|---|---|
| `evidence_records` | `id`, `student_id`, `tenant_id`, `evidence_type`, `source`, `title`, `consent_id`, `object_key`, `external_url`, `status`, `assigned_reviewer_id`, `submitted_at`, `expires_at`, `checksum_sha256` | Shared ledger for GitHub, certs, labs, internships, assessments, attestations |
| `evidence_snapshots` | `id`, `evidence_id`, `snapshot_version`, `metadata_json`, `content_checksum`, `captured_at` | Immutable snapshot for reproducible review & replay |
| `evidence_reviews` | `id`, `evidence_id`, `snapshot_id`, `reviewer_id`, `decision`, `authenticity_ok`, `identity_match_ok`, `contribution_ok`, `notes`, `policy_version`, `created_at` | Append-only human verification decisions |
| `credential_verifications` | `id`, `evidence_id`, `method` (`qr_url|signature|issuer_api|manual_email`), `issuer_name`, `credential_ref`, `issuer_response_json`, `status`, `limitations` | Cases 4 & 5 |
| `project_assessments` | `id`, `evidence_id`, `dimensions_json`, `overall_notes`, `limitations`, `model_version` | Case 6 (complexity ≠ contribution) |
| `contribution_claims` / `contribution_assessments` | `id`, `evidence_id`, `student_id`, `declared_role`, `artifacts_json`, `assessor_id`, `verified_scope`, `status` | Case 7 (team projects) |
| `confidentiality_declarations` | `id`, `evidence_id`, `nda_scope` (`code_isolated|docs_only|none`), `company_auth_verified`, `sanitized_summary`, `retention_until` | Case 8 (NDA protection) |
| `security_scans` / `security_findings` | `id`, `evidence_id`, `status`, `sanitized_status`, `severity`, `category`, `redacted_location`, `remediation_state` | Case 9 (raw secrets redacted!) |
| `skills` | `id`, `tenant_id` (null = global canonical), `canonical_name`, `category`, `synonyms_json`, `freshness_days` | Global + optional tenant extensions |
| `taxonomy_mappings` | `id`, `skill_id`, `framework` (`ESCO|ONET|NSQF`), `external_code`, `external_label`, `framework_version`, `confidence`, `status`, `reviewed_by` | Case 21 |
| `student_skills` | `id`, `student_id`, `skill_id`, `state` (`claimed|observed|evidence_linked|verified|expired`), `confidence`, `scope_note`, `last_verified_at`, `expires_at` | `UNIQUE(student_id, skill_id)` |
| `skill_evidence_links` | `student_skill_id`, `evidence_id`, `weight_note`, `linked_by`, `created_at` | Many-to-many provenance link |
| `student_skill_events` | `id`, `student_skill_id`, `old_state`, `new_state`, `evidence_id`, `review_id`, `actor_id`, `reason`, `created_at` | Append-only state machine history |

### 3.4 Roles, Gap Analysis, Learning, Mentoring, Events & Assessments
| Table | Key Columns & Purpose | Notes |
|---|---|---|
| `campus_job_requirements` | `id`, `tenant_id`, `company_id`, `title`, `jd_text`, `criteria_json`, `status`, `version`, `approved_by` | Separate from Marketplace jobs |
| `role_skill_requirements` | `id`, `role_type` (`campus|marketplace`), `role_id`, `skill_id`, `requirement_level` (`must_have|preferred`), `min_skill_state` | Shared skill requirement shape |
| `student_target_roles` | `student_id`, `target_role_name`, `company_name`, `role_ref_id` | Drives Target & Gap tab |
| `gap_analyses` | `id`, `student_id`, `role_type`, `role_id`, `matched_json`, `missing_json`, `weak_json`, `stale_json`, `calculated_at` | Transparent breakdown, no opaque % |
| `industry_gap_reports` | `id`, `tenant_id`, `role_family`, `sample_size`, `collection_period`, `source_desc`, `findings_json`, `limitations` | Dated sampled cohort signal |
| `learning_paths` / `learning_tasks` | `id`, `student_id`, `gap_analysis_id`, `title`, `skill_id`, `task_type`, `status`, `evidence_id` (output link) | Produces new evidence! |
| `mentor_assignments` | `id`, `tenant_id`, `mentor_user_id`, `student_id`, `status`, `assigned_by`, `assigned_at`, `ended_at` | Enforces mentor visibility scope |
| `interventions` | `id`, `tenant_id`, `student_id`, `mentor_user_id`, `trigger_ref`, `type`, `status`, `pre_skill_snapshot`, `post_skill_snapshot`, `due_date` | Pre/post measurable outcomes |
| `events` / `event_registrations` | `id`, `tenant_id`, `title`, `event_type`, `starts_at`, `ends_at`, `capacity`, `status`; `student_id`, `registration_status` | Separate from Drives & Assigned Workshops |
| `question_banks` / `questions` | `id`, `tenant_id`, `category`, `skill_id`, `difficulty`, `marks`, `time_sec`, `body_json`, `rubric_json`, `version`, `approved_by` | Versioned mock drive bank |
| `mock_drives` / `assessment_attempts` | `id`, `tenant_id`, `title`, `stages_json`, `retake_policy`; `student_id`, `status` (`incomplete` ≠ `failed`), `scores_json`, `weak_topics_json` | 3-stage mock drive |
| `code_submissions` / `sandbox_runs` / `test_case_results` | `id`, `attempt_id`, `language`, `code_key`, `limits_json`, `exit_status`, `stdout_ref`, `score`, `flagged_reason` | Case 22 |

### 3.5 Eligibility, Appeals, Approvals, Drives & Communications
| Table | Key Columns & Purpose | Notes |
|---|---|---|
| `eligibility_policies` | `id`, `tenant_id`, `name`, `version`, `rules_json`, `status` (`draft|approved|retired`), `effective_from`, `created_by`, `approved_by`, `is_locked` | Locked immutable once used |
| `eligibility_evaluations` | `id`, `tenant_id`, `policy_id`, `policy_version`, `drive_id`, `student_id`, `input_snapshot_json`, `outcome`, `reason_codes`, `explanation`, `evaluated_at`, `supersedes_eval_id` | Reproducible & never overwritten |
| `appeals` | `id`, `tenant_id`, `evaluation_id`, `student_id`, `reason`, `supporting_evidence_ids`, `status`, `sla_due_at`, `decision`, `decision_reason`, `decided_by` | Original evaluation remains linked & intact |
| `approval_requests` / `override_decisions` | `id`, `tenant_id`, `source_module`, `entity_type`, `entity_id`, `proposed_action`, `ai_suggestion_id`, `status`, `reviewer_id`, `original_value`, `new_value`, `reason` | Central human-control layer |
| `placement_drives` / `drive_rounds` / `drive_schedules` | `id`, `tenant_id`, `season_id`, `company_id`, `requirement_id`, `policy_id`, `status`; round type, room, `starts_at`, `ends_at`, capacity | Conflict-checked unified calendar |
| `email_templates` / `email_campaign_logs` | `id`, `tenant_id`, `name`, `version`, `body`, `recipient_count`, `delivery_status`, `opt_out_flag` | Bulk mailing tracking |
| `mailbox_connections` / `parsed_emails` / `extracted_items` | `id`, `tenant_id`, `email_ref`, `subject`, `body_sanitized`, `extracted_json`, `approval_status` (`draft|approved|rejected`) | P2 Case 23 |

### 3.6 Dual-Channel Recruitment & Resumes
| Table | Key Columns & Purpose | Notes |
|---|---|---|
| `companies` / `company_verifications` | `id`, `legal_name`, `domain`, `industry`, `size`, `address`, `verification_status`, `verified_by`, `verified_at` | One shared company record |
| `recruiter_accounts` | `id`, `user_id`, `company_id`, `designation`, `is_primary`, `status` | Linked to company |
| `college_invitations` / `college_partnerships` | `id`, `tenant_id`, `company_id`, `initiated_by` (`college|recruiter`), `status` (12-state lifecycle) | `UNIQUE(tenant_id, company_id)` active/pending constraint |
| `recruiter_tenant_access` | `id`, `tenant_id`, `company_id`, `partnership_id`, `season_id`, `drive_id`, `permitted_ops_json`, `starts_at`, `expires_at`, `status` | **Time-bound** campus access |
| `campus_applications` / `campus_shortlists` / `campus_interviews` / `campus_offers` | Always include `tenant_id`, `drive_id`, `company_id`, `student_id` | Strictly institutional |
| `marketplace_jobs` / `saved_candidates` / `saved_candidate_folders` / `saved_searches` | Scoped by `company_id` (no `tenant_id` ownership) | Strictly independent |
| `marketplace_contact_requests` / `marketplace_messages` | `company_id`, `student_id`, `job_id`, `message`, `status` (`pending|accepted|declined|expired`), `responded_at` | Contact masked until `accepted` |
| `marketplace_applications` / `marketplace_pipeline_entries` / `marketplace_interviews` / `marketplace_offers` | Scoped by `company_id`, `job_id`, `student_id` | Never merged with campus tables |
| `recruitment_outcomes` | `id`, `channel` (`campus|marketplace`), `tenant_id` (null for marketplace), `student_id`, `company_id`, `offer_id`, `status` (`accepted|joined|not_joined`), `voluntary_college_share` | Keeps institutional KPIs pure |
| `uploaded_resumes` / `dynamic_resumes` / `resume_access_logs` | `student_id`, `object_key`, `version`, `checksum`, `profile_snapshot_hash`, `accessor_user_id`, `channel`, `action`, `accessed_at` | Dual Resume Centre + download audit |

### 3.7 Governance, AI, Notifications, Analytics & Outbox
| Table | Key Columns & Purpose | Notes |
|---|---|---|
| `ai_suggestions` / `ai_execution_logs` | `id`, `tenant_id`, `agent_name`, `model_id`, `prompt_version`, `input_refs_json`, `output_json`, `confidence`, `latency_ms`, `tokens_used`, `status`, `reviewer_id` | AI kept separate from facts |
| `support_signals` | `id`, `tenant_id`, `student_id`, `factors_json`, `uncertainty_note`, `status`, `reviewed_by`, `action_taken` | Module 25, non-minors only |
| `fairness_reports` | `id`, `tenant_id`, `scope_json`, `group_metrics_json`, `suppressed_groups`, `impact_ratios_json`, `review_status` | Advisory diagnostic |
| `export_jobs` | `id`, `tenant_id`, `requested_by`, `report_type`, `format`, `filters_json`, `object_key`, `expires_at`, `status` | Logged, expiring signed links |
| `notifications` | `id`, `recipient_user_id`, `tenant_id`, `category`, `title`, `body`, `deep_link`, `read_at`, `delivery_status` | Single cross-portal feed |
| `security_incidents` | `id`, `tenant_id`, `severity`, `data_categories`, `discovered_at`, `response_json`, `status`, `resolved_at` | DPDP breach tracking |
| `audit_events` | `id`, `seq_num`, `tenant_id`, `actor_user_id`, `actor_role`, `event_type`, `entity_type`, `entity_id`, `purpose`, `payload_json`, `prev_hash`, `row_hash`, `created_at` | **Append-only + SHA-256 hash chain**; DB role lacks `UPDATE`/`DELETE` |
| `outbox_events` / `processed_events` | `event_id`, `event_type`, `tenant_id`, `payload_json`, `status`, `attempts`, `next_retry_at`; `(event_id, consumer_name)` | Reliable idempotent async dispatch |

---

## 4. Indexing Strategy & Key Constraints

- **Composite Tenant Indexes:** Lead tenant-scoped B-Tree indexes with `(tenant_id, ...)` — e.g., `(tenant_id, status, created_at DESC)` on `evidence_records`, `appeals`, `approval_requests`, `audit_events`.
- **Search Indexes:** PostgreSQL `GIN` index on `skills.synonyms_json`, full-text `tsvector` indexes on `campus_job_requirements`, `marketplace_jobs`, and student approved summaries (`pgvector` deferred to P2 after structured explainable search stabilizes).
- **Idempotency & Uniqueness:**
  - `UNIQUE(lower(email))` on `users`
  - `UNIQUE(tenant_id, company_id)` partial unique index on active/pending `college_partnerships`
  - `UNIQUE(student_id, skill_id)` on `student_skills`
  - `UNIQUE(drive_id, student_id)` on `campus_applications`
  - `UNIQUE(event_id, consumer_name)` on `processed_events`
- **No Soft-Delete Confusion on Audit:** Financial/eligibility/audit/evidence histories are append-only (`status` flags), never hard-deleted via casual API calls. Erased PII under DPDP uses crypto-shredding or explicit redaction fields while preserving structural audit hash references.

---

## 5. Migration, Backup & Recovery Strategy

- **Migrations:** Strict Alembic linear revision chain committed to Git. Every migration reviewed for locking impact (`CREATE INDEX CONCURRENTLY` for large prod tables), backward-compatibility (expand-and-contract pattern for zero-downtime deploys), and explicit RLS policy definitions.
- **Automated Backups:** Neon PostgreSQL Point-in-Time Recovery (PITR) + scheduled encrypted off-account logical dumps (`pg_dump`) for production DR. Quarterly restore drills verified in isolated staging environment.
- **Retention Schedules:** Policy-driven TTLs configured per tenant for raw uploads, temp exports, inactive independent accounts, session tokens, and statutory audit logs (legal review required pre-launch).
