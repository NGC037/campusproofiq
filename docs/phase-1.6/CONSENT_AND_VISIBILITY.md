# CampusProof IQ — Consent & Profile Visibility (DPDP-Aligned)

> **Phase:** 1.6  
> **Table:** `student_consents` (append-only via `trg_student_consents_append_only`)  
> **Configuration Key:** `student.consent.policy_version`

---

## 1. Privacy-Protective Defaults

- All new `student_profiles` default to `profile_visibility = 'private'`.
- Allowed values: `private`, `institution`, `recruiter_discoverable`.
- `independent` students cannot select `institution` visibility or `institution_sharing` consent.
- Enabling `institution` or `recruiter_discoverable` requires an active `granted` consent for the matching purpose (`institution_sharing` or `recruiter_discovery`).

---

## 2. Consent Withdrawal & Minor Safeguards

- `student_consents` is strictly append-only (`UPDATE` and `DELETE` are blocked by PostgreSQL trigger `protect_student_consent_history()`).
- Each consent action records the active `policy_version` resolved from Phase 1.5 configuration.
- Withdrawing `recruiter_discovery` or `institution_sharing` consent **immediately** downgrades `profile_visibility` back to `private`.
- Minor accounts (`is_minor = true`) are blocked from granting `recruiter_discovery` or `marketplace` consent without guardian workflow.
