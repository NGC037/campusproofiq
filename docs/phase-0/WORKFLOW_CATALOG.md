# CampusProof IQ — End-to-End Workflow Catalog

> **Phase:** 0 — Cross-Portal Business Process Baseline  
> Every workflow documents all 8 mandatory engineering dimensions: **Initiating User**, **Preconditions**, **Backend Services**, **Database Records**, **Permissions Required**, **Notifications / Events**, **Expected Outcome**, and **Failure & Edge Cases**.  
> **Global Guarantee:** All domain state mutations publish events via the **Transactional Outbox** (`outbox_events`) and append immutable records to `audit_events` (Placement Flight Recorder).

---

## WF-01: Student Registration, Onboarding & Institutional Bulk Import
*(Covers both College-Connected via Principal import and Independent Marketplace registration)*

- **Initiating User:** College Admin (Principal) for college-connected accounts; Student for independent Marketplace accounts (P1).
- **Preconditions:** Tenant/College, Departments, and Academic Years exist (for college-connected). Valid email address not already registered.
- **Backend Services:** Identity & Auth Service, Tenant Service, Bulk Import Worker, Notification/Email Service, Audit Service.
- **Database Records:**
  - *Created:* `import_jobs`, `import_job_rows`, `users` (`status=pending_activation`), `role_assignments`, `student_profiles` (`student_type=college_connected|independent`), `activation_tokens` (hashed), `consent_records` (initial notice ack), `outbox_events`, `audit_events`.
  - *Updated:* `import_jobs.summary_counts`, `users.status=active` after link activation.
- **Permissions Required:** `users:bulk_import` scoped to `tenant_id` (College Admin) OR public rate-limited self-registration endpoint (independent student).
- **Notifications / Events:** `user.created`, `student.created`, `account.activation_sent` → Email with time-limited single-use activation URL (NO plaintext passwords in CSV/email).
- **Expected Outcome:** Students activate accounts, set Argon2id passwords, enter/confirm profile details, grant initial privacy notice/consents, and land on Student Home.
- **Failure & Edge Cases:**
  - CSV/Excel contains password column → reject/strip with clear warning.
  - Duplicate email or `student_id` in same college → flagged in preview step, skipped without corrupting valid rows.
  - Expired/reused activation token → `400`, allow resend with rate limit.
  - Under-18 DOB detected → set `is_minor=true`, block optional behavioral profiling, require verifiable parental consent before regulated processing.
  - Partial email delivery failure → account remains `pending_activation`; failed email retried via worker/DLQ and reported in import summary.

---

## WF-02: Student Profile, Academics & Dual Resume Management

- **Initiating User:** Student (profile/resume/preferences) or Authorized Institutional Sync / T&P Officer (verified academics).
- **Preconditions:** Authenticated active student account.
- **Backend Services:** Student Profile Service, Object Storage Service, Resume Generation Service, Document Intelligence Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `student_profiles`, `academic_records` (versioned by semester/source), `uploaded_resumes` (PDF object key, checksum, version, `is_verified=false`), `dynamic_resumes` (profile snapshot ref, generated PDF key, `student_approved_at`), `resume_access_logs`, `audit_events`.
- **Permissions Required:** `student_profile:write_own` (Student) for editable fields; `academic_record:verify` (T&P Officer / authorized SIS import) for authoritative CGPA/marks/backlogs; `resume:download` (permission + consent check for Recruiter).
- **Notifications / Events:** `profile.updated`, `resume.uploaded`, `resume.dynamic_generated` → Optional async Document Intelligence extraction proposing draft claims (NOT auto-verifying).
- **Expected Outcome:** One authoritative student profile visible consistently across Student & T&P portals; both Original Uploaded PDF (clearly labeled unverified) and Dynamic CampusProof IQ Resume (clearly separating verified vs. claimed skills, excluding NDA/withdrawn items) available per sharing consent.
- **Failure & Edge Cases:**
  - Oversized/non-PDF/malware-flagged upload → reject before persisting; log incident.
  - Student edits self-reported CGPA → stored as unverified claim or blocked where institutional record is locked.
  - Recruiter attempts download after consent revocation → `403`, logged in `resume_access_logs` + `audit_events`.

