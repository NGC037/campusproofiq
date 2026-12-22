# CampusProof IQ — Portal & Role Matrix

> **Phase:** 0 — Navigation, RBAC/ABAC, Data Visibility & Cross-Portal Connectivity  

---

## 1. Portal Inventory & Redesign Status

| Portal | Target Role(s) | Top-Level Destinations | Specification Status |
|---|---|---|---|
| **T&P Officer Portal** | `tp_officer` | **11 destinations** | Detailed blueprint confirmed |
| **Recruiter Portal** | `recruiter` | **14 destinations** (dual-channel) | Detailed blueprint confirmed |
| **Student Portal** | `student` (`college_connected` / `independent`) | **7 destinations** + top bar + floating Ed | Detailed blueprint confirmed |
| **College Admin (Principal) Portal** | `college_admin` | **3 destinations** (minimal) | Detailed blueprint confirmed |
| **Mentor / Assessor Portal** | `mentor` | Assigned students, interventions, walkthroughs/vivas, assessments, attestations, notifications | Backend scope known; **dedicated UI blueprint pending (`OQ-003`)** |
| **Department Coordinator Workspace** | `department_coordinator` | Dept cohorts, support follow-up, dept reports | Backend scope known; **dedicated UI blueprint pending (`OQ-003`)** |
| **University Admin Portal** | `university_admin` | Cross-college analytics/heatmaps, hierarchy, accreditation, fairness oversight | Backend scope known; **dedicated UI blueprint pending (`OQ-003`)** |
| **Platform Support / Main Admin Portal** | `platform_support_admin` | Tenant onboarding, company verification, connectors, security/incidents, restricted audited support | Backend scope known; **dedicated UI blueprint pending (`OQ-003`)** |

---

## 2. Final Confirmed Navigation Architecture

### 2.1 T&P Officer Portal (11 Destinations)
| Group | Destination | Internal Tabs / Submodules |
|---|---|---|
| OVERVIEW | 1. **Dashboard** | KPIs, 4 intelligence charts, AI alerts (estimates), recent activity, quick actions |
| STUDENTS & EVIDENCE | 2. **Student Directory** | Table + Student Profile (10 tabs: Overview, Academics, Skill Graph, Evidence, Learning, Assessments, Eligibility, Placement, Privacy, History) |
| STUDENTS & EVIDENCE | 3. **Evidence & Verification** | Overview, Evidence Inbox, 3-panel Review Workspace, GitHub Verification, Certificate Verification, Project Verification, Resume & Document Intelligence, Skill Verification Engine, Verification History |
| STUDENTS & EVIDENCE | 4. **Student Support & Mentoring** | Overview, At-Risk Support Cases, Individual Intervention Workspace, Mentor Allocation, Intervention Management, Outcome Tracking |
| PLACEMENT OPERATIONS | 5. **Roles & Eligibility** | Role Management, JD Intelligence, Eligibility Rule Builder, Policy Versions, Eligibility Simulation, Evaluation & Officer Approval |
| PLACEMENT OPERATIONS | 6. **Drives & Assessments** | Drive Calendar, 8-step Create Drive Wizard, Automated Scheduling Agent, Mock Drive Setup, Question Bank, AI Question Generator, Assessment Monitoring, Post-drive Outcomes |
| PLACEMENT OPERATIONS | 7. **Recruiters & Communications** | Company Directory, Recruiter & Company Management (7 tabs), Bulk Mailing, Email-to-Drive (P2), Candidate Search Oversight, Recruiter Engagement |
| DECISIONS | 8. **Review & Appeals** | Central Review Inbox, Approval Details, Override Actions, Appeals Management, Appeals Dashboard |
| INSIGHTS & GOVERNANCE | 9. **Analytics & Reports** | Placement, Cohort Skills, Industry Skill-Gap Profiler, Predictive Analytics (advisory), Mock Drive, Learning Effectiveness, Fairness Diagnostic, Accreditation, Optional Achievement Leaderboards, Export Centre |
| INSIGHTS & GOVERNANCE | 10. **Governance & Audit** | Privacy Management, Consent Firewall, Privacy Requests, Breach Management, Automation Log, Placement Flight Recorder, Access Logs, Security & Tenant Monitoring |
| CONFIGURATION | 11. **Settings & Policies** | Institution Config, Role & Permission Mgmt *(boundary check: `OQ-004`)*, Taxonomy Mgmt, Evidence Policies, Assessment Config, Notification Templates, Integrations Health, Platform Preferences |

