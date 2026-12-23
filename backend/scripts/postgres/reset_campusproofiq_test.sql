-- Destructive, DBA-only teardown of the disposable concurrency test DB.
-- Run only after tests: psql -X -v ON_ERROR_STOP=1 -d postgres -f this_file.
\set ON_ERROR_STOP on

DO $owner_guard$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_database d
    WHERE d.datname = 'campusproofiq_test'
      AND pg_get_userbyid(d.datdba) <> 'campusproof_migrator'
  ) THEN
    RAISE EXCEPTION 'Refusing to drop campusproofiq_test: unexpected owner';
  END IF;
END
$owner_guard$;

SELECT format('DROP DATABASE %I WITH (FORCE)', datname)
FROM pg_database
WHERE datname = 'campusproofiq_test'
  AND pg_get_userbyid(datdba) = 'campusproof_migrator'
\gexec
