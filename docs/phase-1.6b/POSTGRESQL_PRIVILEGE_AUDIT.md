# PostgreSQL privilege audit

Inspection was read-only against PostgreSQL 18.3. Current session and database owner are `campusproof_app`; all 39 application tables plus `alembic_version` are owned by it. `campusproof_app` is not superuser, has no CREATEDB/CREATEROLE/BYPASSRLS flags, but as database/table owner can create schema objects and perform DDL. Therefore the current runtime is not least privilege and object-owner RLS tests do not establish the production boundary.

The cluster also exposes roles `invoiceiq_app`, `recoveriq_app`, and `recoveriq_migrator`; `recoveriq_app` has BYPASSRLS but is NOLOGIN. No membership path to `campusproof_app` was found in `pg_auth_members`. These shared-cluster identities were not altered. Role credentials and password verifiers were not queried.

The audit queried role flags, memberships, current database/schema/table owners, and current database/schema create privileges. It did not exhaustively inventory every ACL on every sequence/function; run the following as DBA during role cutover:

```sql
SELECT grantee, table_schema, table_name, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public' ORDER BY grantee, table_name, privilege_type;
SELECT grantee, sequence_schema, sequence_name, privilege_type
FROM information_schema.role_usage_grants
WHERE object_type = 'SEQUENCE' AND object_schema = 'public';
SELECT grantee, routine_schema, routine_name, privilege_type
FROM information_schema.routine_privileges
WHERE routine_schema = 'public';
```

Revoke no privilege until dependencies and service operations are mapped. The application currently requires broad operational access for auth, governance, provisioning, outbox and student data; produce table-specific grants from that inventory rather than granting ownership or blanket DDL.
