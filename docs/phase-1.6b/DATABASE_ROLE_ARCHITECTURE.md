# Database role architecture

## Observed state (PostgreSQL 18.3, local development)

`campusproof_app` is the connection role and owns database `campusproofiq`, schema objects, and all application tables. It is LOGIN, not superuser, not CREATEDB, and not BYPASSRLS. It has database CREATE through database ownership and schema CREATE through ownership of the database's `public` schema. No memberships for this role were reported. Other cluster roles include `invoiceiq_app`, `recoveriq_app`, and `recoveriq_migrator`; `recoveriq_app` is NOLOGIN and BYPASSRLS. These unrelated roles were not changed. No secret material was queried or printed.

## Target separation

- `campusproof_migrator`: NOLOGIN, owns application schema and objects; a separately controlled DBA/CI identity may `SET ROLE` for migrations.
- `campusproof_runtime`: LOGIN with externally provisioned credential, no database/schema/object ownership, no CREATEDB/CREATEROLE/SUPERUSER/BYPASSRLS, and only necessary DML/sequence/function grants.
- `campusproof_test_runtime`: same restrictions as runtime, confined to `campusproofiq_test`.
- Existing administrative PostgreSQL role: provisions and rotates roles through the approved DBA process; never used by the web runtime.

## Provisioning prerequisite

The inspected current login lacks cluster `CREATEDB` and role-management privileges. Do not use it to provision roles or change ownership. A DBA must first inventory dependencies, provision roles and credentials outside source control, transfer object ownership under a reviewed maintenance plan, grant runtime DML, verify migration execution as migrator and application operation as runtime, then rotate the app deployment to the new role. Keep `campusproof_app` available for development until the cutover is separately validated. Do not run `ALTER ... OWNER` across the shared development database as part of this phase.

No database ownership, passwords, or roles were changed in this phase.

The exact test-only provisioning and grant sequence is in [`DBA_EXECUTION_RUNBOOK.md`](DBA_EXECUTION_RUNBOOK.md), with SQL under `backend/scripts/postgres/`. It deliberately leaves current development ownership untouched. A future development/production ownership cutover still needs a separately reviewed migration plan.
