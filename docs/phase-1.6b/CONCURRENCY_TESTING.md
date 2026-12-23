# Concurrency testing

The local cluster has no `campusproofiq_test` database. Current `campusproof_app` has no cluster CREATEDB attribute, so creating it is not permitted. The existing `campusproofiq` development database is never used for committed concurrency tests.

The new `tests/postgres/test_pg_phase16b_committed_concurrency.py` requires `CAMPUSPROOFIQ_TEST_DATABASE_URL` and `CAMPUSPROOFIQ_TEST_TENANT_ID`; it refuses to run unless the URL database name is exactly `campusproofiq_test` and current user is `campusproof_test_runtime`. It uses two independent pooled connections and commits concurrent tenant audit appends. Its concurrency case was skipped because the dedicated URL/database is absent. A separate read-only PostgreSQL test passed for self/department scope values and transaction-local reset after commit and pool checkout.

An authorized DBA must execute `docs/phase-1.6b/DBA_EXECUTION_RUNBOOK.md`, provide the test-only URL, and reset the database after testing. The broader requested independent-commit scenarios (configuration/auth/provisioning/consent/outbox/student updates) remain unverified; the current suite's transaction-rollback tests are not substitutes.
