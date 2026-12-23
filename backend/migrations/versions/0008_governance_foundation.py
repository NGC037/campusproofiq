"""Add persistent configuration and governance foundations.

Revision ID: 0008_governance_foundation
Revises: 0007_provisioning_and_delivery
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_governance_foundation"
down_revision: str | Sequence[str] | None = "0007_provisioning_and_delivery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _common(name: str) -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    j = postgresql.JSONB()
    op.create_table(
        "configuration_definitions",
        *_common("configuration_definitions"),
        sa.Column("key", sa.String(160), nullable=False, unique=True),
        sa.Column("data_type", sa.String(16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("allowed_scopes", j, nullable=False),
        sa.Column("default_value", j, nullable=False),
        sa.Column("validation_schema", j, nullable=False),
        sa.Column("tenant_overrides_allowed", sa.Boolean(), nullable=False),
        sa.Column("sensitive", sa.Boolean(), nullable=False),
        sa.Column("approval_required", sa.Boolean(), nullable=False),
        sa.Column("restart_required", sa.Boolean(), nullable=False),
        sa.Column("deprecated", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "data_type IN ('string','integer','number','boolean','object','array')",
            name="ck_configuration_definitions_data_type_valid",
        ),
    )
    op.create_table(
        "configuration_values",
        *_common("configuration_values"),
        sa.Column(
            "definition_id",
            sa.UUID(),
            sa.ForeignKey("configuration_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("current_version", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "definition_id",
            "scope_type",
            "scope_id",
            name="uq_config_scope",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_configuration_values_scope_valid",
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_configuration_values_scope_id_matches_type",
        ),
    )
    op.create_index(
        "ix_config_scope_lookup",
        "configuration_values",
        ["scope_type", "scope_id", "definition_id"],
    )
    op.create_table(
        "configuration_versions",
        *_common("configuration_versions"),
        sa.Column(
            "configuration_value_id",
            sa.UUID(),
            sa.ForeignKey("configuration_values.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("value_json", j, nullable=True),
        sa.Column("changed_by_user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("change_reason", sa.Text(), nullable=False),
        sa.UniqueConstraint("configuration_value_id", "version", name="uq_config_version"),
    )
    op.create_table(
        "configuration_change_requests",
        *_common("configuration_change_requests"),
        sa.Column(
            "definition_id",
            sa.UUID(),
            sa.ForeignKey("configuration_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("proposed_value", j, nullable=False),
        sa.Column("expected_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_by_user_id", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by_user_id", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("review_reason", sa.Text()),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','applied')",
            name="ck_configuration_change_requests_status_valid",
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_configuration_change_requests_scope_valid",
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_configuration_change_requests_scope_id_matches_type",
        ),
    )
    op.create_table(
        "feature_flags",
        *_common("feature_flags"),
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("kill_switch", sa.Boolean(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("environments", j, nullable=False),
        sa.Column("dependencies", j, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint(
            "key",
            "scope_type",
            "scope_id",
            name="uq_feature_flag_scope",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_feature_flags_scope_id_matches_type",
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_feature_flags_scope_valid",
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at",
            name="ck_feature_flags_window_valid",
        ),
    )
    op.create_table(
        "master_data_categories",
        *_common("master_data_categories"),
        sa.Column("code", sa.String(100), nullable=False, unique=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
    )
    op.create_table(
        "master_data_entries",
        *_common("master_data_entries"),
        sa.Column(
            "category_id",
            sa.UUID(),
            sa.ForeignKey("master_data_categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "parent_id", sa.UUID(), sa.ForeignKey("master_data_entries.id", ondelete="RESTRICT")
        ),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("metadata_json", j, nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True)),
        sa.Column("effective_until", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "category_id",
            "scope_type",
            "scope_id",
            "code",
            name="uq_master_entry_code_scope",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_master_data_entries_scope_id_matches_type",
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_master_data_entries_scope_valid",
        ),
    )
    op.create_table(
        "policy_definitions",
        *_common("policy_definitions"),
        sa.Column("key", sa.String(160), nullable=False, unique=True),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("schema_json", j, nullable=False),
    )
    op.create_table(
        "policy_versions",
        *_common("policy_versions"),
        sa.Column(
            "definition_id",
            sa.UUID(),
            sa.ForeignKey("policy_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("value_json", j, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("approved_by_user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("change_reason", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "definition_id",
            "scope_type",
            "scope_id",
            "version",
            name="uq_policy_version_scope",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "status IN ('draft','pending_approval','approved','rejected','active','retired')",
            name="ck_policy_versions_status_valid",
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_policy_versions_scope_id_matches_type",
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_policy_versions_scope_valid",
        ),
    )
    op.create_table(
        "notification_templates",
        *_common("notification_templates"),
        sa.Column("key", sa.String(160), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("locale", sa.String(20), nullable=False),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.UUID()),
        sa.Column("subject", sa.Text()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("variables_schema", j, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.UniqueConstraint(
            "key",
            "channel",
            "locale",
            "scope_type",
            "scope_id",
            "version",
            name="uq_notification_template_version",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "channel IN ('email','in_app','push')", name="ck_notification_templates_channel_valid"
        ),
        sa.CheckConstraint(
            "(scope_type = 'platform' AND scope_id IS NULL) OR (scope_type <> 'platform' AND scope_id IS NOT NULL)",
            name="ck_notification_templates_scope_id_matches_type",
        ),
        sa.CheckConstraint(
            "scope_type IN ('platform','university','tenant','department')",
            name="ck_notification_templates_scope_valid",
        ),
    )
    op.create_table(
        "integration_registry",
        *_common("integration_registry"),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("provider", sa.String(100)),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("configuration_status", sa.String(24), nullable=False),
        sa.Column("health_status", sa.String(24), nullable=False),
        sa.Column("environment", sa.String(24), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("required_fields", j, nullable=False),
        sa.Column("capabilities", j, nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_failure_at", sa.DateTime(timezone=True)),
        sa.Column("safe_error_summary", sa.String(500)),
        sa.UniqueConstraint(
            "key", "tenant_id", name="uq_integration_key_tenant", postgresql_nulls_not_distinct=True
        ),
    )
    op.create_index(
        "uq_policy_active_scope",
        "policy_versions",
        ["definition_id", "scope_type", "scope_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "maintenance_jobs",
        *_common("maintenance_jobs"),
        sa.Column("key", sa.String(120), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
    )
    op.create_table(
        "maintenance_job_runs",
        *_common("maintenance_job_runs"),
        sa.Column(
            "job_id",
            sa.UUID(),
            sa.ForeignKey("maintenance_jobs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("records_affected", sa.Integer(), nullable=False),
        sa.Column("safe_error_summary", sa.String(500)),
    )
    op.create_index(
        "ix_maintenance_runs_job_created", "maintenance_job_runs", ["job_id", "created_at"]
    )
    op.execute("""
        INSERT INTO configuration_definitions
          (id, key, data_type, description, allowed_scopes, default_value, validation_schema,
           tenant_overrides_allowed, sensitive, approval_required, restart_required, deprecated)
        VALUES
          (gen_random_uuid(), 'institution.import.max_file_bytes', 'integer',
           'Maximum uploaded institutional import size in bytes.', '["platform"]'::jsonb, '5242880'::jsonb,
           jsonb_build_object('minimum',1024,'maximum',52428800), false, false, false, false, false),
          (gen_random_uuid(), 'institution.import.max_rows', 'integer',
           'Maximum parsed rows in one institutional import.', '["platform"]'::jsonb, '2000'::jsonb,
           jsonb_build_object('minimum',1,'maximum',20000), false, false, false, false, false),
          (gen_random_uuid(), 'institution.import.max_uncompressed_bytes', 'integer',
           'Maximum uncompressed workbook size in bytes.', '["platform"]'::jsonb, '26214400'::jsonb,
           jsonb_build_object('minimum',1048576,'maximum',209715200), false, false, false, false, false),
          (gen_random_uuid(), 'institution.import.preview_ttl_hours', 'integer',
           'Lifetime of an unconfirmed import preview in hours.', '["platform"]'::jsonb, '24'::jsonb,
           jsonb_build_object('minimum',1,'maximum',168), false, false, false, false, false)
    """)
    # Approved Integration Register inventory only: no provider credentials or fake
    # connection claims. Entries remain unconfigured/unknown until a real adapter reports.
    op.execute("""
        INSERT INTO integration_registry
          (id, key, provider, category, configuration_status, health_status, environment,
           tenant_id, required_fields, capabilities, safe_error_summary)
        VALUES
          (gen_random_uuid(),'database','postgresql','database','configured','unknown','all',NULL,'["DATABASE_URL"]','{}',NULL),
          (gen_random_uuid(),'object_storage',NULL,'object_storage','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'ai_provider',NULL,'ai','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'voice',NULL,'voice','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'github',NULL,'github','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'transactional_email','sandbox','email','sandbox','sandbox','all',NULL,'[]',jsonb_build_object('auth_token_delivery',true,'real_delivery',false),NULL),
          (gen_random_uuid(),'coding_sql_sandbox',NULL,'sandbox','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'certificate_verification',NULL,'certificate','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'malware_scanning',NULL,'malware_scanning','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'document_generation',NULL,'document_generation','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'college_sis_erp',NULL,'sis_erp','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'college_lms',NULL,'lms','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'mailbox_parsing',NULL,'mailbox','unconfigured','unknown','all',NULL,'[]','{}',NULL),
          (gen_random_uuid(),'error_monitoring',NULL,'monitoring','unconfigured','unknown','all',NULL,'[]','{}',NULL)
    """)
    op.execute("""
        INSERT INTO maintenance_jobs (id, key, enabled, max_attempts)
        VALUES
          (gen_random_uuid(), 'delivery_secret_cleanup', true, 3),
          (gen_random_uuid(), 'expired_import_preview_cleanup', true, 3),
          (gen_random_uuid(), 'rate_limit_bucket_cleanup', true, 3)
    """)
    op.execute("""
        CREATE FUNCTION app_governance_scope_allowed(kind text, object_id uuid)
        RETURNS boolean LANGUAGE sql STABLE AS $$
          SELECT app_is_platform_scope() OR CASE kind
            WHEN 'tenant' THEN object_id = app_current_tenant_id()
            WHEN 'department' THEN EXISTS (
              SELECT 1 FROM departments d
              WHERE d.id = object_id AND d.tenant_id = app_current_tenant_id())
            WHEN 'university' THEN EXISTS (
              SELECT 1 WHERE object_id = NULLIF(current_setting('app.university_id', true), '')::uuid)
            ELSE false END
        $$;
    """)

    scoped = (
        "configuration_values",
        "feature_flags",
        "master_data_entries",
        "notification_templates",
    )
    for table in (
        *scoped,
        "integration_registry",
        "configuration_definitions",
        "configuration_versions",
        "configuration_change_requests",
        "master_data_categories",
        "policy_definitions",
        "maintenance_jobs",
        "maintenance_job_runs",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")

    for table in scoped:
        predicate = "app_governance_scope_allowed(scope_type, scope_id)"
        op.execute(
            f"CREATE POLICY {table}_scope_access ON {table} USING ({predicate}) WITH CHECK ({predicate})"
        )
    for table in (
        "configuration_values",
        "feature_flags",
        "notification_templates",
        "policy_versions",
    ):
        op.execute(
            f"CREATE POLICY {table}_global_read ON {table} FOR SELECT "
            "USING (scope_type = 'platform' AND scope_id IS NULL)"
        )
    op.execute(
        "CREATE POLICY master_data_global_read ON master_data_entries FOR SELECT USING (scope_type = 'platform')"
    )
    op.execute(
        "CREATE POLICY integration_registry_scope_access ON integration_registry USING (app_is_platform_scope() OR tenant_id = app_current_tenant_id()) WITH CHECK (app_is_platform_scope() OR tenant_id = app_current_tenant_id())"
    )
    # Definitions and category names are non-secret metadata. Tenant requests can read them;
    # mutation remains platform-only. Version rows inherit their scoped owner's visibility.
    op.execute(
        "CREATE POLICY configuration_definitions_read ON configuration_definitions FOR SELECT USING (true)"
    )
    op.execute(
        "CREATE POLICY configuration_definitions_write ON configuration_definitions FOR ALL USING (app_is_platform_scope()) WITH CHECK (app_is_platform_scope())"
    )
    op.execute(
        "CREATE POLICY master_data_categories_read ON master_data_categories FOR SELECT USING (true)"
    )
    op.execute(
        "CREATE POLICY master_data_categories_write ON master_data_categories FOR ALL USING (app_is_platform_scope()) WITH CHECK (app_is_platform_scope())"
    )
    op.execute(
        "CREATE POLICY policy_definitions_read ON policy_definitions FOR SELECT USING (true)"
    )
    op.execute(
        "CREATE POLICY policy_definitions_write ON policy_definitions FOR ALL USING (app_is_platform_scope()) WITH CHECK (app_is_platform_scope())"
    )
    op.execute(
        "CREATE POLICY configuration_versions_scope_access ON configuration_versions USING (app_is_platform_scope() OR EXISTS (SELECT 1 FROM configuration_values v WHERE v.id = configuration_value_id AND app_governance_scope_allowed(v.scope_type, v.scope_id))) WITH CHECK (app_is_platform_scope() OR EXISTS (SELECT 1 FROM configuration_values v WHERE v.id = configuration_value_id AND app_governance_scope_allowed(v.scope_type, v.scope_id)))"
    )
    op.execute(
        "CREATE POLICY configuration_versions_global_read ON configuration_versions FOR SELECT USING (EXISTS (SELECT 1 FROM configuration_values v WHERE v.id = configuration_value_id AND v.scope_type = 'platform' AND v.scope_id IS NULL))"
    )
    op.execute(
        "CREATE POLICY configuration_change_requests_scope_access ON configuration_change_requests USING (app_is_platform_scope() OR app_governance_scope_allowed(scope_type, scope_id)) WITH CHECK (app_is_platform_scope() OR app_governance_scope_allowed(scope_type, scope_id))"
    )
    op.execute(
        "CREATE POLICY policy_versions_scope_access ON policy_versions USING (app_governance_scope_allowed(scope_type, scope_id)) WITH CHECK (app_governance_scope_allowed(scope_type, scope_id))"
    )
    for table in ("maintenance_jobs", "maintenance_job_runs"):
        op.execute(
            f"CREATE POLICY {table}_platform_only ON {table} USING (app_is_platform_scope()) WITH CHECK (app_is_platform_scope())"
        )
    op.execute("""
        CREATE FUNCTION protect_governance_version_content()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_TABLE_NAME = 'configuration_versions' THEN
            RAISE EXCEPTION 'configuration_versions is append-only';
          ELSIF TG_TABLE_NAME = 'policy_versions' THEN
            IF (to_jsonb(NEW) - ARRAY['status','approved_by_user_id','updated_at'])
               IS DISTINCT FROM
               (to_jsonb(OLD) - ARRAY['status','approved_by_user_id','updated_at']) THEN
              RAISE EXCEPTION 'policy version content is immutable';
            END IF;
          ELSIF TG_TABLE_NAME = 'notification_templates' THEN
            IF (to_jsonb(NEW) - ARRAY['active','updated_at'])
               IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['active','updated_at']) THEN
              RAISE EXCEPTION 'notification template versions are immutable';
            END IF;
          END IF;
          RETURN NEW;
        END
        $$;
        CREATE TRIGGER trg_configuration_versions_immutable
          BEFORE UPDATE OR DELETE ON configuration_versions
          FOR EACH ROW EXECUTE FUNCTION protect_governance_version_content();
        CREATE TRIGGER trg_policy_versions_immutable
          BEFORE UPDATE ON policy_versions
          FOR EACH ROW EXECUTE FUNCTION protect_governance_version_content();
        CREATE TRIGGER trg_notification_templates_immutable
          BEFORE UPDATE ON notification_templates
          FOR EACH ROW EXECUTE FUNCTION protect_governance_version_content();
        CREATE FUNCTION prevent_governance_version_truncate()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'governance history cannot be truncated'; END
        $$;
        CREATE TRIGGER trg_configuration_versions_no_truncate
          BEFORE TRUNCATE ON configuration_versions
          FOR EACH STATEMENT EXECUTE FUNCTION prevent_governance_version_truncate();
        CREATE TRIGGER trg_policy_versions_no_truncate
          BEFORE TRUNCATE ON policy_versions
          FOR EACH STATEMENT EXECUTE FUNCTION prevent_governance_version_truncate();
        CREATE TRIGGER trg_notification_templates_no_truncate
          BEFORE TRUNCATE ON notification_templates
          FOR EACH STATEMENT EXECUTE FUNCTION prevent_governance_version_truncate();
    """)


def downgrade() -> None:
    tables = (
        "maintenance_job_runs",
        "maintenance_jobs",
        "integration_registry",
        "notification_templates",
        "policy_versions",
        "policy_definitions",
        "master_data_entries",
        "master_data_categories",
        "feature_flags",
        "configuration_versions",
        "configuration_change_requests",
        "configuration_values",
        "configuration_definitions",
    )
    policies = {
        "configuration_definitions": (
            "configuration_definitions_read",
            "configuration_definitions_write",
        ),
        "master_data_categories": ("master_data_categories_read", "master_data_categories_write"),
        "policy_definitions": ("policy_definitions_read", "policy_definitions_write"),
        "master_data_entries": ("master_data_entries_scope_access", "master_data_global_read"),
        "configuration_values": (
            "configuration_values_scope_access",
            "configuration_values_global_read",
        ),
        "feature_flags": ("feature_flags_scope_access", "feature_flags_global_read"),
        "notification_templates": (
            "notification_templates_scope_access",
            "notification_templates_global_read",
        ),
        "policy_versions": ("policy_versions_scope_access", "policy_versions_global_read"),
        "configuration_versions": (
            "configuration_versions_scope_access",
            "configuration_versions_global_read",
        ),
        "configuration_change_requests": ("configuration_change_requests_scope_access",),
        "integration_registry": ("integration_registry_scope_access",),
        "maintenance_jobs": ("maintenance_jobs_platform_only",),
        "maintenance_job_runs": ("maintenance_job_runs_platform_only",),
    }
    for table in tables:
        names = policies.get(table, (f"{table}_scope_access",))
        for name in names:
            op.execute(f"DROP POLICY IF EXISTS {name} ON {table}")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_configuration_versions_immutable ON configuration_versions"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_immutable ON policy_versions")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_notification_templates_immutable ON notification_templates"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_configuration_versions_no_truncate ON configuration_versions"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_policy_versions_no_truncate ON policy_versions")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_notification_templates_no_truncate ON notification_templates"
    )
    op.execute("DROP FUNCTION IF EXISTS protect_governance_version_content()")
    op.execute("DROP FUNCTION IF EXISTS prevent_governance_version_truncate()")
    for table in tables:
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS app_governance_scope_allowed(text, uuid)")