---

## WF-03: Evidence Submission & Verification (GitHub, Certificates, Projects, NDA, Non-Repo)

- **Initiating User:** Student (or Mentor submitting attestation / Assessment Engine submitting results).
- **Preconditions:** Active student account; explicit active `ConsentRecord` for external connector (e.g., GitHub read-only repo list).
- **Backend Services:** Consent Service, Evidence Service, Connector Worker (GitHub), Credential Verification Service, Project Complexity/Contribution Pipeline, Confidentiality/IP Service, Code Security Scanner (isolated), AI Evidence Agent, Approval Service, Audit Service.
- **Database Records:**
  - *Created:* `evidence_records`, `evidence_snapshots` (immutable metadata/checksum/object key), `connector_accounts` (encrypted OAuth token), `credential_verifications`, `project_assessments`, `contribution_claims`, `contribution_assessments`, `confidentiality_declarations`, `security_scans`, `security_findings` (restricted), `ai_suggestions` (separate table from facts!), `evidence_reviews`, `outbox_events`, `audit_events`.
  - *Updated:* `evidence_records.status` (`submitted` → `in_verification` → `awaiting_issuer|awaiting_student` → `approved|rejected|expired`).
- **Permissions Required:** `evidence:submit_own` (Student), `evidence:attest_assigned` (Mentor), `evidence:review` (T&P Officer, tenant-scoped).
- **Notifications / Events:** `evidence.submitted`, `evidence.ai_extracted`, `evidence.clarification_requested`, `evidence.verified`, `evidence.rejected` → Deep links to 3-panel Review Workspace and Student Evidence Centre.
- **Expected Outcome:** Complete provenance record reviewed by human officer/mentor; raw NDA source code never exposed to recruiters; non-GitHub students treated equally via certs/labs/projects/vivas/attestations.
- **Failure & Edge Cases:**
  - Forked/copied repo → flagged as limited evidence; requires walkthrough/supervised modification task.
  - Team project → individual contribution evaluated separately; never auto-grant full team skills to every member.
  - QR code opening static webpage → NOT cryptographic proof; requires issuer endpoint verification or manual confirmation.
  - Physical certificate with no issuer reply → remains `pending`/`unverified`, never `verified`.
  - AI timeout / low confidence → stored as failure/advisory unavailable; human review remains completely usable.
  - Raw secrets found in authorized repo scan → redacted before storage; restricted to student & authorized mentor/company; never exposed to recruiters.
  - AI-generated-code detection scores → NEVER used to reject or penalize.

---

## WF-04: Skill Graph Updates & Freshness/Expiry Lifecycle

- **Initiating User:** Evidence Verification Decision (`WF-03`), Mentor Attestation, Approved Assessment Result, OR Scheduled Freshness Job.
- **Preconditions:** Canonical `skills` entry exists with optional versioned `taxonomy_mappings` (ESCO, O\*NET, NSQF).
- **Backend Services:** Skill Graph Service, Taxonomy Service, Background Scheduler, Audit Service.
- **Database Records:**
  - *Created:* `student_skill_events` (append-only state transition history: old_state, new_state, evidence_id, reviewer_id, policy_version, reason, expiry_date).
  - *Updated:* `student_skills` (`state` in `claimed | observed | evidence_linked | verified | expired`, confidence, scope, freshness_date, expires_at).
- **Permissions Required:** Internal domain service triggered by `skill:verify` (T&P Officer / policy-backed assessment), `skill:attest` (Mentor), or system expiry job.
- **Notifications / Events:** `skill.state_changed`, `skill.expiring_soon`, `skill.expired` → Notify Student & trigger Gap Engine recalculation; flag affected eligibility evaluations for officer review.
- **Expected Outcome:** DB/domain invariant guarantees **no skill enters `verified` without an approved linked evidence/verification record**; stale evidence transitions to `expired` with re-verification prompt.
- **Failure & Edge Cases:**
  - Skill unmapped to ESCO/O\*NET/NSQF → stays canonical internal skill, flagged for taxonomy review.
  - Direct API attempt to set `state=verified` without evidence ID → rejected (`422`) and audited.
  - Wrong AI taxonomy mapping → reviewer corrects mapping without erasing historical suggestion.

