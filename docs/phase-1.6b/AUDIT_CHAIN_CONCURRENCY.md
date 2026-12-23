# Audit-chain concurrency and integrity

`append_audit_event` inserts a chain head with conflict-ignore, then locks that chain's head `FOR UPDATE`, increments sequence, hashes the canonical event, and updates the head in the same transaction. Different tenant/platform chain keys lock independently. Existing audit events are protected by append-only triggers and RLS policies; verification checks sequence, previous hashes, event hashes and head state.

A new gated test runs two independent PostgreSQL connections as `campusproof_test_runtime`, commits both writes to a seeded tenant chain, asserts both event rows, and verifies that tenant chain. It requires `campusproofiq_test` and a seeded tenant ID and was skipped here because that database/runtime role is not provisioned. Existing Phase 1.6 tests verify audit chains sequentially inside a rollback transaction. Concurrent committed integrity is therefore implemented as a reproducible test but not yet verified in this environment.

The local DB owner cannot prove non-owner insert/update/delete/TRUNCATE protection. A DBA-provisioned runtime test must exercise append-only triggers, RLS, function/table ACLs and policy DDL denial. Audit test events are append-only and remain until the dedicated test database is reset; the reset script drops only `campusproofiq_test` after verification.
