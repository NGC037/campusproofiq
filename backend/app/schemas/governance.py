"""Public API contracts for platform governance resources."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class ConfigurationDefinitionResponse(BaseModel):
    key: str
    data_type: str
    description: str
    allowed_scopes: list[str]
    default_value: Any
    validation_schema: dict[str, Any]
    tenant_overrides_allowed: bool
    sensitive: bool
    approval_required: bool
    restart_required: bool
    deprecated: bool


class ConfigurationDefinitionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=160, pattern=r"^[a-z0-9_.-]+$")
    data_type: Literal["string", "integer", "number", "boolean", "object", "array"]
    description: str = Field(min_length=1, max_length=2000)
    allowed_scopes: list[Literal["platform", "university", "tenant", "department"]] = Field(
        min_length=1
    )
    default_value: Any
    validation_schema: dict[str, Any] = Field(default_factory=dict)
    tenant_overrides_allowed: bool = False
    sensitive: bool = False
    approval_required: bool = False
    restart_required: bool = False
    deprecated: bool = False


class EffectiveConfigurationResponse(BaseModel):
    key: str
    value: Any
    source_scope: str
    version: int | None


class ConfigurationWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_type: Literal["platform", "university", "tenant", "department"]
    scope_id: UUID | None = None
    value: Any
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=1000)


class ConfigurationValueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Any


class ConfigurationVersionResponse(BaseModel):
    id: UUID
    configuration_value_id: UUID
    version: int
    value: Any
    changed_by_user_id: UUID | None
    change_reason: str
    created_at: datetime


class ConfigurationChangeRequestResponse(BaseModel):
    id: UUID
    definition_id: UUID
    scope_type: str
    scope_id: UUID | None
    proposed_value: Any
    expected_version: int
    status: str
    requested_by_user_id: UUID
    reviewed_by_user_id: UUID | None
    reason: str
    review_reason: str | None


class ConfigurationCompareResponse(BaseModel):
    key: str
    left_version: int
    right_version: int
    identical: bool
    left_value: Any
    right_value: Any


class FeatureFlagResponse(BaseModel):
    key: str
    scope_type: str
    scope_id: UUID | None
    enabled: bool
    kill_switch: bool
    starts_at: datetime | None
    ends_at: datetime | None
    environments: list[str]
    dependencies: list[str]
    version: int


class FeatureFlagWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_type: Literal["platform", "university", "tenant", "department"]
    scope_id: UUID | None = None
    enabled: bool
    kill_switch: bool = False
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    environments: list[str] = Field(default_factory=list, max_length=4)
    dependencies: list[str] = Field(default_factory=list, max_length=20)
    expected_version: int = Field(ge=0)


class FeatureFlagEvaluationResponse(BaseModel):
    key: str
    enabled: bool
    environment: str


class MasterDataCategoryResponse(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None


class MasterDataCategoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class MasterDataEntryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category_id: UUID
    scope_type: Literal["platform", "tenant"]
    scope_id: UUID | None = None
    code: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    display_name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    parent_id: UUID | None = None
    sort_order: int = Field(default=0, ge=0)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class MasterDataEntryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = Field(default=None, ge=0)
    metadata_json: dict[str, Any] | None = None


class GovernanceAuditResponse(BaseModel):
    action: str
    actor_user_id: UUID | None
    occurred_at: datetime
    metadata_json: dict[str, Any]


class MasterDataEntryResponse(BaseModel):
    id: UUID
    category_id: UUID
    parent_id: UUID | None
    scope_type: str
    scope_id: UUID | None
    code: str
    display_name: str
    description: str | None
    active: bool
    sort_order: int
    metadata_json: dict[str, Any]


class IntegrationStatusResponse(BaseModel):
    key: str
    provider: str | None
    category: str
    configuration_status: str
    health_status: str
    environment: str
    tenant_id: UUID | None
    required_fields: list[str]
    capabilities: dict[str, Any]
    last_success_at: datetime | None
    last_failure_at: datetime | None
    safe_error_summary: str | None


class TemplatePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: str = Field(min_length=1, max_length=20000)
    variables_schema: dict[str, Any]
    values: dict[str, Any]


class TemplatePreviewResponse(BaseModel):
    rendered: str


class NotificationTemplateWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=160, pattern=r"^[a-z0-9_.-]+$")
    channel: Literal["email", "in_app", "push"]
    locale: str = Field(min_length=2, max_length=20)
    scope_type: Literal["platform", "tenant"]
    scope_id: UUID | None = None
    subject: str | None = Field(default=None, max_length=500)
    body: str = Field(min_length=1, max_length=20000)
    variables_schema: dict[str, Any]


class NotificationTemplateResponse(BaseModel):
    id: UUID
    key: str
    channel: str
    locale: str
    scope_type: str
    scope_id: UUID | None
    subject: str | None
    body: str
    variables_schema: dict[str, Any]
    version: int
    active: bool


class PolicyVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_type: Literal["platform", "university", "tenant", "department"]
    scope_id: UUID | None = None
    value: dict[str, Any]
    reason: str = Field(min_length=3, max_length=1000)
    effective_from: datetime | None = None
    expires_at: datetime | None = None


class PolicyDefinitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=160, pattern=r"^[a-z0-9_.-]+$")
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    definition_schema: dict[str, Any] = Field(
        validation_alias=AliasChoices("definition_schema", "schema_json")
    )


class PolicyDefinitionResponse(BaseModel):
    id: UUID
    key: str
    category: str
    description: str
    definition_schema: dict[str, Any] = Field(
        validation_alias=AliasChoices("definition_schema", "schema_json")
    )


class PolicyVersionResponse(BaseModel):
    id: UUID
    definition_id: UUID
    scope_type: str
    scope_id: UUID | None
    version: int
    value: dict[str, Any] = Field(validation_alias=AliasChoices("value", "value_json"))
    status: str
    effective_from: datetime | None
    expires_at: datetime | None
    created_by_user_id: UUID | None
    approved_by_user_id: UUID | None
    change_reason: str
    review_reason: str | None = None


class MaintenanceRunResponse(BaseModel):
    id: UUID
    job_id: UUID
    status: str
    attempt: int
    started_at: datetime
    finished_at: datetime | None
    records_affected: int
    safe_error_summary: str | None


class MaintenanceJobStatusResponse(BaseModel):
    key: str
    enabled: bool
    max_attempts: int
    latest_run: MaintenanceRunResponse | None