---

## WF-05: Role Requirements, JD Intelligence & Skill-Gap Analysis

- **Initiating User:** Recruiter (Campus requirement or Marketplace job) or T&P Officer (internal role template); Student (selecting target role/company).
- **Preconditions:** Company approved for Campus submissions (for campus roles); taxonomy loaded.
- **Backend Services:** Role Service, AI JD Extraction Agent, Taxonomy Service, Gap Analysis Engine, Industry Skill-Gap Profiler, Audit Service.
- **Database Records:**
  - *Created/Updated:* `campus_job_requirements` OR `marketplace_jobs`, `role_skill_requirements` (must-have / preferred), `ai_suggestions` (extracted JD draft), `student_target_roles`, `gap_analyses` (matched, missing, weak, stale, denominator breakdown), `industry_gap_reports` (sample size, date, cohort denominator), `outbox_events`, `audit_events`.
- **Permissions Required:** `campus_requirement:submit` (approved Recruiter), `role:approve` (T&P Officer), `marketplace_job:manage` (verified Recruiter), `gap:view_own` (Student), `gap:view_cohort` (T&P Officer / Dept Coord).
- **Notifications / Events:** `campus.requirement.submitted`, `role.approved`, `role.changes_requested`, `gap.recalculated`.
- **Expected Outcome:** Transparent skill-by-skill gap breakdown (never an unexplained single score) showing exact verified vs. missing vs. stale skills and dated, sample-bounded industry cohort shortages.
- **Failure & Edge Cases:**
  - AI JD extractor fails → manual structured role entry remains fully usable.
  - Recruiter withdraws campus requirement → status becomes `closed`/`archived` (version preserved); historical evaluations remain intact.
  - Student fit % request → UI always renders explicit component counts (e.g., `3/5 required verified, 1 evidence-linked, 1 missing`).

---

## WF-06: Personalized Learning Paths & Evidence-Producing Tasks

- **Initiating User:** Student (accepts path), T&P Officer (assigns intervention/workshop), or Mentor (creates supervised plan).
- **Preconditions:** Gap analysis (`WF-05`) or Mock Drive personal report (`WF-07`) exists.
- **Backend Services:** Learning Service, AI Learning Path Agent, Evidence Service, Notification Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `learning_paths`, `learning_tasks` (linked to target skill gap & expected evidence artifact), `learning_task_submissions`, `evidence_records` (created upon submission), `outbox_events`, `audit_events`.
- **Permissions Required:** `learning:view_own`/`submit_own` (Student), `learning:manage_assigned` (Mentor), `learning:manage` (T&P Officer).
- **Notifications / Events:** `learning.path_created`, `learning.task_assigned`, `learning.task_completed` → routes artifact to Evidence Ledger & notifies Mentor/Officer.
- **Expected Outcome:** Learning creates **new verifiable evidence** (SQL files, mini-projects, labs), NOT merely course-completion checkmarks. Approved evidence closes the skill gap (`WF-03` → `WF-04` → `WF-05`).
- **Failure & Edge Cases:**
  - Repeated failed attempts → triggers advisory support signal (`WF-14`), never punitive auto-label.
  - External course link submitted without artifact → remains `observed`/`claimed`, cannot auto-verify.

---

## WF-07: Assessments, Mock Drives & Coding Evaluation Sandbox

