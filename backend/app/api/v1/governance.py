"""Authenticated configuration, feature, master-data and integration APIs."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_principal, require_platform_principal
from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.audit import AuditEvent
from app.db.models.enums import RoleCode
from app.db.models.governance import (
    ConfigurationChangeRequest,
    ConfigurationDefinition,
    ConfigurationValue,
    ConfigurationVersion,
    FeatureFlag,
    IntegrationRegistry,
    MaintenanceJob,
    MaintenanceJobRun,
    MasterDataCategory,
    MasterDataEntry,
    NotificationTemplate,
    PolicyDefinition,
    PolicyVersion,
)
from app.db.models.hierarchy import College, Department
from app.db.session import get_db_session
from app.db.tenant_context import set_platform_context, set_tenant_context, set_university_context
from app.schemas.governance import (
    ConfigurationChangeRequestResponse,
    ConfigurationCompareResponse,
    ConfigurationDefinitionCreateRequest,
    ConfigurationDefinitionResponse,
    ConfigurationVersionResponse,
    ConfigurationWriteRequest,
    EffectiveConfigurationResponse,
    FeatureFlagEvaluationResponse,
    FeatureFlagResponse,
    FeatureFlagWriteRequest,
    GovernanceAuditResponse,
    IntegrationStatusResponse,
    MaintenanceJobStatusResponse,
    MaintenanceRunResponse,
    MasterDataCategoryRequest,
    MasterDataCategoryResponse,
    MasterDataEntryRequest,
    MasterDataEntryResponse,
    MasterDataEntryUpdateRequest,
    NotificationTemplateResponse,
    NotificationTemplateWriteRequest,
    PolicyDefinitionRequest,
    PolicyDefinitionResponse,
    PolicyVersionCreateRequest,
    PolicyVersionResponse,
    TemplatePreviewRequest,
    TemplatePreviewResponse,
)
from app.services.audit_service import append_audit_event
from app.services.authorization import (
    AuthenticatedPrincipal,
    require_platform_access,
    require_tenant_access,
)
from app.services.governance_service import (
    _validate_schema,
    evaluate_feature_flag,
    render_notification_template,
    reset_configuration_override,
    resolve_configuration,
    validate_template_structure,
    write_configuration,
)
from app.services.maintenance_service import MaintenanceRunner

router = APIRouter(prefix="/governance", tags=["Platform Governance"])
_platform = require_platform_principal()


async def _bind_scope(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    *,
    scope_type: str,
    scope_id: UUID | None,
) -> tuple[UUID | None, UUID | None, UUID | None]:
    """Authorize requested hierarchy scope, bind RLS and return resolution IDs."""
    if scope_type == "platform":
        require_platform_access(principal)
        if scope_id is not None:
            raise BadRequestError("Platform scope cannot include an identifier.")
        await set_platform_context(session, actor_user_id=principal.user_id)
        return None, None, None
    if scope_id is None:
        raise BadRequestError("Institutional scope requires an identifier.")
    if scope_type == "tenant":
        require_tenant_access(
            principal, scope_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, scope_id)
        college = (
            await session.execute(select(College).where(College.id == scope_id))
        ).scalar_one()
        return college.university_id, college.id, None
    if scope_type == "department":
        await set_platform_context(session, actor_user_id=principal.user_id)
        dept = (
            await session.execute(select(Department).where(Department.id == scope_id))
        ).scalar_one_or_none()
        if dept is None:
            raise NotFoundError("Department scope not found.")
        require_tenant_access(
            principal, dept.tenant_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, dept.tenant_id)
        college = (
            await session.execute(select(College).where(College.id == dept.tenant_id))
        ).scalar_one()
        return college.university_id, college.id, dept.id
    if scope_type == "university":
        if not principal.has_university_role(scope_id):
            raise ForbiddenError("University-level authorization required.")
        await set_university_context(session, scope_id, actor_user_id=principal.user_id)
        return scope_id, None, None
    raise BadRequestError("Unsupported governance scope.")


@router.get("/configuration/definitions", response_model=list[ConfigurationDefinitionResponse])
async def list_configuration_definitions(
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[ConfigurationDefinitionResponse]:
    if _principal.has_platform_role():
        await set_platform_context(session, actor_user_id=_principal.user_id)
    rows = (
        await session.execute(select(ConfigurationDefinition).order_by(ConfigurationDefinition.key))
    ).scalars()
    return [
        ConfigurationDefinitionResponse(
            key=row.key,
            data_type=row.data_type,
            description=row.description,
            allowed_scopes=row.allowed_scopes,
            default_value="[REDACTED]" if row.sensitive else row.default_value,
            validation_schema=row.validation_schema,
            tenant_overrides_allowed=row.tenant_overrides_allowed,
            sensitive=row.sensitive,
            approval_required=row.approval_required,
            restart_required=row.restart_required,
            deprecated=row.deprecated,
        )
        for row in rows
    ]


@router.post(
    "/configuration/definitions",
    response_model=ConfigurationDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_configuration_definition(
    payload: ConfigurationDefinitionCreateRequest,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationDefinitionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    if payload.sensitive and payload.default_value is not None:
        raise BadRequestError("Sensitive definitions cannot contain a default secret value.")
    if payload.sensitive and not payload.approval_required:
        raise BadRequestError("Sensitive definitions must require approval.")
    if "platform" not in payload.allowed_scopes:
        raise BadRequestError("Configuration definitions must support platform scope.")
    if payload.tenant_overrides_allowed and "tenant" not in payload.allowed_scopes:
        raise BadRequestError("Tenant overrides require tenant scope in the allowed scopes.")
    row = ConfigurationDefinition(**payload.model_dump())
    from app.services.governance_service import validate_registered_value

    validate_registered_value(row, payload.default_value) if not payload.sensitive else None
    session.add(row)
    await session.flush()
    await append_audit_event(
        session,
        action="configuration.definition_created",
        resource_type="configuration_definition",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        metadata={"key": row.key, "sensitive": row.sensitive},
    )
    return ConfigurationDefinitionResponse(
        key=row.key,
        data_type=row.data_type,
        description=row.description,
        allowed_scopes=row.allowed_scopes,
        default_value="[REDACTED]" if row.sensitive else row.default_value,
        validation_schema=row.validation_schema,
        tenant_overrides_allowed=row.tenant_overrides_allowed,
        sensitive=row.sensitive,
        approval_required=row.approval_required,
        restart_required=row.restart_required,
        deprecated=row.deprecated,
    )


@router.get("/configuration/effective/{key}", response_model=EffectiveConfigurationResponse)
async def get_effective_configuration(
    key: str,
    scope_type: str = Query(
        default="platform", pattern="^(platform|university|tenant|department)$"
    ),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> EffectiveConfigurationResponse:
    university_id, tenant_id, department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    value, source, version = await resolve_configuration(
        session,
        key=key,
        scopes={"university": university_id, "tenant": tenant_id, "department": department_id},
    )
    return EffectiveConfigurationResponse(
        key=key, value=value, source_scope=source, version=version
    )


@router.put("/configuration/{key}", response_model=ConfigurationVersionResponse)
async def put_configuration(
    key: str,
    payload: ConfigurationWriteRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationVersionResponse:
    university_id, tenant_id, department_id = await _bind_scope(
        session, principal, scope_type=payload.scope_type, scope_id=payload.scope_id
    )
    if payload.scope_type == "department" and department_id is not None:
        college = (
            await session.execute(select(College).where(College.id == tenant_id))
        ).scalar_one()
        await set_tenant_context(session, college.id)
    version = await write_configuration(
        session,
        key=key,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        value=payload.value,
        expected_version=payload.expected_version,
        actor_user_id=principal.user_id,
        reason=payload.reason,
        tenant_id=payload.scope_id if payload.scope_type == "tenant" else None,
    )
    if payload.scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    elif tenant_id is not None and payload.scope_type in {"tenant", "department"}:
        await set_tenant_context(session, tenant_id)
    if payload.scope_type == "university" and payload.scope_id is not None:
        await set_university_context(session, payload.scope_id, actor_user_id=principal.user_id)
    return ConfigurationVersionResponse(
        id=version.id,
        configuration_value_id=version.configuration_value_id,
        version=version.version,
        value=version.value_json,
        changed_by_user_id=version.changed_by_user_id,
        change_reason=version.change_reason,
        created_at=version.created_at,
    )


@router.get("/configuration/{key}/history", response_model=list[ConfigurationVersionResponse])
async def configuration_history(
    key: str,
    scope_type: str = Query(pattern="^(platform|university|tenant|department)$"),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[ConfigurationVersionResponse]:
    university_id, tenant_id, _department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(ConfigurationDefinition.key == key)
        )
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Configuration definition not found.")
    value = (
        await session.execute(
            select(ConfigurationValue).where(
                ConfigurationValue.definition_id == definition.id,
                ConfigurationValue.scope_type == scope_type,
                ConfigurationValue.scope_id.is_(None)
                if scope_id is None
                else ConfigurationValue.scope_id == scope_id,
            )
        )
    ).scalar_one_or_none()
    if value is None:
        return []
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    versions = (
        await session.execute(
            select(ConfigurationVersion)
            .where(ConfigurationVersion.configuration_value_id == value.id)
            .order_by(ConfigurationVersion.version.desc())
            .limit(100)
        )
    ).scalars()
    if definition.sensitive:
        return [
            ConfigurationVersionResponse(
                id=v.id,
                configuration_value_id=v.configuration_value_id,
                version=v.version,
                value="[REDACTED]",
                changed_by_user_id=v.changed_by_user_id,
                change_reason=v.change_reason,
                created_at=v.created_at,
            )
            for v in versions
        ]
    return [
        ConfigurationVersionResponse(
            id=v.id,
            configuration_value_id=v.configuration_value_id,
            version=v.version,
            value="[REDACTED]" if definition.sensitive else v.value_json,
            changed_by_user_id=v.changed_by_user_id,
            change_reason=v.change_reason,
            created_at=v.created_at,
        )
        for v in versions
    ]


@router.delete("/configuration/{key}/override", status_code=status.HTTP_204_NO_CONTENT)
async def reset_configuration(
    key: str,
    scope_type: str = Query(pattern="^(university|tenant|department)$"),
    scope_id: UUID = Query(),  # noqa: B008
    expected_version: int = Query(ge=1),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> None:
    university_id, tenant_id, _ = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    if scope_type == "department" and tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    await reset_configuration_override(
        session,
        key=key,
        scope_type=scope_type,
        scope_id=scope_id,
        actor_user_id=principal.user_id,
        tenant_id=tenant_id if scope_type == "tenant" else None,
        expected_version=expected_version,
    )
    if scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    elif tenant_id is not None:
        await set_tenant_context(session, tenant_id)


@router.get("/configuration/{key}/compare", response_model=ConfigurationCompareResponse)
async def compare_configuration_versions(
    key: str,
    scope_type: str = Query(pattern="^(platform|university|tenant|department)$"),
    left_version: int = Query(ge=1),
    right_version: int = Query(ge=1),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationCompareResponse:
    university_id, tenant_id, _department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(
                ConfigurationDefinition.key == key,
            )
        )
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Configuration definition not found.")
    value_row = (
        await session.execute(
            select(ConfigurationValue).where(
                ConfigurationValue.definition_id == definition.id,
                ConfigurationValue.scope_type == scope_type,
                ConfigurationValue.scope_id.is_(None)
                if scope_id is None
                else ConfigurationValue.scope_id == scope_id,
            )
        )
    ).scalar_one_or_none()
    if value_row is None:
        raise NotFoundError("Configuration history not found.")
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    versions = list(
        (
            await session.execute(
                select(ConfigurationVersion).where(
                    ConfigurationVersion.configuration_value_id == value_row.id,
                    ConfigurationVersion.version.in_([left_version, right_version]),
                )
            )
        ).scalars()
    )
    by_number = {row.version: row for row in versions}
    if left_version not in by_number or right_version not in by_number:
        raise NotFoundError("Requested configuration version not found.")
    left, right = by_number[left_version].value_json, by_number[right_version].value_json
    if definition.sensitive:
        return ConfigurationCompareResponse(
            key=key,
            left_version=left_version,
            right_version=right_version,
            identical=left == right,
            left_value="[REDACTED]",
            right_value="[REDACTED]",
        )
    return ConfigurationCompareResponse(
        key=key,
        left_version=left_version,
        right_version=right_version,
        identical=left == right,
        left_value="[REDACTED]" if definition.sensitive else left,
        right_value="[REDACTED]" if definition.sensitive else right,
    )


@router.post(
    "/configuration/{key}/change-requests",
    response_model=ConfigurationChangeRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def request_configuration_change(
    key: str,
    payload: ConfigurationWriteRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationChangeRequestResponse:
    await _bind_scope(session, principal, scope_type=payload.scope_type, scope_id=payload.scope_id)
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
    if not definition.approval_required:
        raise BadRequestError("This configuration does not require an approval request.")
    if definition.sensitive:
        raise BadRequestError("Sensitive settings require approved secret management.")
    from app.services.governance_service import validate_registered_value

    validate_registered_value(definition, payload.value)
    request = ConfigurationChangeRequest(
        definition_id=definition.id,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        proposed_value=payload.value,
        expected_version=payload.expected_version,
        status="pending",
        requested_by_user_id=principal.user_id,
        reason=payload.reason,
    )
    session.add(request)
    await session.flush()
    if payload.scope_type == "university" and payload.scope_id is not None:
        await set_university_context(session, payload.scope_id, actor_user_id=principal.user_id)
    elif payload.scope_type == "tenant":
        if payload.scope_id is None:
            raise BadRequestError("Tenant scope requires an identifier.")
        await set_tenant_context(session, payload.scope_id)
    else:
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="configuration.change_requested",
        resource_type="configuration_change_request",
        resource_id=str(request.id),
        actor_user_id=principal.user_id,
        tenant_id=payload.scope_id if payload.scope_type == "tenant" else None,
        metadata={"key": key, "scope_type": payload.scope_type},
    )
    return ConfigurationChangeRequestResponse.model_validate(request, from_attributes=True)


@router.post(
    "/configuration/change-requests/{request_id}/approve",
    response_model=ConfigurationVersionResponse,
)
async def approve_configuration_change(
    request_id: UUID,
    review_reason: str = Query(min_length=3, max_length=1000),
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationVersionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    request = (
        await session.execute(
            select(ConfigurationChangeRequest)
            .where(
                ConfigurationChangeRequest.id == request_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if request is None:
        raise NotFoundError("Configuration change request not found.")
    if request.status != "pending":
        raise ConflictError("Only pending configuration requests can be approved.")
    definition = (
        await session.execute(
            select(ConfigurationDefinition).where(
                ConfigurationDefinition.id == request.definition_id
            )
        )
    ).scalar_one()
    version = await write_configuration(
        session,
        key=definition.key,
        scope_type=request.scope_type,
        scope_id=request.scope_id,
        value=request.proposed_value,
        actor_user_id=principal.user_id,
        reason=request.reason,
        expected_version=request.expected_version,
        tenant_id=request.scope_id if request.scope_type == "tenant" else None,
        approved=True,
    )
    if request.scope_type == "tenant" and request.scope_id is not None:
        await set_tenant_context(session, request.scope_id)
    elif request.scope_type == "university" and request.scope_id is not None:
        await set_university_context(session, request.scope_id, actor_user_id=principal.user_id)
    request.status = "applied"
    request.reviewed_by_user_id = principal.user_id
    request.review_reason = review_reason
    await session.flush()
    await append_audit_event(
        session,
        action="configuration.change_approved",
        resource_type="configuration_change_request",
        resource_id=str(request.id),
        actor_user_id=principal.user_id,
        tenant_id=request.scope_id if request.scope_type == "tenant" else None,
        metadata={"key": definition.key, "version": version.version},
    )
    return ConfigurationVersionResponse(
        id=version.id,
        configuration_value_id=version.configuration_value_id,
        version=version.version,
        value=version.value_json,
        changed_by_user_id=version.changed_by_user_id,
        change_reason=version.change_reason,
        created_at=version.created_at,
    )


@router.post(
    "/configuration/change-requests/{request_id}/reject",
    response_model=ConfigurationChangeRequestResponse,
)
async def reject_configuration_change(
    request_id: UUID,
    review_reason: str = Query(min_length=3, max_length=1000),
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ConfigurationChangeRequestResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    request = (
        await session.execute(
            select(ConfigurationChangeRequest)
            .where(ConfigurationChangeRequest.id == request_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if request is None:
        raise NotFoundError("Configuration change request not found.")
    if request.status != "pending":
        raise ConflictError("Only pending configuration requests can be rejected.")
    request.status = "rejected"
    request.reviewed_by_user_id = principal.user_id
    request.review_reason = review_reason
    if request.scope_type == "tenant" and request.scope_id is not None:
        await set_tenant_context(session, request.scope_id)
    elif request.scope_type == "university" and request.scope_id is not None:
        await set_university_context(session, request.scope_id, actor_user_id=principal.user_id)
    await session.flush()
    await append_audit_event(
        session,
        action="configuration.change_rejected",
        resource_type="configuration_change_request",
        resource_id=str(request.id),
        actor_user_id=principal.user_id,
        tenant_id=request.scope_id if request.scope_type == "tenant" else None,
        metadata={"review_reason": review_reason},
    )
    return ConfigurationChangeRequestResponse.model_validate(request, from_attributes=True)


@router.get("/feature-flags", response_model=list[FeatureFlagResponse])
async def list_feature_flags(
    _principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[FeatureFlagResponse]:
    await set_platform_context(session)
    rows = (await session.execute(select(FeatureFlag).order_by(FeatureFlag.key))).scalars()
    return [FeatureFlagResponse.model_validate(row, from_attributes=True) for row in rows]


@router.put("/feature-flags/{key}", response_model=FeatureFlagResponse)
async def put_feature_flag(
    key: str,
    payload: FeatureFlagWriteRequest,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> FeatureFlagResponse:
    if key.split(".", 1)[0] in {"auth", "security", "privacy", "rbac", "audit", "tenant_isolation"}:
        raise BadRequestError("Security and privacy invariants cannot be managed as feature flags.")
    await _bind_scope(session, principal, scope_type=payload.scope_type, scope_id=payload.scope_id)
    if payload.ends_at and payload.starts_at and payload.ends_at <= payload.starts_at:
        raise BadRequestError("Feature flag end time must be after start time.")
    row = (
        await session.execute(
            select(FeatureFlag)
            .where(
                FeatureFlag.key == key,
                FeatureFlag.scope_type == payload.scope_type,
                FeatureFlag.scope_id.is_(None)
                if payload.scope_id is None
                else FeatureFlag.scope_id == payload.scope_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    version = row.version if row else 0
    if payload.expected_version != version:
        raise ConflictError("Feature flag version changed; reload before saving.")
    old = {"enabled": row.enabled, "kill_switch": row.kill_switch} if row else None
    if row is None:
        row = FeatureFlag(key=key, scope_type=payload.scope_type, scope_id=payload.scope_id)
        session.add(row)
    row.enabled = payload.enabled
    row.kill_switch = payload.kill_switch
    row.starts_at, row.ends_at = payload.starts_at, payload.ends_at
    row.environments, row.dependencies = payload.environments, payload.dependencies
    row.version = version + 1
    await session.flush()
    if payload.scope_type != "tenant":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="feature_flag.version_created",
        resource_type="feature_flag",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=payload.scope_id if payload.scope_type == "tenant" else None,
        metadata={
            "key": key,
            "old": old,
            "new": {"enabled": row.enabled, "kill_switch": row.kill_switch},
            "version": row.version,
        },
    )
    return FeatureFlagResponse.model_validate(row, from_attributes=True)


@router.get("/feature-flags/{key}/evaluate", response_model=FeatureFlagEvaluationResponse)
async def evaluate_flag(
    key: str,
    scope_type: str = Query(default="platform", pattern="^(platform|tenant)$"),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> FeatureFlagEvaluationResponse:
    university_id, tenant_id, department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    env = get_settings().app_env
    enabled = await evaluate_feature_flag(
        session,
        key=key,
        scopes={"university": university_id, "tenant": tenant_id, "department": department_id},
        environment=env,
    )
    return FeatureFlagEvaluationResponse(key=key, enabled=enabled, environment=env)


@router.get("/feature-flags/{key}/history", response_model=list[GovernanceAuditResponse])
async def feature_flag_history(
    key: str,
    scope_type: str = Query(pattern="^(platform|university|tenant|department)$"),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[GovernanceAuditResponse]:
    _university_id, tenant_id, _department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    row = (
        await session.execute(
            select(FeatureFlag).where(
                FeatureFlag.key == key,
                FeatureFlag.scope_type == scope_type,
                FeatureFlag.scope_id.is_(None)
                if scope_id is None
                else FeatureFlag.scope_id == scope_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return []
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    events = (
        await session.execute(
            select(AuditEvent)
            .where(
                AuditEvent.resource_type == "feature_flag",
                AuditEvent.resource_id == str(row.id),
            )
            .order_by(AuditEvent.occurred_at.desc())
            .limit(100)
        )
    ).scalars()
    return [
        GovernanceAuditResponse(
            action=event.action,
            actor_user_id=event.actor_user_id,
            occurred_at=event.occurred_at,
            metadata_json=event.metadata_json,
        )
        for event in events
    ]


@router.get("/master-data/categories", response_model=list[MasterDataCategoryResponse])
async def list_master_data_categories(
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[MasterDataCategoryResponse]:
    if _principal.has_platform_role():
        await set_platform_context(session, actor_user_id=_principal.user_id)
    rows = (
        await session.execute(select(MasterDataCategory).order_by(MasterDataCategory.code))
    ).scalars()
    return [MasterDataCategoryResponse.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/master-data/categories",
    response_model=MasterDataCategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_master_data_category(
    payload: MasterDataCategoryRequest,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> MasterDataCategoryResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    row = MasterDataCategory(**payload.model_dump())
    session.add(row)
    await session.flush()
    await append_audit_event(
        session,
        action="master_data.category_created",
        resource_type="master_data_category",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        metadata={"code": row.code},
    )
    return MasterDataCategoryResponse.model_validate(row, from_attributes=True)


@router.get("/master-data", response_model=list[MasterDataEntryResponse])
async def list_master_data(
    category_id: UUID | None = None,
    tenant_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[MasterDataEntryResponse]:
    if tenant_id is None:
        require_platform_access(principal)
        await set_platform_context(session, actor_user_id=principal.user_id)
        tenant_filter = None
    else:
        require_tenant_access(principal, tenant_id)
        await set_tenant_context(session, tenant_id)
        tenant_filter = tenant_id
    query = select(MasterDataEntry).where(MasterDataEntry.active.is_(True))
    if tenant_filter is None:
        query = query.where(MasterDataEntry.scope_type == "platform")
    else:
        query = query.where(
            (MasterDataEntry.scope_type == "platform")
            | (
                (MasterDataEntry.scope_type == "tenant")
                & (MasterDataEntry.scope_id == tenant_filter)
            )
        )
    if category_id is not None:
        query = query.where(MasterDataEntry.category_id == category_id)
    rows = (
        await session.execute(query.order_by(MasterDataEntry.sort_order, MasterDataEntry.code))
    ).scalars()
    return [MasterDataEntryResponse.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/master-data", response_model=MasterDataEntryResponse, status_code=status.HTTP_201_CREATED
)
async def create_master_data(
    payload: MasterDataEntryRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> MasterDataEntryResponse:
    if payload.scope_type == "platform":
        if payload.scope_id is not None:
            raise BadRequestError("Platform master data cannot include a scope identifier.")
        await _bind_scope(session, principal, scope_type="platform", scope_id=payload.scope_id)
    elif payload.scope_type == "tenant":
        if payload.scope_id is None:
            raise BadRequestError("Tenant master-data extensions require a tenant identifier.")
        await _bind_scope(session, principal, scope_type="tenant", scope_id=payload.scope_id)
    else:
        raise BadRequestError("Only platform and college scopes are supported for master data.")
    category = (
        await session.execute(
            select(MasterDataCategory).where(MasterDataCategory.id == payload.category_id)
        )
    ).scalar_one_or_none()
    if category is None:
        raise NotFoundError("Master-data category not found.")
    if payload.parent_id is not None:
        parent = (
            await session.execute(
                select(MasterDataEntry).where(
                    MasterDataEntry.id == payload.parent_id,
                    MasterDataEntry.active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if parent is None:
            raise BadRequestError("Parent entry is not visible or is inactive.")
        if parent.scope_type == "tenant" and (
            payload.scope_type != "tenant" or parent.scope_id != payload.scope_id
        ):
            raise BadRequestError("A tenant extension must belong to the same tenant scope.")
        if parent.scope_type not in {"platform", payload.scope_type}:
            raise BadRequestError("Parent entry scope is incompatible with the new entry.")
    normalized = payload.model_dump()
    normalized["code"] = payload.code.upper()
    row = MasterDataEntry(**normalized, active=True)
    session.add(row)
    await session.flush()
    if payload.scope_type == "platform":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="master_data.created",
        resource_type="master_data_entry",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=payload.scope_id if payload.scope_type == "tenant" else None,
        metadata={
            "category_id": str(row.category_id),
            "code": row.code,
            "scope_type": row.scope_type,
        },
    )
    return MasterDataEntryResponse.model_validate(row, from_attributes=True)


@router.delete("/master-data/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_master_data(
    entry_id: UUID,
    tenant_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> None:
    # Platform context is bound only after explicit platform authorization; tenant
    # admins never receive visibility into global or other tenant rows.
    if principal.has_platform_role():
        await set_platform_context(session, actor_user_id=principal.user_id)
    else:
        if tenant_id is None:
            raise ForbiddenError("Master-data administration permission required.")
        require_tenant_access(
            principal, tenant_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, tenant_id)
    row = (
        await session.execute(
            select(MasterDataEntry)
            .where(
                MasterDataEntry.id == entry_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Master-data entry not found.")
    if row.scope_type == "platform" and not principal.has_platform_role():
        raise ForbiddenError("Global master data is platform managed.")
    if (
        row.scope_type == "tenant"
        and row.scope_id is not None
        and not principal.has_tenant_role(
            row.scope_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
    ):
        raise ForbiddenError("Access denied for this tenant master-data entry.")
    row.active = False
    await session.flush()
    if row.scope_type == "platform":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="master_data.archived",
        resource_type="master_data_entry",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"category_id": str(row.category_id), "code": row.code},
    )


@router.patch("/master-data/{entry_id}", response_model=MasterDataEntryResponse)
async def update_master_data(
    entry_id: UUID,
    payload: MasterDataEntryUpdateRequest,
    tenant_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> MasterDataEntryResponse:
    if principal.has_platform_role():
        await set_platform_context(session, actor_user_id=principal.user_id)
    else:
        if tenant_id is None:
            raise ForbiddenError("Tenant scope is required to update an extension.")
        require_tenant_access(
            principal, tenant_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, tenant_id)
    row = (
        await session.execute(
            select(MasterDataEntry)
            .where(
                MasterDataEntry.id == entry_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Master-data entry not found.")
    if row.scope_type == "platform" and not principal.has_platform_role():
        raise ForbiddenError("Global master data is platform managed.")
    if (
        row.scope_type == "tenant"
        and row.scope_id != tenant_id
        and not principal.has_platform_role()
    ):
        raise ForbiddenError("Access denied for this tenant extension.")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise BadRequestError("At least one field must be supplied.")
    old_values = {name: getattr(row, name) for name in changes}
    for name, value in changes.items():
        setattr(row, name, value)
    await session.flush()
    if row.scope_type == "platform":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="master_data.updated",
        resource_type="master_data_entry",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"code": row.code, "changed_fields": sorted(changes), "previous": old_values},
    )
    return MasterDataEntryResponse.model_validate(row, from_attributes=True)


@router.post("/templates/preview", response_model=TemplatePreviewResponse)
async def preview_template(
    payload: TemplatePreviewRequest,
    _principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
) -> TemplatePreviewResponse:
    return TemplatePreviewResponse(
        rendered=render_notification_template(
            payload.template, payload.variables_schema, payload.values
        )
    )


@router.get("/templates", response_model=list[NotificationTemplateResponse])
async def list_templates(
    tenant_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[NotificationTemplateResponse]:
    if tenant_id is None:
        require_platform_access(principal)
        await set_platform_context(session, actor_user_id=principal.user_id)
        query = select(NotificationTemplate)
    else:
        require_tenant_access(
            principal, tenant_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, tenant_id)
        query = select(NotificationTemplate).where(
            (NotificationTemplate.scope_type == "platform")
            | (
                (NotificationTemplate.scope_type == "tenant")
                & (NotificationTemplate.scope_id == tenant_id)
            )
        )
    rows = (
        await session.execute(
            query.order_by(NotificationTemplate.key, NotificationTemplate.version.desc())
        )
    ).scalars()
    return [NotificationTemplateResponse.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/templates", response_model=NotificationTemplateResponse, status_code=status.HTTP_201_CREATED
)
async def create_template_version(
    payload: NotificationTemplateWriteRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> NotificationTemplateResponse:
    if payload.scope_type == "platform":
        require_platform_access(principal)
        if payload.scope_id is not None:
            raise BadRequestError("Platform scope cannot include an identifier.")
        await set_platform_context(session, actor_user_id=principal.user_id)
    else:
        if payload.scope_id is None:
            raise BadRequestError("Tenant scope requires an identifier.")
        require_tenant_access(
            principal, payload.scope_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, payload.scope_id)
    if payload.channel == "email" and not payload.subject:
        raise BadRequestError("Email templates require a subject.")
    # Schema shape must be explicit and values are validated again at render time.
    if payload.variables_schema.get("type") != "object" or not isinstance(
        payload.variables_schema.get("properties", {}), dict
    ):
        raise BadRequestError("Template variable schema must be an object schema.")
    if payload.variables_schema.get("additionalProperties") is not False or not isinstance(
        payload.variables_schema.get("required", []), list
    ):
        raise BadRequestError("Template variables must use a closed object schema.")
    definition = payload.variables_schema
    validate_template_structure(payload.subject or "", definition)
    validate_template_structure(payload.body, definition)
    latest = (
        await session.execute(
            select(NotificationTemplate)
            .where(
                NotificationTemplate.key == payload.key,
                NotificationTemplate.channel == payload.channel,
                NotificationTemplate.locale == payload.locale,
                NotificationTemplate.scope_type == payload.scope_type,
                NotificationTemplate.scope_id.is_(None)
                if payload.scope_id is None
                else NotificationTemplate.scope_id == payload.scope_id,
            )
            .order_by(NotificationTemplate.version.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    row = NotificationTemplate(
        **payload.model_dump(), version=(latest.version + 1 if latest else 1), active=False
    )
    session.add(row)
    await session.flush()
    if payload.scope_type == "platform":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="notification_template.version_created",
        resource_type="notification_template",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=payload.scope_id if payload.scope_type == "tenant" else None,
        metadata={"key": row.key, "channel": row.channel, "version": row.version},
    )
    return NotificationTemplateResponse.model_validate(row, from_attributes=True)


@router.post("/templates/{template_id}/activate", response_model=NotificationTemplateResponse)
async def activate_template(
    template_id: UUID,
    tenant_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> NotificationTemplateResponse:
    if principal.has_platform_role():
        await set_platform_context(session, actor_user_id=principal.user_id)
    elif tenant_id is not None:
        require_tenant_access(
            principal, tenant_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, tenant_id)
    else:
        raise ForbiddenError("A tenant scope is required to activate this template.")
    template = (
        await session.execute(
            select(NotificationTemplate)
            .where(NotificationTemplate.id == template_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if template is None:
        raise NotFoundError("Notification template not found.")
    if template.scope_type == "platform":
        require_platform_access(principal)
        await set_platform_context(session, actor_user_id=principal.user_id)
        await set_platform_context(session, actor_user_id=principal.user_id)
    elif template.scope_type == "tenant":
        if template.scope_id is None:
            raise BadRequestError("Stored tenant template is missing its scope identifier.")
        require_tenant_access(
            principal, template.scope_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, template.scope_id)
    else:
        raise BadRequestError("Unsupported template scope.")
    siblings = (
        await session.execute(
            select(NotificationTemplate)
            .where(
                NotificationTemplate.key == template.key,
                NotificationTemplate.channel == template.channel,
                NotificationTemplate.locale == template.locale,
                NotificationTemplate.scope_type == template.scope_type,
                NotificationTemplate.scope_id.is_(None)
                if template.scope_id is None
                else NotificationTemplate.scope_id == template.scope_id,
            )
            .with_for_update()
        )
    ).scalars()
    for sibling in siblings:
        sibling.active = sibling.id == template_id
    await session.flush()
    if template.scope_type == "platform":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="notification_template.activated",
        resource_type="notification_template",
        resource_id=str(template.id),
        actor_user_id=principal.user_id,
        tenant_id=template.scope_id if template.scope_type == "tenant" else None,
        metadata={"key": template.key, "version": template.version},
    )
    return NotificationTemplateResponse.model_validate(template, from_attributes=True)


@router.get("/integrations", response_model=list[IntegrationStatusResponse])
async def list_integrations(
    _principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[IntegrationStatusResponse]:
    await set_platform_context(session)
    await session.execute(
        select(IntegrationRegistry.id).where(IntegrationRegistry.key == "database")
    )
    database_entry = (
        await session.execute(
            select(IntegrationRegistry).where(IntegrationRegistry.key == "database")
        )
    ).scalar_one_or_none()
    if database_entry is not None:
        # This handler executed a successful DB query; report only that observed fact.
        database_entry.health_status = "healthy"
        database_entry.last_success_at = datetime.now(UTC)
        database_entry.safe_error_summary = None
        await session.flush()
    rows = (
        await session.execute(select(IntegrationRegistry).order_by(IntegrationRegistry.key))
    ).scalars()
    return [IntegrationStatusResponse.model_validate(row, from_attributes=True) for row in rows]


@router.get("/policies/definitions", response_model=list[PolicyDefinitionResponse])
async def list_policy_definitions(
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[PolicyDefinitionResponse]:
    if _principal.has_platform_role():
        await set_platform_context(session, actor_user_id=_principal.user_id)
    rows = (
        await session.execute(select(PolicyDefinition).order_by(PolicyDefinition.key))
    ).scalars()
    return [PolicyDefinitionResponse.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/policies/definitions",
    response_model=PolicyDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_policy_definition(
    payload: PolicyDefinitionRequest,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyDefinitionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    if payload.definition_schema.get("type") != "object":
        raise BadRequestError("Policy schema must declare an object root.")
    row = PolicyDefinition(
        key=payload.key,
        category=payload.category,
        description=payload.description,
        schema_json=payload.definition_schema,
    )
    session.add(row)
    await session.flush()
    await append_audit_event(
        session,
        action="policy.definition_created",
        resource_type="policy_definition",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        metadata={"key": row.key, "category": row.category},
    )
    return PolicyDefinitionResponse.model_validate(row, from_attributes=True)


@router.post(
    "/policies/{key}/versions",
    response_model=PolicyVersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_policy_version(
    key: str,
    payload: PolicyVersionCreateRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    university_id, tenant_id, _ = await _bind_scope(
        session, principal, scope_type=payload.scope_type, scope_id=payload.scope_id
    )
    if (
        payload.expires_at
        and payload.effective_from
        and payload.expires_at <= payload.effective_from
    ):
        raise BadRequestError("Policy expiry must be after its effective date.")
    definition = (
        await session.execute(select(PolicyDefinition).where(PolicyDefinition.key == key))
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Policy definition not found.")
    _validate_schema(payload.value, definition.schema_json, key)
    if payload.scope_type == "tenant" and tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif payload.scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    previous = (
        await session.execute(
            select(PolicyVersion)
            .where(
                PolicyVersion.definition_id == definition.id,
                PolicyVersion.scope_type == payload.scope_type,
                PolicyVersion.scope_id.is_(None)
                if payload.scope_id is None
                else PolicyVersion.scope_id == payload.scope_id,
            )
            .order_by(PolicyVersion.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    row = PolicyVersion(
        definition_id=definition.id,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        version=(previous.version + 1 if previous else 1),
        value_json=payload.value,
        status="draft",
        effective_from=payload.effective_from,
        expires_at=payload.expires_at,
        created_by_user_id=principal.user_id,
        change_reason=payload.reason,
    )
    session.add(row)
    await session.flush()
    if payload.scope_type == "tenant" and tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif payload.scope_type == "university" and university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    elif tenant_id is None:
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="policy.version_created",
        resource_type="policy_version",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=tenant_id,
        metadata={"key": key, "scope_type": row.scope_type, "version": row.version},
    )
    return PolicyVersionResponse.model_validate(row, from_attributes=True)


@router.get("/policies/{key}/effective", response_model=PolicyVersionResponse)
async def get_effective_policy(
    key: str,
    scope_type: str = Query(
        default="platform", pattern="^(platform|university|tenant|department)$"
    ),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    university_id, tenant_id, department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    definition = (
        await session.execute(select(PolicyDefinition).where(PolicyDefinition.key == key))
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Policy definition not found.")
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    now = datetime.now(UTC)
    for kind, object_id in (
        ("department", department_id),
        ("tenant", tenant_id),
        ("university", university_id),
        ("platform", None),
    ):
        if object_id is None and kind != "platform":
            continue
        policy = (
            await session.execute(
                select(PolicyVersion)
                .where(
                    PolicyVersion.definition_id == definition.id,
                    PolicyVersion.scope_type == kind,
                    PolicyVersion.scope_id.is_(None)
                    if object_id is None
                    else PolicyVersion.scope_id == object_id,
                    PolicyVersion.status == "active",
                    (PolicyVersion.effective_from.is_(None))
                    | (PolicyVersion.effective_from <= now),
                    (PolicyVersion.expires_at.is_(None)) | (PolicyVersion.expires_at > now),
                )
                .order_by(PolicyVersion.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if policy is not None:
            return PolicyVersionResponse.model_validate(policy, from_attributes=True)
    raise NotFoundError("No active policy version is configured for this scope.")


@router.get("/policies/{key}/history", response_model=list[PolicyVersionResponse])
async def policy_history(
    key: str,
    scope_type: str = Query(pattern="^(platform|university|tenant|department)$"),
    scope_id: UUID | None = None,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[PolicyVersionResponse]:
    university_id, tenant_id, _department_id = await _bind_scope(
        session, principal, scope_type=scope_type, scope_id=scope_id
    )
    definition = (
        await session.execute(select(PolicyDefinition).where(PolicyDefinition.key == key))
    ).scalar_one_or_none()
    if definition is None:
        raise NotFoundError("Policy definition not found.")
    if tenant_id is not None:
        await set_tenant_context(session, tenant_id)
    elif university_id is not None:
        await set_university_context(session, university_id, actor_user_id=principal.user_id)
    rows = (
        await session.execute(
            select(PolicyVersion)
            .where(
                PolicyVersion.definition_id == definition.id,
                PolicyVersion.scope_type == scope_type,
                PolicyVersion.scope_id.is_(None)
                if scope_id is None
                else PolicyVersion.scope_id == scope_id,
            )
            .order_by(PolicyVersion.version.desc())
            .limit(100)
        )
    ).scalars()
    return [PolicyVersionResponse.model_validate(row, from_attributes=True) for row in rows]


@router.post("/policies/versions/{version_id}/submit", response_model=PolicyVersionResponse)
async def submit_policy_version(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    # Authorization is checked against the loaded row; app/database access uses the grant.
    await set_platform_context(session, actor_user_id=principal.user_id)
    row = (
        await session.execute(
            select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Policy version not found.")
    if row.scope_type == "platform":
        require_platform_access(principal)
    elif row.scope_type == "tenant":
        if row.scope_id is None:
            raise BadRequestError("Tenant policy is missing its scope identifier.")
        require_tenant_access(
            principal, row.scope_id, allowed_roles=frozenset({RoleCode.COLLEGE_ADMIN})
        )
        await set_tenant_context(session, row.scope_id)
    else:
        raise ForbiddenError("Only platform or college administrators may submit this policy.")
    if row.status != "draft":
        raise ConflictError("Only draft policy versions can be submitted.")
    row.status = "pending_approval"
    await session.flush()
    if row.scope_type != "tenant":
        await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="policy.submitted",
        resource_type="policy_version",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"version": row.version},
    )
    return PolicyVersionResponse.model_validate(row, from_attributes=True)


@router.post("/policies/versions/{version_id}/approve", response_model=PolicyVersionResponse)
async def approve_policy_version(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    row = (
        await session.execute(
            select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Policy version not found.")
    if row.status != "pending_approval":
        raise ConflictError("Only submitted policy versions can be approved.")
    if row.scope_type == "tenant" and row.scope_id is not None:
        await set_tenant_context(session, row.scope_id)
    row.status, row.approved_by_user_id = "approved", principal.user_id
    await session.flush()
    await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="policy.approved",
        resource_type="policy_version",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"version": row.version},
    )
    return PolicyVersionResponse.model_validate(row, from_attributes=True)


@router.post("/policies/versions/{version_id}/reject", response_model=PolicyVersionResponse)
async def reject_policy_version(
    version_id: UUID,
    reason: str = Query(min_length=3, max_length=1000),
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    row = (
        await session.execute(
            select(PolicyVersion)
            .where(
                PolicyVersion.id == version_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Policy version not found.")
    if row.status != "pending_approval":
        raise ConflictError("Only submitted policy versions can be rejected.")
    if row.scope_type == "tenant" and row.scope_id is not None:
        await set_tenant_context(session, row.scope_id)
    row.status = "rejected"
    row.review_reason = reason
    await session.flush()
    await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="policy.rejected",
        resource_type="policy_version",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"version": row.version, "reason": reason},
    )
    return PolicyVersionResponse.model_validate(row, from_attributes=True)


@router.post("/policies/versions/{version_id}/activate", response_model=PolicyVersionResponse)
async def activate_policy_version(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> PolicyVersionResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    row = (
        await session.execute(
            select(PolicyVersion).where(PolicyVersion.id == version_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Policy version not found.")
    if row.status != "approved":
        raise ConflictError("Only approved policy versions can be activated.")
    if row.scope_type == "tenant" and row.scope_id is not None:
        await set_tenant_context(session, row.scope_id)
    if row.effective_from and row.effective_from > datetime.now(UTC):
        raise BadRequestError("Policy version cannot activate before its effective date.")
    previous = (
        await session.execute(
            select(PolicyVersion)
            .where(
                PolicyVersion.definition_id == row.definition_id,
                PolicyVersion.scope_type == row.scope_type,
                PolicyVersion.scope_id.is_(None)
                if row.scope_id is None
                else PolicyVersion.scope_id == row.scope_id,
                PolicyVersion.status == "active",
            )
            .with_for_update()
        )
    ).scalars()
    for old in previous:
        old.status = "retired"
    row.status = "active"
    await session.flush()
    await set_platform_context(session, actor_user_id=principal.user_id)
    await append_audit_event(
        session,
        action="policy.activated",
        resource_type="policy_version",
        resource_id=str(row.id),
        actor_user_id=principal.user_id,
        tenant_id=row.scope_id if row.scope_type == "tenant" else None,
        metadata={"version": row.version},
    )
    return PolicyVersionResponse.model_validate(row, from_attributes=True)


@router.get("/operations/maintenance", response_model=list[MaintenanceJobStatusResponse])
async def maintenance_status(
    _principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[MaintenanceJobStatusResponse]:
    await set_platform_context(session)
    jobs = (await session.execute(select(MaintenanceJob).order_by(MaintenanceJob.key))).scalars()
    output = []
    for job in jobs:
        latest = (
            await session.execute(
                select(MaintenanceJobRun)
                .where(MaintenanceJobRun.job_id == job.id)
                .order_by(MaintenanceJobRun.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        output.append(
            MaintenanceJobStatusResponse(
                key=job.key,
                enabled=job.enabled,
                max_attempts=job.max_attempts,
                latest_run=MaintenanceRunResponse.model_validate(latest, from_attributes=True)
                if latest
                else None,
            )
        )
    return output


@router.post("/operations/maintenance/run", response_model=list[dict[str, object]])
async def run_maintenance(
    principal: AuthenticatedPrincipal = Depends(_platform),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[dict[str, object]]:
    require_platform_access(principal)
    if session.bind is None:
        raise BadRequestError("Maintenance database is unavailable.")
    from sqlalchemy.ext.asyncio import async_sessionmaker

    runner = MaintenanceRunner(async_sessionmaker(session.bind, expire_on_commit=False))
    results = await runner.run_once()
    return [
        {"key": result.key, "status": result.status, "records_affected": result.records_affected}
        for result in results
    ]