### 2.2 Recruiter Portal (14 Destinations — Dual-Channel)
| Group | Destination | Internal Tabs / Notes |
|---|---|---|
| OVERVIEW | 1. **Dashboard** | Overall KPIs, Onboarding Status panel, Campus Placement panel, Talent Marketplace panel, **2 separate activity feeds**, quick actions |
| CAMPUS PLACEMENT | 2. **College Partnerships** | All Colleges, Invitations Received, Partnership Requests, Pending Approval, Active Partnerships, History |
| CAMPUS PLACEMENT | 3. **Placement Requirements** | Submit/edit requirements (`Draft → Submitted → Under Review → Changes Requested → Approved → Active → Closed`) |
| CAMPUS PLACEMENT | 4. **Placement Drives** | Upcoming, Active, Completed, Archived |
| CAMPUS PLACEMENT | 5. **Drive Candidates** | Authorized drive candidates + shared Candidate Profile & Dual Resume Centre |
| CAMPUS PLACEMENT | 6. **Interviews & Selection** | Recruitment Rounds, Interview Calendar, Interview Panel, Candidate Feedback, Selection Results *(assign interviewers/panels only)* |
| CAMPUS PLACEMENT | 7. **Placement Offers** | Selected, Drafts, Issued, Awaiting, Accepted, Declined, Withdrawn, Joining Status |
| TALENT MARKETPLACE | 8. **Marketplace Jobs** | Independent hiring briefs (Draft/Active/Paused/Closed/Archived); AI JD extraction w/ recruiter approval |
| TALENT MARKETPLACE | 9. **Discover Talent** | Search opted-in college + independent students, filters, explainable AI matching, Dual Resume Centre |
| TALENT MARKETPLACE | 10. **Saved Candidates** | Custom folders, saved searches, private notes |
| TALENT MARKETPLACE | 11. **Contact Requests** | All, Sent, Pending, Accepted, Declined, Expired *(contact details masked until accepted)* |
| TALENT MARKETPLACE | 12. **Hiring Pipeline** | Kanban + Table, **Marketplace Interviews** tab, **Marketplace Offers** tab |
| INSIGHTS | 13. **Hiring Analytics** | Strictly separated **Campus Placement Analytics** & **Talent Marketplace Analytics** |
| ACCOUNT | 14. **Notifications**, **Company Profile**, **Settings & Access** *(note: blueprint counts 14 primary incl. Dashboard; confirm whether Account groups Notifications/Profile/Settings under 14 or 16 — `OQ-012`)* | Company verification badge, representative/team access, notification prefs |

*Explicitly Removed:* GitHub Verification sidebar page, Generic "Assign Candidates to Hiring Managers", Permanent college student-directory access.

### 2.3 Student Portal (7 Destinations + Global Shell)
| # | Destination | Internal Tabs |
|---|---|---|
| 1 | **Home** | Dashboard, Progress, Upcoming Activities |
| 2 | **Profile & Evidence** | Overview, Skills & Attestations, Evidence Centre, GitHub Projects, Resume (Uploaded + Dynamic) |
| 3 | **Target & Gap** | Target Roles, Target Companies, Company-wise Fit *(transparent skill breakdown, not opaque %)*, Skill Gap, Recommendations |
| 4 | **Events** | View Events, My Registrations, Event History *(distinct from Company Drives & Assigned Workshops)* |
| 5 | **Drives** | **Company Drives:** Available, Eligibility, Applications, Appeals, Outcomes. **Mock Drives:** Aptitude, Coding, AI Interview, Reports & History |
| 6 | **Learning** | Learning Path, Learning Tasks, Mentorship, Walkthroughs & Vivas, Assigned Workshops |
| 7 | **Privacy & Consent** | Privacy Settings, Consent Management, Recruiter Access |

*Global Shell:* Top Bar (`Notifications`, `Support`, `Profile`), Collapsible Sidebar, **Floating Ed** (`Chat + Voice`, distinct from AI Mock Interview).

