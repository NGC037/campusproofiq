# Concurrency testing

The local cluster has no `campusproofiq_test` database. Current `campusproof_app` has no cluster CREATEDB attribute, so creating it is not permitted. The existing `campusproofiq` development database is never used for committed concurrency tests.

The new `tests/postgres/test_pg_phase16b_committed_concurrency.py` requires `CAMPUSPROOFIQ_TEST_DATABASE_URL` and refuses to run unless the URL database name is exactly `campusproofiq_test`. It uses two independent pooled connections and commits concurrent audit appends. Its concurrency case was skipped because the dedicated URL/database is absent. A separate read-only PostgreSQL test passed for self/department scope values and transaction-local reset after commit.

An authorized DBA must create the empty database, provision a non-owner test runtime, apply migrations with the migration owner, and provide a test-only URL. The broader requested independent-commit scenarios (configuration/auth/provisioning/consent/outbox/student updates) remain unverified; the current suite's transaction-rollback tests are not substitutes.