- **Initiating User:** T&P Officer (creates/publishes Mock Drive & question bank); Student (registers & takes rounds); Mentor (evaluates supervised interview/practical).
- **Preconditions:** Approved question bank & rubric version; Sandbox worker healthy (for coding/SQL rounds).
- **Backend Services:** Assessment Service, Question Bank Service, AI Question Draft Agent, Coding Evaluation Sandbox (isolated), Deepgram/Groq (optional AI interview), Skill Graph Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `question_banks`, `questions` (versioned, skill-mapped), `mock_drives`, `assessment_attempts` (`in_progress | completed | incomplete | flagged_review`), `code_submissions`, `sandbox_runs`, `test_case_results`, `interview_transcripts` (consent-gated), `assessment_results`, `evidence_records` (approved observations), `outbox_events`, `audit_events`.
- **Permissions Required:** `mock_drive:manage` (T&P Officer), `mock_drive:attempt_own` (Student), `assessment:evaluate_assigned` (Mentor).
- **Notifications / Events:** `mock_drive.published`, `assessment.submitted`, `assessment.evaluated`, `assessment.flagged_review`.
- **Expected Outcome:** Three-round mock drive (Aptitude, Machine Test/SQL, Role-based Interview) outputs personal report (round scores, weak topics, marks lost, reason codes, retake rules, trend) and feeds Gap Analysis & Skill Graph.
- **Failure & Edge Cases:**
  - Missed attempt → marked `incomplete`, NEVER `failed`.
  - Infinite loop / fork bomb / unauthorized syscall / network attempt in sandbox → killed by CPU/memory/timeout limits, logged, attempt flagged for officer review.
  - Suspected question leak → attempt invalidated or sent to officer review queue.
  - Deepgram/Groq outage → fallback to text-based structured interview / manual mentor evaluation.

---

## WF-08: Declarative Eligibility Evaluation & Simulation

- **Initiating User:** T&P Officer (creates policy version, runs simulation, triggers live evaluation).
- **Preconditions:** Approved Campus Job Role exists; student academic & skill graph records available.
- **Backend Services:** Eligibility Engine (deterministic), Approval Service, Audit Service.
- **Database Records:**
  - *Created:* `eligibility_policies` (`version`, `status=draft|approved|retired`, immutable once used), `eligibility_simulations` (ephemeral/non-live preview), `eligibility_evaluations` (immutable `input_snapshot_json`, `policy_version_id`, `outcome`, `reason_codes`, `plain_language_message`, `approval_status`), `outbox_events`, `audit_events`.
- **Permissions Required:** `eligibility:manage` & `eligibility:approve` (T&P Officer); `eligibility:view_own` (Student); `eligibility:view_approved_pool` (Recruiter).
- **Notifications / Events:** `eligibility.policy_approved`, `eligibility.evaluated` → Officer approval queue (if required) and Student notification with plain-language explanation.
- **Expected Outcome:** 100% reproducible, deterministic eligibility results. Re-running against stored snapshot produces identical output. Students see passed/failed rules and appeal deadline—never bare "rejected".
- **Failure & Edge Cases:**
  - Officer edits policy already used in evaluations → forced to create new version (`v+1`); old evaluations preserved.
  - Simulation accidentally affecting live views → architecturally prevented (separate read-only simulation code path with zero writes to `eligibility_evaluations`).
  - Missing evidence or stale/expired skill → surfaced as specific reason code (e.g., `SKILL_EXPIRED:SQL`), allowing student to submit updated proof or appeal.

---

## WF-09: Eligibility Appeals & Human Approval / Override

- **Initiating User:** Student (submits appeal) OR System/AI Agent (submits recommendation requiring officer review).
- **Preconditions:** Existing `EligibilityEvaluation` or pending approval item.
- **Backend Services:** Appeals Service, Approval Service, Eligibility Engine, Mentor Attestation Service (optional), Notification Service, Audit Service.
- **Database Records:**
  - *Created:* `appeals` (linked to original `eligibility_evaluation_id` & snapshot, reason, supporting evidence refs, SLA deadline, status), `approval_requests`, `override_decisions` (original_decision, new_decision, actor_id, mandatory_reason, supporting_doc_id), `outbox_events`, `audit_events`.
  - *Updated:* `appeals.status` (`new` → `under_review` → `awaiting_student` → `resolved|escalated`). **Original `eligibility_evaluations` row is NEVER overwritten** (new linked evaluation record created if overturned).
