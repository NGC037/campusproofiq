"""Strict Pydantic v2 schemas for institutional provisioning & ops outbox APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.models.enums import RoleCode


class _StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Departments ---
class DepartmentCreateRequest(_StrictRequest):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=64)


class DepartmentUpdateRequest(_StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=64)
    status: Literal["active", "inactive", "archived"] | None = None


class DepartmentResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    code: str
    status: str
    created_at: datetime
    updated_at: datetime


# --- Institutional Users ---
class ProvisionUserRequest(_StrictRequest):
    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=320)
    role_code: RoleCode
    department_code: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    institutional_identifier: str | None = Field(default=None, max_length=100)
    graduation_year: int | None = Field(default=None, ge=1990, le=2100)


class UpdateInstitutionalUserRequest(_StrictRequest):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    department_code: str | None = Field(default=None, max_length=64)
    graduation_year: int | None = Field(default=None, ge=1990, le=2100)


class InstitutionalUserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str
    phone: str | None = None
    account_status: str
    membership_id: UUID
    membership_status: str
    institutional_identifier: str | None = None
    department_code: str | None = None
    department_name: str | None = None
    roles: list[str]
    student_type: str | None = None
    graduation_year: int | None = None
    created_at: datetime


class ProvisionUserResponse(BaseModel):
    user: InstitutionalUserResponse
    delivery_status: Literal["queued", "unconfigured"]


class InstitutionalUserListResponse(BaseModel):
    items: list[InstitutionalUserResponse]
    total: int
    limit: int
    offset: int


class ResendActivationResponse(BaseModel):
    message: str
    delivery_status: Literal["queued", "unconfigured"]


# --- Bulk Imports ---
class ConfirmImportRequest(_StrictRequest):
    batch_id: UUID


class ImportRowResponse(BaseModel):
    row_number: int
    status: str
    email_normalized: str | None = None
    full_name: str | None = None
    department_code: str | None = None
    role_code: str | None = None
    account_type: str | None = None
    validation_errors: list[str]
    execution_error: str | None = None
    created_user_id: UUID | None = None


class ImportBatchSummaryResponse(BaseModel):
    id: UUID
    source_filename: str
    file_format: str
    import_mode: str
    status: str
    total_rows: int
    valid_rows: int
    invalid_rows: int
    created_rows: int
    failed_rows: int
    expires_at: datetime
    confirmed_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class ImportBatchDetailResponse(ImportBatchSummaryResponse):
    rows: list[ImportRowResponse]


# --- Platform Ops Outbox ---
class OutboxStatusResponse(BaseModel):
    counts: dict[str, int]


class DeadLetterEventResponse(BaseModel):
    id: UUID
    event_type: str
    tenant_id: UUID | None = None
    aggregate_type: str
    aggregate_id: str
    attempt_count: int
    max_attempts: int
    last_error: str | None = None
    updated_at: datetime
