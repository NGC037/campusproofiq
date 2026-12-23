# Audit-chain concurrency and integrity

`append_audit_event` inserts a chain head with conflict-ignore, then locks that chain's head `FOR UPDATE`, increments sequence, hashes the canonical event, and updates the head in the same transaction. Different tenant/platform chain keys lock independently. Existing audit events are protected by append-only triggers and RLS policies; verification checks sequence, previous hashes, event hashes and head state.

A new gated test runs two independent PostgreSQL connections, commits both writes, asserts both event rows, and verifies the platform chain. It requires the disposable `campusproofiq_test` database and was skipped here because that database/runtime role is not provisioned. Existing Phase 1.6 tests verify audit chains sequentially inside a rollback transaction. Concurrent committed integrity is therefore implemented as a reproducible test but not yet verified in this environment.

The local DB owner cannot prove non-owner insert/update/delete/TRUNCATE protection. A DBA-provisioned runtime test must exercise append-only triggers, RLS, function/table ACLs and policy DDL denial.
