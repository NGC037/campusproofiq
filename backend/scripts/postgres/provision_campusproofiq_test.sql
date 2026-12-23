-- Run as an authorized PostgreSQL DBA with psql -X -v ON_ERROR_STOP=1 -d postgres -f.
-- This provisions NEW roles and the disposable campusproofiq_test database only.
-- It does not alter campusproofiq, campusproof_app, any password, or existing owner.
\set ON_ERROR_STOP on

DO $roles$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'campusproof_migrator') THEN
    EXECUTE 'CREATE ROLE campusproof_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
      'NOBYPASSRLS NOREPLICATION NOINHERIT';
  ELSIF EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = 'campusproof_migrator'
      AND (NOT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
           OR rolbypassrls OR rolreplication OR rolinherit)
  ) THEN
    RAISE EXCEPTION 'Existing campusproof_migrator has unexpected attributes; manual review required';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'campusproof_runtime') THEN
    EXECUTE 'CREATE ROLE campusproof_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
      'NOBYPASSRLS NOREPLICATION NOINHERIT';
  ELSIF EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = 'campusproof_runtime'
      AND (NOT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
           OR rolbypassrls OR rolreplication OR rolinherit)
  ) THEN
    RAISE EXCEPTION 'Existing campusproof_runtime has unexpected attributes; manual review required';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'campusproof_test_runtime') THEN
    EXECUTE 'CREATE ROLE campusproof_test_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
      'NOBYPASSRLS NOREPLICATION NOINHERIT';
  ELSIF EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = 'campusproof_test_runtime'
      AND (NOT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
           OR rolbypassrls OR rolreplication OR rolinherit)
  ) THEN
    RAISE EXCEPTION 'Existing campusproof_test_runtime has unexpected attributes; manual review required';
  END IF;
END
$roles$;

DO $memberships$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM pg_auth_members m
    JOIN pg_roles granted ON granted.oid = m.roleid
    JOIN pg_roles member_role ON member_role.oid = m.member
    WHERE granted.rolname IN (
      'campusproof_migrator', 'campusproof_runtime', 'campusproof_test_runtime'
    ) OR member_role.rolname IN (
      'campusproof_migrator', 'campusproof_runtime', 'campusproof_test_runtime'
    )
  ) THEN
    RAISE EXCEPTION 'Provisioning roles have memberships; manual least-privilege review required';
  END IF;
END
$memberships$;

DO $database_owner$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_database d
    WHERE d.datname = 'campusproofiq_test'
      AND pg_get_userbyid(d.datdba) <> 'campusproof_migrator'
  ) THEN
    RAISE EXCEPTION 'campusproofiq_test exists with unexpected owner; manual review required';
  END IF;
END
$database_owner$;

SELECT 'CREATE DATABASE campusproofiq_test OWNER campusproof_migrator TEMPLATE template0'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'campusproofiq_test')
\gexec

\connect campusproofiq_test

REVOKE ALL ON DATABASE campusproofiq_test FROM PUBLIC;
GRANT CONNECT ON DATABASE campusproofiq_test
  TO campusproof_migrator, campusproof_runtime, campusproof_test_runtime;
ALTER SCHEMA public OWNER TO campusproof_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO campusproof_runtime, campusproof_test_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE campusproof_migrator IN SCHEMA public
  REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE campusproof_migrator IN SCHEMA public
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- Credentials must be provisioned out-of-band by the DBA/secret-management process.
-- No password is embedded in this file. Migration and app roles are not members of
-- each other; neither runtime role can SET ROLE to campusproof_migrator.

SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolbypassrls, rolreplication, rolinherit
FROM pg_roles
WHERE rolname IN ('campusproof_migrator', 'campusproof_runtime', 'campusproof_test_runtime')
ORDER BY rolname;

SELECT datname, pg_get_userbyid(datdba) AS owner
FROM pg_database WHERE datname = 'campusproofiq_test';

SELECT nspname, pg_get_userbyid(nspowner) AS owner,
       has_schema_privilege('campusproof_runtime', oid, 'CREATE') AS runtime_can_create
FROM pg_namespace WHERE nspname = 'public';

-- After provisioning external credentials, run Alembic against this database as
-- campusproof_migrator. Then run grant_campusproof_runtime.sql as the DBA.
