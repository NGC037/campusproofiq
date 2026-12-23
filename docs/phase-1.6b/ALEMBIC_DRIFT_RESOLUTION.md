# Alembic metadata reconciliation

Before remediation, `alembic check` reported five differences: career-preference unique constraint name; `updated_at` on consents; `created_at` on section completions; and the `config_scope` server default (the constraint rename appears as remove/add). PostgreSQL inspection showed these columns and constraint already existed in the applied schema. No data or historical migration was changed.

The canonical schema is the existing database/0012-0013 migration history. ORM models now match it: consent uses the timestamp mixin; section completion uses the timestamp mixin; the career unique constraint uses its actual deterministic name; and `config_scope` declares its existing `platform` server default. Migration `0014_department_rls` adds policies/functions only.

Validation on PostgreSQL 18.3: upgrade to head succeeded and `alembic check` reports `No new upgrade operations detected.` The latest 0015 downgrade/upgrade round-trip succeeded. Shared historical migrations were preserved.