### 2.4 College Admin / Principal Portal (3 Destinations — Minimal)
| # | Destination | Contents |
|---|---|---|
| 1 | **Dashboard** | Institutional overview KPIs, dept placement summary, participating companies, trends, critical institutional alerts, PDF/Excel consolidated report download |
| 2 | **Users & Access** | Create Account, Bulk CSV/Excel Account Import (validate → preview → confirm → activation emails, NO passwords), Manage Users, Basic Roles & Permissions |
| 3 | **Administration** | Institution Details, Academic Configuration (academic year, departments), Audit & Security (account/admin changes, critical security/privacy alerts) |

---

## 3. Server-Enforced RBAC / ABAC Access Matrix

Every check executes **on the backend**, scoped by `user_id`, `role`, `tenant_id`, `department_id`, `purpose`, `consent`, and `time_window`.

| Function / Resource | Platform Support Admin | Univ Admin | College Admin (Principal) | Dept Coordinator | T&P Officer | Mentor / Assessor | Student | Recruiter |
|---|---|---|---|---|---|---|---|---|
| **Tenant / College CRUD** | Yes (onboard/config) | View / Univ hierarchy | Own college info only | No | Config non-critical | No | No | No |
| **Company Identity Verification** | **Yes** | No | No | No | View status | No | No | Submit / view own |
| **Account Creation / Bulk Import** | Platform / initial admin | Univ admins | **Yes (own college)** | No | Scoped? (`OQ-004`) | No | Self (independent only, P1) | Own company reps |
| **Department Config** | Support | View / policy | Yes (own college) | View own dept | Scoped | No | No | No |
| **Student Profiles** | **No unrestricted PII** (break-glass audited only) | Aggregated only | Summary / counts only | Own dept summary | College-wide | Assigned only | **Own only** | Approved/opted-in summary |
| **Private Academic / Demographic / Minor Data** | No | Aggregated (suppressed) | Restricted summary | Dept restricted | Authorized (demographics restricted to fairness) | No | Own | **Never** (except permitted CGPA/branch/grad year) |
| **Evidence Ledger & Snapshots** | Metadata/health only | No | No | No | Review college-wide | Assigned evidence | Own evidence | Permitted summary only (**never raw NDA/private repo**) |
| **Skill Verification & Transitions** | Policy/health | Policy oversight | No | View dept | **Yes (approve/verify)** | Attest assigned | View own | View approved states |
| **Learning Paths & Interventions** | No | Aggregated | No | Follow-up dept | **Manage** | Assigned students | Own | No |
| **Mock Drives & Question Banks** | No | Oversight | No | View dept | **Manage** | Assigned evaluations | Participate (own) | Relevant rounds (campus) |
| **Eligibility Policies & Evaluations** | No | Policy oversight | No | View dept | **Manage & approve** | No | View own + explanation | View approved outcomes |
| **Appeals & Overrides** | No | Escalation oversight | No | No | **Review & decide** | Supporting input | Submit / view own | No (status effect only) |
| **Campus Partnership & Access Window** | Revoke company globally | Oversight | No | No | **Approve college access** | No | No | Request / accept invite |
| **Campus Drives, Shortlists, Offers** | Support metadata | Aggregated | Summary only | View dept | **Coordinate / approve** | Assigned interviews | Apply / view own | Own company drives (time-bound) |
| **Marketplace Jobs / Discovery / Pipeline** | Abuse/moderation | No | No | No | **No routine access** (policy settings only) | No | Opt-in / respond / own | **Own company workspace** |
| **Resume Downloads** | No | No | No | No | Authorized college-wide | Assigned (if needed) | Own | Authorized + consent + logged |
| **Predictive Support Signals** | No | Aggregated | **No (excluded)** | Own dept (reviewed) | **Yes (advisory, reviewed)** | Assigned (reviewed?) | **Never unapproved** | **Never** |
| **Fairness Diagnostics** | No | Univ-wide (suppressed) | Summary alert only | No | **Yes (suppressed)** | No | No | **Never** |
| **Audit / Flight Recorder** | Platform security/system logs | Univ governance | Critical account/security | No | **College-scoped** | Assigned actions | Own history | Own access history |
| **Internal T&P Notes** | No | No | No | Scoped? | Yes | No | **Never** | **Never** |
| **Code Security Findings (Raw)** | No | No | No | No | Sanitized status | Authorized | **Own** | **Never** (sanitized only w/ permission) |

