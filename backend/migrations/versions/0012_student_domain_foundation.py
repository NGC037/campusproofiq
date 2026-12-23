"""Add scoped student profile, portfolio, consent and completeness foundation.

Revision ID: 0012_student_domain_foundation
Revises: 0011_governance_audit_rls
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_student_domain_foundation"
down_revision: str | Sequence[str] | None = "0011_governance_audit_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _common() -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    j = postgresql.JSONB()
    op.add_column("student_profiles", sa.Column("display_name", sa.String(120)))
    op.add_column("student_profiles", sa.Column("legal_name", sa.String(255)))
    op.add_column("student_profiles", sa.Column("profile_photo_ref", sa.String(512)))
    op.add_column("student_profiles", sa.Column("city", sa.String(120)))
    op.add_column("student_profiles", sa.Column("state_or_region", sa.String(120)))
    op.add_column("student_profiles", sa.Column("country_code", sa.String(2)))
    op.add_column("student_profiles", sa.Column("preferred_language", sa.String(35)))
    op.add_column("student_profiles", sa.Column("profile_visibility", sa.String(24), server_default="private", nullable=False))
    op.create_check_constraint(
        "ck_student_profiles_visibility_valid", "student_profiles",
        "profile_visibility IN ('private','institution','recruiter_discoverable')",
    )

    op.create_table(
        "student_academic_records", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("qualification", sa.String(200), nullable=False),
        sa.Column("institution_name", sa.String(255), nullable=False),
        sa.Column("department_id", sa.UUID()),
        sa.Column("specialization", sa.String(200)),
        sa.Column("starts_on", sa.Date()), sa.Column("ends_on", sa.Date()),
        sa.Column("completion_status", sa.String(24), nullable=False),
        sa.Column("score", sa.Float()), sa.Column("grading_scale", sa.String(64)),
        sa.Column("academic_year", sa.Integer()), sa.Column("semester", sa.Integer()),
        sa.Column("verification_status", sa.String(24), nullable=False),
        sa.Column("evidence_reference_id", sa.UUID()),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id", "department_id"], ["departments.tenant_id", "departments.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("starts_on IS NULL OR ends_on IS NULL OR ends_on >= starts_on", name="date_order"),
        sa.CheckConstraint("completion_status IN ('in_progress','completed','withdrawn')", name="completion_status_valid"),
        sa.CheckConstraint("verification_status IN ('student_provided','evidence_submitted','under_review','verified','rejected','expired')", name="verification_status_valid"),
        sa.CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1000)", name="score_range"),
    )
    op.create_index("ix_student_academics_profile", "student_academic_records", ["student_profile_id", "starts_on"])

    op.create_table(
        "student_career_preferences", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("preferred_roles", j, nullable=False), sa.Column("preferred_industries", j, nullable=False),
        sa.Column("preferred_locations", j, nullable=False), sa.Column("employment_types", j, nullable=False),
        sa.Column("internship_interested", sa.Boolean(), nullable=False),
        sa.Column("full_time_interested", sa.Boolean(), nullable=False),
        sa.Column("higher_education_interested", sa.Boolean(), nullable=False),
        sa.Column("objective", sa.Text()), sa.Column("available_from", sa.Date()),
    )

    op.create_table(
        "student_skills", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("skill_entry_id", sa.UUID(), sa.ForeignKey("master_data_entries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("proficiency", sa.Integer()), sa.Column("experience_years", sa.Integer()),
        sa.Column("last_used_on", sa.Date()), sa.Column("state", sa.String(24), nullable=False),
        sa.Column("evidence_reference_id", sa.UUID()), sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("verified_by_user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("student_profile_id", "skill_entry_id", name="uq_student_skill"),
        sa.CheckConstraint("proficiency IS NULL OR proficiency BETWEEN 1 AND 5", name="proficiency_range"),
        sa.CheckConstraint("experience_years IS NULL OR experience_years BETWEEN 0 AND 80", name="experience_years_range"),
        sa.CheckConstraint("state IN ('claimed','observed','evidence_linked','verified','expired')", name="state_valid"),
    )
    op.create_index("ix_student_skills_profile", "student_skills", ["student_profile_id", "state"])

    op.create_table(
        "student_portfolio_records", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("record_type", sa.String(24), nullable=False), sa.Column("title", sa.String(200), nullable=False),
        sa.Column("organization", sa.String(255)),
        sa.Column("category_entry_id", sa.UUID(), sa.ForeignKey("master_data_entries.id", ondelete="RESTRICT")),
        sa.Column("description", sa.Text()), sa.Column("role", sa.String(160)),
        sa.Column("starts_on", sa.Date()), sa.Column("ends_on", sa.Date()), sa.Column("is_team", sa.Boolean()),
        sa.Column("credential_identifier", sa.String(120)),
        sa.Column("external_url", sa.String(2048)), sa.Column("technologies", j, nullable=False),
        sa.Column("verification_status", sa.String(24), nullable=False),
        sa.Column("evidence_reference_id", sa.UUID()), sa.Column("source", sa.String(24), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("record_type IN ('project','experience','achievement')", name="record_type_valid"),
        sa.CheckConstraint("starts_on IS NULL OR ends_on IS NULL OR ends_on >= starts_on", name="date_order"),
        sa.CheckConstraint("verification_status IN ('student_provided','evidence_submitted','under_review','verified','rejected','expired')", name="verification_status_valid"),
    )
    op.create_index("ix_student_portfolio_profile_type", "student_portfolio_records", ["student_profile_id", "record_type", "archived_at"])

    op.create_table(
        "student_consents", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("purpose", sa.String(32), nullable=False), sa.Column("status", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False), sa.Column("source", sa.String(24), nullable=False),
        sa.CheckConstraint("purpose IN ('institution_sharing','recruiter_discovery','marketplace')", name="purpose_valid"),
        sa.CheckConstraint("status IN ('granted','withdrawn')", name="status_valid"),
    )
    op.create_index("ix_student_consents_profile_purpose", "student_consents", ["student_profile_id", "purpose", "created_at"])

    op.create_table(
        "student_professional_links", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("kind", sa.String(32), nullable=False), sa.Column("url", sa.String(2048), nullable=False),
        sa.UniqueConstraint("student_profile_id", "kind", name="uq_student_link_kind"),
    )

    op.create_table(
        "student_section_completions", *_common(),
        sa.Column("student_profile_id", sa.UUID(), sa.ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("colleges.id", ondelete="RESTRICT")),
        sa.Column("section_key", sa.String(64), nullable=False), sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("missing_fields", j, nullable=False),
        sa.UniqueConstraint("student_profile_id", "section_key", name="uq_student_section_completion"),
    )

    for table in (
        "student_academic_records", "student_career_preferences", "student_skills",
        "student_portfolio_records", "student_consents", "student_professional_links",
        "student_section_completions",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY {table}_scope_access ON {table}
            USING (
              app_is_platform_scope()
              OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
              OR EXISTS (SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id())
            )
            WITH CHECK (
              app_is_platform_scope()
              OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
              OR EXISTS (SELECT 1 FROM student_profiles sp
                WHERE sp.id = student_profile_id AND sp.user_id = app_current_user_id())
            )
        """)  # noqa: S608

    op.execute("""
        CREATE FUNCTION app_student_domain_tenant_matches() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE expected_tenant uuid;
        BEGIN
          SELECT tenant_id INTO expected_tenant FROM student_profiles WHERE id = NEW.student_profile_id;
          IF NOT FOUND OR NEW.tenant_id IS DISTINCT FROM expected_tenant THEN
            RAISE EXCEPTION 'student domain tenant does not match student profile';
          END IF;
          RETURN NEW;
        END $$
    """)
    for table in (
        "student_academic_records", "student_career_preferences", "student_skills",
        "student_portfolio_records", "student_consents", "student_professional_links",
        "student_section_completions",
    ):
        op.execute(f"CREATE TRIGGER trg_{table}_tenant_matches BEFORE INSERT OR UPDATE OF tenant_id, student_profile_id ON {table} FOR EACH ROW EXECUTE FUNCTION app_student_domain_tenant_matches()")

    op.execute("""
        CREATE FUNCTION protect_student_consent_history() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'student consent history is append-only'; END $$
    """)
    op.execute("CREATE TRIGGER trg_student_consents_append_only BEFORE UPDATE OR DELETE ON student_consents FOR EACH ROW EXECUTE FUNCTION protect_student_consent_history()")

    op.execute("""
        CREATE POLICY audit_events_student_profile_history ON audit_events FOR SELECT
        USING (resource_type = 'student_profile' AND metadata_json->>'student_user_id' = app_current_user_id()::text)
    """)
    op.execute("DROP POLICY audit_chain_heads_isolation ON audit_chain_heads")
    op.execute("""
        CREATE POLICY audit_chain_heads_isolation ON audit_chain_heads
        USING (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND current_setting('app.scope', true) IN ('university', 'self')
              AND (current_setting('app.scope', true) <> 'self' OR app_current_user_id() IS NOT NULL))
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND current_setting('app.scope', true) IN ('university', 'self')
              AND (current_setting('app.scope', true) <> 'self' OR app_current_user_id() IS NOT NULL))
        )
    """)
    op.execute("DROP POLICY audit_events_insert ON audit_events")
    op.execute("""
        CREATE POLICY audit_events_insert ON audit_events
        FOR INSERT
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND chain_key = 'platform'
              AND current_setting('app.scope', true) = 'university')
          OR (tenant_id IS NULL AND chain_key = 'platform'
              AND current_setting('app.scope', true) = 'self'
              AND app_current_user_id() IS NOT NULL
              AND resource_type = 'student_profile'
              AND metadata_json->>'student_user_id' = app_current_user_id()::text)
        )
    """)

    import json

    conn = op.get_bind()
    op.execute("SELECT set_config('app.scope', 'platform', true)")
    completeness_default = {
        "sections": {
            "personal": {"weight": 20, "required": ["display_name", "city"]},
            "academic": {"weight": 30, "required": ["qualification", "graduation_year"]},
            "career": {"weight": 25, "required": ["preferred_roles"]},
            "skills": {"weight": 25, "required": ["claimed_skill"]},
        },
        "independent_overrides": {
            "academic": {"weight": 30, "required": ["qualification"]},
        },
    }
    conn.execute(
        sa.text(
            """
            INSERT INTO configuration_definitions
              (id, key, data_type, description, allowed_scopes, default_value, validation_schema,
               tenant_overrides_allowed, sensitive, approval_required, restart_required, deprecated)
            VALUES
              (gen_random_uuid(), :key, :data_type, :description,
               CAST(:allowed_scopes AS jsonb), CAST(:default_value AS jsonb),
               CAST(:validation_schema AS jsonb), true, false, false, false, false)
            ON CONFLICT (key) DO NOTHING
            """
        ),
        {
            "key": "student.profile.completeness",
            "data_type": "object",
            "description": "Required student profile fields and explainable section weights.",
            "allowed_scopes": json.dumps(["platform", "university", "tenant"]),
            "default_value": json.dumps(completeness_default),
            "validation_schema": json.dumps({"type": "object", "required": ["sections"]}),
        },
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO configuration_definitions
              (id, key, data_type, description, allowed_scopes, default_value, validation_schema,
               tenant_overrides_allowed, sensitive, approval_required, restart_required, deprecated)
            VALUES
              (gen_random_uuid(), :key, :data_type, :description,
               CAST(:allowed_scopes AS jsonb), CAST(:default_value AS jsonb),
               CAST(:validation_schema AS jsonb), true, false, false, false, false)
            ON CONFLICT (key) DO NOTHING
            """
        ),
        {
            "key": "student.consent.policy_version",
            "data_type": "string",
            "description": "Active DPDP consent policy version recorded on student consent events.",
            "allowed_scopes": json.dumps(["platform", "university", "tenant"]),
            "default_value": json.dumps("dpdp-2025.1"),
            "validation_schema": json.dumps({"type": "string", "minLength": 1, "maxLength": 64}),
        },
    )
    conn.execute(
        sa.text(
            """
            INSERT INTO configuration_definitions
              (id, key, data_type, description, allowed_scopes, default_value, validation_schema,
               tenant_overrides_allowed, sensitive, approval_required, restart_required, deprecated)
            VALUES
              (gen_random_uuid(), :key, :data_type, :description,
               CAST(:allowed_scopes AS jsonb), CAST(:default_value AS jsonb),
               CAST(:validation_schema AS jsonb), true, false, false, false, false)
            ON CONFLICT (key) DO NOTHING
            """
        ),
        {
            "key": "student.profile.allowed_link_kinds",
            "data_type": "array",
            "description": "Permitted external professional link kinds on student profiles.",
            "allowed_scopes": json.dumps(["platform", "university", "tenant"]),
            "default_value": json.dumps(["linkedin", "github", "portfolio", "other"]),
            "validation_schema": json.dumps({"type": "array", "items": {"type": "string"}}),
        },
    )
    op.execute("""
        INSERT INTO master_data_categories (id,code,name,description)
        VALUES
          (gen_random_uuid(),'skill','Skills','Dynamic skill reference data.'),
          (gen_random_uuid(),'job_family','Job families','Dynamic career role reference data.'),
          (gen_random_uuid(),'industry','Industries','Dynamic industry reference data.'),
          (gen_random_uuid(),'employment_type','Employment types','Dynamic employment preference reference data.'),
          (gen_random_uuid(),'experience_type','Experience types','Dynamic experience classifications.'),
          (gen_random_uuid(),'achievement_category','Achievement categories','Dynamic achievement classifications.'),
          (gen_random_uuid(),'qualification_category','Qualification categories','Dynamic academic qualification classifications.')
        ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS audit_events_insert ON audit_events")
    op.execute("""
        CREATE POLICY audit_events_insert ON audit_events
        FOR INSERT
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND chain_key = 'platform'
              AND current_setting('app.scope', true) = 'university')
        )
    """)
    op.execute("DROP POLICY IF EXISTS audit_chain_heads_isolation ON audit_chain_heads")
    op.execute("""
        CREATE POLICY audit_chain_heads_isolation ON audit_chain_heads
        USING (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
        )
        WITH CHECK (
          app_is_platform_scope()
          OR (tenant_id IS NOT NULL AND tenant_id = app_current_tenant_id())
          OR (tenant_id IS NULL AND current_setting('app.scope', true) = 'university')
        )
    """)
    op.execute("DROP POLICY IF EXISTS audit_events_student_profile_history ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS trg_student_consents_append_only ON student_consents")
    op.execute("DROP FUNCTION IF EXISTS protect_student_consent_history()")
    for table in (
        "student_academic_records", "student_career_preferences", "student_skills",
        "student_portfolio_records", "student_consents", "student_professional_links",
        "student_section_completions",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_tenant_matches ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_scope_access ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_student_domain_tenant_matches()")
    for table in (
        "student_section_completions", "student_professional_links", "student_consents",
        "student_portfolio_records", "student_skills", "student_career_preferences",
        "student_academic_records",
    ):
        op.drop_table(table)
    op.drop_constraint("ck_student_profiles_visibility_valid", "student_profiles", type_="check")
    for column in ("profile_visibility", "preferred_language", "country_code", "state_or_region", "city", "profile_photo_ref", "legal_name", "display_name"):
        op.drop_column("student_profiles", column)