- **Permissions Required:** `appeal:submit_own` (Student), `appeal:decide` / `override:execute` (T&P Officer), `appeal:escalate` (Univ/Admin).
- **Notifications / Events:** `appeal.submitted`, `appeal.clarification_requested`, `appeal.resolved`, `decision.overridden` → Student, T&P Officer, and Recruiter pool refresh (if eligibility outcome changes).
- **Expected Outcome:** Full linked audit chain preserving original evaluation, student appeal, officer reasoning, and final outcome—replayable in Placement Flight Recorder.
- **Failure & Edge Cases:**
  - Override attempted without reason text → `422` validation error.
  - Appeal deadline passed → policy-controlled block or exception escalation to officer.
  - Fairness alert flagged during review → linked to governance review queue.

---

## WF-10: Company Registration, Platform Verification & Unified College Partnership

- **Initiating User:** Recruiter (self-registration) OR T&P Officer (sends college invitation).
- **Preconditions:** Official email domain provided; no duplicate active partnership for same `(company_id, tenant_id)`.
- **Backend Services:** Identity & Company Service, Verification Service, Partnership Service, Notification/Email Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `companies`, `recruiter_accounts`, `company_verifications` (platform-level status), `college_invitations`, `college_partnerships` (unified single record for both invite & self-reg paths), `recruiter_tenant_access` (`tenant_id`, `company_id`, `season_id/drive_id`, `permitted_operations`, `starts_at`, `expires_at`, `status`), `outbox_events`, `audit_events`.
- **Permissions Required:** Public rate-limited company signup; `company:verify` (Platform Support Admin); `partnership:invite` & `partnership:approve` (T&P Officer).
- **Notifications / Events:** `company.registered`, `company.verified`, `college.invitation.sent`, `college.invitation.accepted`, `college.partnership.requested`, `college.partnership.approved`, `college.access.expired`.
- **Expected Outcome:** One shared `Company` account across Campus & Marketplace. Two initiation paths converge into **one** TP Officer partnership approval workflow. Time-bound campus access expires automatically without deactivating the company's Marketplace account.
- **Failure & Edge Cases:**
  - Duplicate partnership request for same college & company → DB unique constraint prevents duplicate; returns existing record status.
  - Recruiter accepts invite → does NOT grant student directory access until company is verified & TP Officer activates time-bound access.
  - Platform Admin suspends company → immediately revokes both Campus and Marketplace access.

---

## WF-11: Campus Placement Drive Creation, Scheduling & Execution

- **Initiating User:** T&P Officer (with Recruiter providing preferences & availability).
- **Preconditions:** Approved Company Partnership, active `recruiter_tenant_access`, approved Campus Role, approved Eligibility Policy.
- **Backend Services:** Drive Orchestration Service, Scheduling Agent, Calendar/Conflict Checker, Assessment Service, Notification/Email Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `placement_drives`, `drive_rounds`, `drive_schedules` (room/time/capacity/panel), `campus_applications`, `campus_shortlists`, `campus_interviews`, `interview_panel_assignments`, `interview_feedback`, `outbox_events`, `audit_events`.
- **Permissions Required:** `drive:publish` & `drive:schedule_confirm` (T&P Officer); `drive:participate` (Recruiter, Student); `interview:evaluate` (assigned Mentor/Interviewer).
- **Notifications / Events:** `campus.drive.published`, `drive.schedule_confirmed`, `campus.candidate.shortlisted`, `interview.confirmed`, `interview.rescheduled`.
- **Expected Outcome:** Conflict-free drive calendar across rooms, exams, college calendar, recruiters, students, and interviewers; officer confirms all AI-proposed slots; synchronized updates across Student, Recruiter, and T&P Officer portals.
- **Failure & Edge Cases:**
  - Room/exam/drive time clash → Scheduling Agent flags conflict and suggests alternatives; officer override requires logged reason.
  - College access expires mid-drive → alert officer prior to expiry; officer can extend with audit record or archive.
  - Recruiter tries to change eligibility rule directly → denied (`403`); must request T&P Officer revision.

---

## WF-12: Independent Talent Marketplace Discovery, Contact & Pipeline

