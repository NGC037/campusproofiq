# Department-aware student RLS

Migrations `0014_department_rls` and `0015_student_self_rls` add transaction-local `app.department_id` and a department scope. `set_department_context` accepts only server-derived UUIDs and is called after the authenticated principal's active department grant is matched to the target profile. All context setters clear department context except this setter; `set_config(..., true)` makes the values transaction-local. The self-write policy preserves connected/independent student type and tenant invariants.

The student profile policy distinguishes tenant scope, department scope and owner self-scope. Each of the seven student child-table policies applies the same department restriction through its parent profile. A department context only exposes rows whose profile department equals the bound department. Tenant staff continue to use tenant context; platform support access remains denied by the application until audited break-glass exists. Recruiters have no student context and receive no implicit student-domain access.

The PostgreSQL context is trusted application state. Custom PostgreSQL GUCs can be changed by any SQL principal that has a database connection; this model protects against missing or inconsistent application context and application query mistakes, not a fully compromised runtime credential capable of arbitrary SQL. Database-owner and superuser roles remain outside RLS protection. The runtime role separation needed to reduce that blast radius is still a DBA prerequisite.

The live owner-executed integration test validates policy behavior, but does not count as non-owner verification. That requires a dedicated runtime role, as described in `DATABASE_ROLE_ARCHITECTURE.md`.
