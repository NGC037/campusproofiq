# Phase 1.6A — Student Domain Security & Correctness Audit

**Audit date:** 2026-12-23  
**Baseline:** `41e9cfb` / migration `0012_student_domain_foundation`  
**Remediation migration:** `0013_student_audit_fix`

## Confirmed findings and remediation

| Severity | Finding | Reproduction and fix |
|---|---|---|
| High | Tenant-scoped TPO and college admin gates were checked through the generic tenant-role helper. Department roles could also be granted at tenant scope and obtain institution-wide student access. | A mentor or department coordinator with only a Department A grant could pass a check against a Department B student if the role assignment had tenant scope. Student staff reads now accept tenant scope only for TPO/college admin and require exact department scope for mentors/coordinators. Platform support reads now fail closed because the audited break-glass path is not implemented. |
| High | Evidence reference UUIDs were stored and returned without a referenced record, ownership, tenant, archival, or verification check. No approved evidence model/service is present in this repository. | Supplying any UUID to academic or portfolio create/update is now rejected as `EVIDENCE_REFERENCE_UNAVAILABLE`; evidence references must not imply verification. |
| High | Minors could grant `institution_sharing`, despite no guardian authorization workflow. | All consent grants for minors now fail closed, including institutional sharing. Withdrawal remains available. |
| Medium | Duplicate consent status transitions were accepted, including repeated grants/withdrawals; transition reads could race. | Consent changes lock the student profile, reject a transition matching the latest status, and order history by timestamp plus UUID for deterministic resolution. Append-only DB protection remains in place. |
| Medium | Completeness updates were missing after academic and skill edits. Persisted rows did not identify the configuration version used. | Missing mutation paths recompute immediately. Stored section rows now include resolved configuration scope/version; API reads still recompute dynamically, so configuration changes are reflected on the next read. Unsupported dynamic required fields fail closed instead of silently appearing complete. |
| Medium | Portfolio validation was generic across project, experience and achievement records, including edits. | DTO and service checks enforce type-specific fields. Migration 0013 adds a PostgreSQL check constraint for the same invariants. |
| Low | Student audit metadata accepted arbitrary `extra` keys that could overwrite student identity/source fields. | The audit helper now rejects `extra` keys colliding with the protected student identity, section, or source fields. |

## Database and access-control review

Migration 0012 enables and forces RLS on all seven student domain tables. The policy allows the current tenant, the owning user, or platform scope. This is a coarse tenant boundary; department scope remains an application authorization responsibility because PostgreSQL context has no department setting. The staff profile endpoint now applies explicit role/scope/department checks before accessing rows. Tenant matching triggers protect child rows; composite tenant/department foreign keys protect student and academic department references. Consent has a database append-only trigger.

The live integration tests run as the local database owner, so PostgreSQL owner-bypass behavior is not evidence that the non-owner app role is constrained. Non-owner DDL denial and committed multi-connection concurrency remain unverified, as they require the separately provisioned runtime role and disposable database. No ownership or credential changes were made.

## Test coverage and results

- Added unit checks for portfolio type validation, department-scope decision logic, and unbacked evidence rejection.
- Added live PostgreSQL API coverage for rejecting unbacked evidence references.
- Existing PostgreSQL integration cases cover tenant isolation, independent student isolation, consent withdrawal, minor recruiter-discovery denial, append-only consent, and audit hash-chain verification.
- Migration upgrade to `0013_student_audit_fix` succeeded on the configured PostgreSQL database.
- Ruff and strict Mypy passed after remediation.
- Full suite: 97 passed, including live PostgreSQL integration tests.
- Ruff: passed. Strict Mypy: passed for 57 source files. Dependency check: no broken requirements.
- PostgreSQL migration upgrade/downgrade/upgrade round-trip passed. The head is `0013_student_audit_fix`.

## Remaining risks and explicitly unverified areas

- No recruiter discovery/marketplace read workflow exists; no claim is made that recruiter access is implemented.
- No guardian authorization flow exists; minor grants therefore fail closed.
- Evidence references remain unavailable until connected to the approved evidence architecture.
- Platform support student access remains denied until an audited break-glass mechanism exists.
- RLS department-aware enforcement is not database-native. Current row-level policy is tenant-wide, while service authorization enforces role and department boundaries.
- Runtime non-owner RLS behavior and independent committed concurrent transitions were not verified.
- `alembic check` reports existing baseline drift: career-preference unique constraint naming, timestamp columns in consents/completion snapshots, and the server default of the new `config_scope` field. It was not clean even though the migration round-trip succeeded; these mismatches are not concealed as a pass.