- **Initiating User:** Verified Recruiter (company account verified by Platform Admin).
- **Preconditions:** Company verified & active (`company_status=active`). **No college partnership required.** Target candidates opted into Marketplace (`college_connected` must also satisfy college sharing policy).
- **Backend Services:** Marketplace Service, Consent/Visibility Guard, Search & Explainable Matching Engine, Resume Service, Notification Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `marketplace_jobs`, `saved_candidates`, `saved_candidate_folders`, `saved_searches`, `marketplace_contact_requests`, `marketplace_messages`, `marketplace_applications`, `marketplace_pipeline_entries`, `marketplace_interviews`, `marketplace_offers`, `resume_access_logs`, `outbox_events`, `audit_events`.
- **Permissions Required:** `marketplace:access` (verified Recruiter), `marketplace:respond_own` (Student). **TP Officer has zero routine access/notifications.**
- **Notifications / Events:** `marketplace.contact.requested`, `marketplace.contact.accepted`, `marketplace.application.created`, `marketplace.interview.scheduled`, `marketplace.offer.issued` → Routed ONLY to Recruiter & Student (NOT TP Officer).
- **Expected Outcome:** Always-on independent recruitment showing source badge (`college_connected` vs `independent`), explainable match reasons, masked contact details until student accepts, Dual Resume Centre, and separate hiring pipeline/offers/analytics.
- **Failure & Edge Cases:**
  - College disables marketplace opt-in for its cohort → college-connected students from that tenant immediately disappear from search; independent students remain searchable.
  - Recruiter tries to access candidate email/phone before contact request acceptance → stripped by API serializer.
  - Student declines/ignores contact request → no repeat spam allowed within cooldown period.

---

## WF-13: Shortlisting, Interviews, Offers & Final Outcomes (Both Channels)

- **Initiating User:** Recruiter (shortlists, submits feedback, issues offer); Student (accepts/declines); T&P Officer (confirms joining for Campus Placement).
- **Preconditions:** Active drive/job, authorized candidate participation, approved shortlist (where campus policy requires T&P review).
- **Backend Services:** Recruitment Service (channel-segregated), Approval Service (campus), Document Storage (offer letters), Analytics Service, Notification Service, Audit Service.
- **Database Records:**
  - *Campus:* `campus_shortlists`, `campus_interviews`, `campus_offers`, `recruitment_outcomes` (`channel=campus`, `tenant_id` set).
  - *Marketplace:* `marketplace_interviews`, `marketplace_offers`, `recruitment_outcomes` (`channel=marketplace`, `tenant_id=null` unless voluntary student share flag set separately).
- **Permissions Required:** `offer:issue` (Recruiter scoped to company & channel), `offer:respond_own` (Student), `outcome:confirm_joining` (T&P Officer for campus only).
- **Notifications / Events:** `offer.issued`, `offer.responded`, `outcome.joined`, `outcome.not_joined`.
- **Expected Outcome:** Campus offers synchronize across Recruiter ↔ Student ↔ TP Officer and feed institutional placement KPIs/accreditation exports. Marketplace offers remain strictly separate (optional voluntary student disclosure never auto-inflates college-organized placement %).
- **Failure & Edge Cases:**
  - Offer withdrawn or expired → status updated immutably with timestamp; student notified.
  - Recruiter tries to pass `channel=campus` on a marketplace candidate → `403`/rejected by channel integrity check.

---

## WF-14: Mentorship, Student Support & Advisory Interventions

- **Initiating User:** T&P Officer (reviews advisory support signal / cohort gap and assigns mentor or intervention).
- **Preconditions:** Student belongs to college tenant; NOT skipped by minor check for predictive signals (manual officer-initiated support still allowed for minors without automated behavioral scoring).
- **Backend Services:** Predictive Support Service (advisory only), Mentorship Service, Learning Service, Notification Service, Audit Service.
- **Database Records:**
  - *Created/Updated:* `support_signals` (factors, confidence/uncertainty, limitations, `reviewed_by`), `interventions` (trigger, target skill, start/due date, status), `mentor_assignments`, `learning_tasks`, `intervention_outcomes` (pre/post skill states & mock scores), `outbox_events`, `audit_events`.