---

## 4. Cross-Portal Synchronization Matrix (Shared Authoritative Records)

| Action & Initiating Portal | Downstream Portal(s) | Authoritative Synchronization Result |
|---|---|---|
| **Principal imports/creates Student/Officer/Mentor** | Student / TP Officer / Mentor | Account created (`pending_activation`), activation email sent, directory updates after activation |
| **Student submits certificate / GitHub repo** | TP Officer, Mentor, Flight Recorder | Evidence Ledger item created; enters verification inbox; AI extraction queued |
| **TP Officer / Mentor approves evidence & verifies skill** | Student, Gap Engine, Eligibility Engine, Recruiter (if permitted), Analytics | Skill state → `Verified`; gaps recalculate; eligible drives flagged for evaluation; approved recruiter views reflect updated state |
| **Student completes learning task / mini-project** | Evidence Ledger, Mentor, TP Officer | New evidence artifact created for review (not auto-verified); mentor notified |
| **TP Officer assigns mentor / workshop / intervention** | Mentor, Student | Mentor sees student + task; Student sees mentor card on Home & workshop in Learning |
| **Student completes mock drive** | TP Officer, Mentor, Analytics, Gap Engine | Personal report visible to Student; cohort stats update for Officer; weak topics update learning recommendations |
| **Recruiter submits Campus Placement Requirement** | TP Officer | Appears in Officer role approval queue; AI extracts skills draft |
| **TP Officer approves Eligibility Policy & evaluates** | Student, Recruiter (approved pool) | Student sees pass/fail criteria & reason codes; Recruiter sees only approved candidate pool |
| **Student submits Eligibility Appeal** | TP Officer, Mentor (if attestation requested) | Linked appeal case opens in Review & Appeals inbox; resolution notifies Student & refreshes pool if changed |
| **Recruiter registers / accepts College Invitation** | Platform Admin (verification) + TP Officer (partnership) | Single `Company` & `CollegePartnership` record flows to verification & institutional approval |
| **TP Officer approves Recruiter partnership (time-bound)** | Recruiter | Campus Placement workspace activates for permitted season/drives until `expiry_date` |
| **TP Officer publishes Drive & confirms schedule** | Student, Recruiter, Mentor | Drive & slots appear on synchronized calendars; notifications dispatched |
| **Recruiter shortlists / records feedback / issues Campus Offer** | Student, TP Officer, Analytics | Updates Student Company Drives tracker, Officer placement outcomes & KPIs |
| **Recruiter sends Marketplace Contact Request** | Student *(NOT TP Officer)* | Student receives request; private contact details stay hidden until acceptance |
| **Recruiter downloads Uploaded or Dynamic Resume** | Audit / Student Privacy | Permission checked; file served via short-lived signed URL; `ResumeAccessLog` written |
| **Student revokes consent** | Connectors, Worker Queue, Recruiter, Resume Service, TP Officer, Audit | Token revoked, jobs cancelled, derived views reassessed, recruiter visibility suppressed, dynamic resume regenerated, alert emitted |
| **Platform Admin suspends company** | Recruiter, TP Officer, Student | Live access revoked immediately across both Campus & Marketplace channels; audited |

---

## 5. Key UI/UX Distinctions (Preventing User Confusion)

| Concept A | ≠ | Concept B |
|---|---|---|
| Open College **Events** | ≠ | **Company Drives** (recruitment) or **Assigned Workshops** (interventions) |
| **Company Drives** (campus hiring) | ≠ | **Mock Drives** (practice & assessments) |
| **Evidence** submitted | ≠ | **Skill Verification** (approved state transition) |
| **Learning Path** (roadmap) | ≠ | **Learning Tasks** (concrete evidence-producing actions) |
| **AI Mock Interview** (structured rubric assessment) | ≠ | **Ed** floating assistant (guidance chat/voice) |
| **Campus Placement** offers/pipeline/analytics | ≠ | **Talent Marketplace** offers/pipeline/analytics |
| **Uploaded Resume PDF** (unverified student upload) | ≠ | **Dynamic Resume** (profile-generated, evidence-labeled) |
| **Company Verification** (Platform Admin) | ≠ | **College Partnership Approval** (T&P Officer) |
| **Personal Progress** | ≠ | Optional **Achievement Leaderboards** (no employability rank) |
