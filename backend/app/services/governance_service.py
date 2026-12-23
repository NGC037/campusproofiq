"""Validated configuration and deterministic feature evaluation."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from string import Template
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.governance import (
    ConfigurationDefinition,
    ConfigurationValue,
    ConfigurationVersion,
    FeatureFlag,
)
from app.db.tenant_context import (
    set_platform_context,
    set_university_context,
)
from app.services.audit_service import append_audit_event

_SCOPE_ORDER = ("department", "tenant", "university", "platform")
_SENSITIVE_TEMPLATE_PARTS = (
    "password",
    "token",
    "secret",
    "credential",
    "confidential",
    "authorization",
)


def _safe_template_variable(name: str) -> bool:
    lowered = name.casefold()
    return not any(part in lowered for part in _SENSITIVE_TEMPLATE_PARTS)


def validate_registered_value(definition: ConfigurationDefinition, value: Any) -> None:
    """Validate JSON value against registry type and supported bounds/enumerations."""
    expected = definition.data_type
    valid = {
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
    }[expected](value)
    schema = definition.validation_schema
    if not valid:
        raise BadRequestError(f"Configuration '{definition.key}' must be {expected}.")
    _validate_schema(value, schema, definition.key)


def _validate_schema(value: Any, schema: dict[str, Any], label: str) -> None:
    """Apply the supported JSON Schema subset without executable extensions."""
    declared_type = schema.get("type")
    type_validators = {
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
    }
    if declared_type in type_validators and not type_validators[declared_type](value):
        raise BadRequestError(f"'{label}' must be {declared_type}.")
    if "enum" in schema and value not in schema["enum"]:
        raise BadRequestError(f"'{label}' is outside its allowed values.")
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and (value < schema.get("minimum", value) or value > schema.get("maximum", value))
    ):
        raise BadRequestError(f"'{label}' is outside its allowed range.")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get(
            "maxLength", len(value)
        ):
            raise BadRequestError(f"'{label}' has an invalid length.")
        if "pattern" in schema and re.fullmatch(schema["pattern"], value) is None:
            raise BadRequestError(f"'{label}' has an invalid format.")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if any(key not in value for key in required):
            raise BadRequestError(f"'{label}' is missing required fields.")
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            raise BadRequestError(f"'{label}' contains unknown fields.")
        for key, item in value.items():
            if key in properties:
                _validate_schema(item, properties[key], f"{label}.{key}")
    if isinstance(value, list) and "items" in schema:
        for item in value:
            _validate_schema(item, schema["items"], label)


async def _scope_exists(session: AsyncSession, scope_type: str, scope_id: UUID | None) -> bool:
    """Check explicit scope identity against the institutional hierarchy."""
    if scope_type == "platform":
        return scope_id is None
    if scope_id is None:
        return False
    from app.db.models.hierarchy import College, Department, University

    if scope_type == "tenant":
        stmt = select(College.id).where(College.id == scope_id)
    elif scope_type == "university":
        stmt = select(University.id).where(University.id == scope_id)
    elif scope_type == "department":
        stmt = select(Department.id).where(Department.id == scope_id)
    else:
        return False
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def resolve_configuration(
    session: AsyncSession,
    *,
    key: str,
    scopes: dict[str, UUID | None],
) -> tuple[Any, str, int | None]:
    """Return most-specific permitted override and its version, or approved default."""
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(
                ConfigurationDefinition.key == key,
                ConfigurationDefinition.deprecated.is_(False),
            )
        )
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Configuration definition not found.")
    for scope in _SCOPE_ORDER:
        scope_id = scopes.get(scope)
        if scope == "platform":
            scope_id = None
        if scope not in definition.allowed_scopes or (scope != "platform" and scope_id is None):
            continue
        row = (
            await session.execute(
                select(ConfigurationValue).where(
                    ConfigurationValue.definition_id == definition.id,
                    ConfigurationValue.scope_type == scope,
                    ConfigurationValue.scope_id.is_(None)
                    if scope_id is None
                    else ConfigurationValue.scope_id == scope_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            continue
        version = (
            await session.execute(
                select(ConfigurationVersion).where(
                    ConfigurationVersion.configuration_value_id == row.id,
                    ConfigurationVersion.version == row.current_version,
                )
            )
        ).scalar_one()
        if version.value_json is None:
            continue
        if not definition.sensitive:
            return version.value_json, scope, version.version
    if definition.sensitive:
        raise BadRequestError("Sensitive configuration cannot be returned by this API.")
    return definition.default_value, "default", None


async def effective_integer(
    session: AsyncSession, *, key: str, fallback: int, tenant_id: UUID | None = None
) -> int:
    """Read an integer business setting with a safe deployment fallback."""
    try:
        value, _scope, _version = await resolve_configuration(
            session, key=key, scopes={"tenant": tenant_id}
        )
    except NotFoundError:
        return fallback
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        return fallback
    return value


async def write_configuration(
    session: AsyncSession,
    *,
    key: str,
    scope_type: str,
    scope_id: UUID | None,
    value: Any,
    actor_user_id: UUID,
    reason: str,
    expected_version: int | None,
    tenant_id: UUID | None = None,
    approved: bool = False,
) -> ConfigurationVersion:
    """Create a version using an expected version check; caller must authorize scope."""
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(
                ConfigurationDefinition.key == key,
                ConfigurationDefinition.deprecated.is_(False),
            )
        )
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Configuration definition not found.")
    if definition.approval_required and not approved:
        raise ConflictError("This setting requires an approved change request.")
    if scope_type not in definition.allowed_scopes:
        raise BadRequestError("This configuration is not allowed at the requested scope.")
    if scope_type == "tenant" and not definition.tenant_overrides_allowed:
        raise BadRequestError("Overrides are disabled for this configuration.")
    if (
        scope_type == "platform"
        and scope_id is not None
        or scope_type != "platform"
        and scope_id is None
    ):
        raise BadRequestError("Scope identifier does not match scope type.")
    if not await _scope_exists(session, scope_type, scope_id):
        raise BadRequestError("Configuration scope does not exist.")
    if definition.sensitive:
        raise BadRequestError("Sensitive values must use approved secret-management configuration.")
    validate_registered_value(definition, value)
    await session.execute(
        pg_insert(ConfigurationValue)
        .values(
            definition_id=definition.id,
            scope_type=scope_type,
            scope_id=scope_id,
            current_version=0,
        )
        .on_conflict_do_nothing(
            index_elements=[
                ConfigurationValue.definition_id,
                ConfigurationValue.scope_type,
                ConfigurationValue.scope_id,
            ]
        )
    )
    query = (
        select(ConfigurationValue)
        .where(
            ConfigurationValue.definition_id == definition.id,
            ConfigurationValue.scope_type == scope_type,
            ConfigurationValue.scope_id.is_(None)
            if scope_id is None
            else ConfigurationValue.scope_id == scope_id,
        )
        .with_for_update()
    )
    row = (await session.execute(query)).scalar_one()
    current = row.current_version
    if expected_version != current:
        raise ConflictError("Configuration version changed; reload before saving.")
    version = ConfigurationVersion(
        configuration_value_id=row.id,
        version=current + 1,
        value_json=value,
        changed_by_user_id=actor_user_id,
        change_reason=reason,
        created_at=datetime.now(UTC),
    )
    session.add(version)
    row.current_version = current + 1
    await session.flush()
    if tenant_id is None:
        if scope_type == "university" and scope_id is not None:
            await set_university_context(session, scope_id, actor_user_id=actor_user_id)
        else:
            await set_platform_context(session, actor_user_id=actor_user_id)
    await append_audit_event(
        session,
        action="configuration.version_created",
        resource_type="configuration",
        resource_id=str(row.id),
        actor_user_id=actor_user_id,
        tenant_id=tenant_id,
        metadata={
            "key": key,
            "scope_type": scope_type,
            "version": current + 1,
            "value_redacted": definition.sensitive,
        },
    )
    return version


async def reset_configuration_override(
    session: AsyncSession,
    *,
    key: str,
    scope_type: str,
    scope_id: UUID,
    actor_user_id: UUID,
    tenant_id: UUID | None = None,
    expected_version: int,
) -> None:
    """Remove only the current pointer; preserve immutable versions for history."""
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(
                ConfigurationDefinition.key == key,
            )
        )
    ).scalar_one_or_none()
    if definition is None or scope_type not in definition.allowed_scopes:
        raise NotFoundError("Configuration override not found.")
    if definition.approval_required:
        raise ConflictError("Resetting this configuration requires an approved change request.")
    row = (
        await session.execute(
            select(ConfigurationValue)
            .where(
                ConfigurationValue.definition_id == definition.id,
                ConfigurationValue.scope_type == scope_type,
                ConfigurationValue.scope_id == scope_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Configuration override not found.")
    if row.current_version != expected_version:
        raise ConflictError("Configuration version changed; reload before resetting.")
    # Keep version rows and mark the pointer as inherited via a tombstone version.
    row.current_version += 1
    tombstone = ConfigurationVersion(
        configuration_value_id=row.id,
        version=row.current_version,
        value_json=None,
        changed_by_user_id=actor_user_id,
        change_reason="Override reset to inherited value.",
        created_at=datetime.now(UTC),
    )
    session.add(tombstone)
    await session.flush()
    if tenant_id is None:
        if scope_type == "university":
            await set_university_context(session, scope_id, actor_user_id=actor_user_id)
        else:
            await set_platform_context(session, actor_user_id=actor_user_id)
    await append_audit_event(
        session,
        action="configuration.override_reset",
        resource_type="configuration",
        resource_id=str(row.id),
        actor_user_id=actor_user_id,
        tenant_id=tenant_id,
        metadata={"key": key, "scope_type": scope_type, "version": row.current_version},
    )


def render_notification_template(
    template_text: str, variables_schema: dict[str, Any], values: dict[str, Any]
) -> str:
    """Substitute declared simple variables only; reject shell/expression syntax."""
    declared = variables_schema.get("properties", {})
    if any(not _safe_template_variable(key) for key in declared):
        raise BadRequestError("Sensitive fields cannot be template variables.")
    required = variables_schema.get("required", [])
    if set(values) - set(declared) or any(key not in values for key in required):
        raise BadRequestError("Template variables do not match the declared schema.")
    for key, schema in declared.items():
        if key in values:
            _validate_schema(values[key], schema, key)
            if not isinstance(values[key], (str, int, float, bool)):
                raise BadRequestError("Template values must be plain scalar text.")
    template = Template(template_text)
    try:
        output = template.substitute({key: str(value) for key, value in values.items()})
    except (KeyError, ValueError) as exc:
        raise BadRequestError("Template contains an undeclared variable.") from exc
    if re.search(r"\$\{?\w+", output):
        raise BadRequestError("Template contains unresolved variables.")
    return output


def validate_template_structure(template_text: str, variables_schema: dict[str, Any]) -> None:
    """Check simple substitution names without inventing sample business values."""
    properties = variables_schema.get("properties", {})
    if any(not _safe_template_variable(key) for key in properties):
        raise BadRequestError("Sensitive fields cannot be template variables.")
    names: set[str] = set()
    for match in Template.pattern.finditer(template_text):
        if match.group("invalid") is not None:
            raise BadRequestError("Template contains invalid substitution syntax.")
        name = match.group("named") or match.group("braced")
        if name:
            names.add(name)
    if names - set(properties):
        raise BadRequestError("Template contains undeclared variables.")


async def evaluate_feature_flag(
    session: AsyncSession,
    *,
    key: str,
    scopes: dict[str, UUID | None],
    environment: str,
    now: datetime | None = None,
) -> bool:
    """Fail closed and resolve nearest flag; local kill switches dominate ancestors."""
    current = now or datetime.now(UTC)
    rows = list((await session.execute(select(FeatureFlag))).scalars())
    by_scope = {(r.key, r.scope_type, r.scope_id): r for r in rows}
    visiting: set[str] = set()

    def check(flag_key: str) -> bool:
        if flag_key in visiting:
            return False
        visiting.add(flag_key)
        candidates = [
            by_scope.get((flag_key, kind, None if kind == "platform" else scopes.get(kind)))
            for kind in _SCOPE_ORDER
            if kind == "platform" or scopes.get(kind) is not None
        ]
        relevant = [row for row in candidates if row is not None]
        platform = next((row for row in relevant if row.scope_type == "platform"), None)
        if (
            platform is None
            or platform.kill_switch
            or not platform.enabled
            or not _flag_in_window(platform, current, environment)
        ):
            visiting.discard(flag_key)
            return False
        selected = next((row for row in relevant if row.scope_type != "platform"), platform)
        if (
            selected.kill_switch
            or not selected.enabled
            or not _flag_in_window(selected, current, environment)
        ):
            visiting.discard(flag_key)
            return False
        result = all(check(dependency) for dependency in selected.dependencies)
        visiting.discard(flag_key)
        return result

    return check(key)


async def require_feature_enabled(
    session: AsyncSession,
    *,
    key: str,
    scopes: dict[str, UUID | None],
    environment: str,
) -> None:
    """Backend guard for protected routes; callers must pass authorized scope IDs."""
    if not await evaluate_feature_flag(session, key=key, scopes=scopes, environment=environment):
        raise ForbiddenError("This feature is not enabled for the requested scope.")


def _flag_in_window(flag: FeatureFlag, now: datetime, environment: str) -> bool:
    return not (
        (flag.starts_at is not None and now < flag.starts_at)
        or (flag.ends_at is not None and now >= flag.ends_at)
        or (bool(flag.environments) and environment not in flag.environments)
    )