- **Permissions Required:** `support_signal:view` (T&P Officer / Dept Coord — NEVER Recruiter, NEVER unapproved Student, NEVER Principal), `mentor:assign` (T&P Officer), `mentorship:view_assigned` (Mentor).
- **Notifications / Events:** `mentor.assigned`, `intervention.created`, `intervention.followup_due`, `intervention.completed`.
- **Expected Outcome:** Mentor sees only assigned students; builds plan; Student completes evidence-producing tasks; Mentor attests; Officer tracks measurable **skill-state improvement** (not mere course completion).
- **Failure & Edge Cases:**
  - Reassigning mentor → revokes previous mentor's access immediately while keeping historical logs intact.
  - Student is under 18 → predictive behavioral signal generator skips student; officer support remains human-initiated only.

---

## WF-15: Analytics, Fairness Diagnostics, Accreditation & Bulk Exports

- **Initiating User:** T&P Officer, College Admin (consolidated summary only), University Admin, or Recruiter (channel-separated analytics).
- **Preconditions:** Authoritative records populated; protected demographic attributes stored in restricted table with legal basis.
- **Backend Services:** Analytics Service, Fairness Engine, Export Worker (PDF/Excel/CSV), Object Storage, Audit Service.
- **Database Records:**
  - *Created:* `export_jobs` (purpose, format, filters, requester, status, signed object key, expiry), `fairness_reports` (cohort counts, selection/shortlist/offer rates, 4/5ths impact ratio, suppressed small groups, limitations, review status), `audit_events`.
- **Permissions Required:** `analytics:view` (role/tenant/channel scoped), `fairness:view` (T&P Officer / Univ Admin), `export:create` (permission-checked & data-minimized).
- **Notifications / Events:** `export.completed`, `fairness.disparity_flagged` (creates human review ticket in Review & Appeals inbox).
- **Expected Outcome:** Every KPI cites exact numerator, denominator, time period, source, and freshness. NAAC/NIRF-style reports include disclaimer as reporting aid. Small cohorts (`n < threshold`) suppressed.
- **Failure & Edge Cases:**
  - Fairness group sample below minimum threshold → values masked/suppressed with `"Insufficient sample"` note.
  - Fairness disparity detected → triggers human investigation, NEVER auto-alters shortlists.
  - Export URL requested by another tenant/unauthorized user → `403` + security audit event.

---

## WF-16: Privacy, Consent Withdrawal (Consent Firewall), Data-Principal Requests & Audit Replay

- **Initiating User:** Student (revokes consent or submits access/correction/erasure/grievance request) OR Governance Officer (replays decision timeline in Flight Recorder / handles breach).
- **Preconditions:** Active consent grant, privacy request, or historical decision ID.
- **Backend Services:** Consent Service, Connector Revocation Worker, Queue Cancellation Service, Search/Visibility Cache Invalidator, Resume Regeneration Service, Privacy Request Service, Breach Service, Audit/Flight Recorder Service.
- **Database Records:**
  - *Created:* `consent_revocation_events`, `privacy_requests`, `security_incidents` (if breach), `audit_events` (hash-chained append-only).
  - *Updated:* `consent_records.revoked_at`, `connector_accounts.status=revoked` (encrypted token wiped/invalidated), `queued_ingestion_jobs.status=cancelled`, `candidate_visibility` recalculated, `dynamic_resumes` marked stale/regenerated.
- **Permissions Required:** `consent:revoke_own` (Student), `privacy_request:process` (T&P Officer / Admin), `audit:replay` (T&P Officer scoped to tenant, Student own, Platform Admin security logs).
- **Notifications / Events:** `consent.revoked`, `privacy_request.created`, `privacy_request.resolved`, `security.breach_recorded`.
- **Expected Outcome:** Withdrawal stops future ingestion, strips restricted recruiter/resume views, preserves unrelated independently sourced evidence, records full propagation steps, and remains replayable in the Placement Flight Recorder.
- **Failure & Edge Cases:**
  - Revocation worker fails to revoke external GitHub token due to outage → local access blocked immediately, token revocation queued with high-priority retry & alert in Governance & Audit.
  - Student requests deletion of statutory audit/placement record → system suppresses profile/PII where permitted, retains lawful immutable audit/anonymized statistical records per retention policy, and explains legal basis.
  - Previously downloaded resume PDF copy → system explicitly distinguishes *revoked future access* from *historical downloaded copies already logged in `ResumeAccessLog`*.
