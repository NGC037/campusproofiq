"""Strict Pydantic v2 request/response DTOs for authentication endpoints."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivateAccountRequest(_StrictRequest):
    token: str = Field(min_length=16, max_length=256)
    password: str = Field(min_length=1, max_length=256)


class LoginRequest(_StrictRequest):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
            raise ValueError("Invalid email address format.")
        return cleaned


class ForgotPasswordRequest(_StrictRequest):
    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
            raise ValueError("Invalid email address format.")
        return cleaned


class ResetPasswordRequest(_StrictRequest):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(_StrictRequest):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class RoleGrantResponse(BaseModel):
    role_code: str
    scope_type: str
    university_id: UUID | None = None
    tenant_id: UUID | None = None
    department_id: UUID | None = None
    company_ref_id: UUID | None = None
    membership_active: bool


class UserResponse(BaseModel):
    """Safe public user summary — never exposes password hashes or internals."""

    id: UUID
    email: str
    full_name: str
    account_status: str


class MeResponse(BaseModel):
    user: UserResponse
    session_id: UUID
    roles: list[RoleGrantResponse]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: UserResponse


class SessionItemResponse(BaseModel):
    id: UUID
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    is_current: bool


class MessageResponse(BaseModel):
    message: str
