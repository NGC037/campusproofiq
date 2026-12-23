-- Seed deterministic isolated RLS fixtures in campusproofiq_test only.
-- Run as campusproof_migrator after migrations. These records are removed by
-- reset_campusproofiq_test.sql; do not run against the development database.
\set ON_ERROR_STOP on
\connect campusproofiq_test
BEGIN;
SELECT set_config('app.scope', 'platform', true),
       set_config('app.tenant_id', '', true),
       set_config('app.department_id', '', true),
       set_config('app.user_id', '', true);

INSERT INTO colleges (id, code, slug, name)
VALUES
  ('a0000000-0000-4000-8000-000000000001', 'SEC-TEST-A', 'sec-test-a', 'Security Test A'),
  ('a0000000-0000-4000-8000-000000000002', 'SEC-TEST-B', 'sec-test-b', 'Security Test B');

INSERT INTO departments (id, tenant_id, name, code)
VALUES
  ('a1000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'Dept A1', 'A1'),
  ('a1000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000001', 'Dept A2', 'A2');

INSERT INTO users (id, email, full_name, account_status)
VALUES
  ('a2000000-0000-4000-8000-000000000001', 'rls-student-a@example.invalid', 'RLS Student A', 'active'),
  ('a2000000-0000-4000-8000-000000000002', 'rls-student-b@example.invalid', 'RLS Student B', 'active'),
  ('a2000000-0000-4000-8000-000000000003', 'rls-independent@example.invalid', 'RLS Independent', 'active'),
  ('a2000000-0000-4000-8000-000000000004', 'rls-tenant-b@example.invalid', 'RLS Tenant B', 'active'),
  ('a2000000-0000-4000-8000-000000000005', 'rls-probe@example.invalid', 'RLS Probe', 'active');

INSERT INTO student_profiles (id, user_id, student_type, tenant_id, department_id)
VALUES
  ('a3000000-0000-4000-8000-000000000001', 'a2000000-0000-4000-8000-000000000001', 'college_connected', 'a0000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000001'),
  ('a3000000-0000-4000-8000-000000000002', 'a2000000-0000-4000-8000-000000000002', 'college_connected', 'a0000000-0000-4000-8000-000000000001', 'a1000000-0000-4000-8000-000000000002'),
  ('a3000000-0000-4000-8000-000000000003', 'a2000000-0000-4000-8000-000000000004', 'college_connected', 'a0000000-0000-4000-8000-000000000002', NULL),
  ('a3000000-0000-4000-8000-000000000004', 'a2000000-0000-4000-8000-000000000003', 'independent', NULL, NULL);

INSERT INTO student_academic_records
  (id, student_profile_id, tenant_id, qualification, institution_name,
   completion_status, verification_status, source)
VALUES
  ('a4000000-0000-4000-8000-000000000001', 'a3000000-0000-4000-8000-000000000001', 'a0000000-0000-4000-8000-000000000001', 'Test A', 'Security Test A', 'in_progress', 'student_provided', 'student'),
  ('a4000000-0000-4000-8000-000000000002', 'a3000000-0000-4000-8000-000000000002', 'a0000000-0000-4000-8000-000000000001', 'Test B', 'Security Test A', 'in_progress', 'student_provided', 'student'),
  ('a4000000-0000-4000-8000-000000000003', 'a3000000-0000-4000-8000-000000000003', 'a0000000-0000-4000-8000-000000000002', 'Test B', 'Security Test B', 'in_progress', 'student_provided', 'student'),
  ('a4000000-0000-4000-8000-000000000004', 'a3000000-0000-4000-8000-000000000004', NULL, 'Test I', 'Independent', 'in_progress', 'student_provided', 'student');
COMMIT;

SELECT 'a0000000-0000-4000-8000-000000000001'::uuid AS CAMPUSPROOFIQ_TEST_TENANT_ID;
