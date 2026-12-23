"""Institutional administration, provisioning, bulk import, and department APIs.

Strictly enforces DEC-023: College Admin owns institutional account lifecycle
and top-level institutional role assignments. T&P Officer and other roles are
denied access to account provisioning, lifecycle changes, and bulk imports.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_principal
from app.core.errors import ForbiddenError
from app.db.models.enums import RoleCode, RoleScopeType
from app.db.models.hierarchy import Department
from app.db.models.provisioning import InstitutionalImportBatch, InstitutionalImportRow
from app.db.session import get_db_session
from app.db.tenant_context import set_tenant_context
from app.schemas.auth import MessageResponse
from app.schemas.institution import (
    ConfirmImportRequest,
    DepartmentCreateRequest,
    DepartmentResponse,
    DepartmentUpdateRequest,
    ImportBatchDetailResponse,
    ImportBatchSummaryResponse,
    ImportRowResponse,
    InstitutionalUserListResponse,
    InstitutionalUserResponse,
    ProvisionUserRequest,
    ProvisionUserResponse,
    ResendActivationResponse,
    UpdateInstitutionalUserRequest,
)
from app.services.authorization import AuthenticatedPrincipal, require_tenant_access
from app.services.institution_service import (
    InstitutionalUserDetail,
    InstitutionService,
    ProvisionUserInput,
)

router = APIRouter(prefix="/institution", tags=["Institution Administration"])

_COLLEGE_ADMIN_ROLES = frozenset({RoleCode.COLLEGE_ADMIN})


def get_institution_service(request: Request) -> InstitutionService:
    service: InstitutionService = request.app.state.institution_service
    return service


async def resolve_college_admin_tenant(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),  # noqa: B008
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> tuple[AuthenticatedPrincipal, UUID]:
    """Derive and verify the caller's authorized College Admin tenant ID."""
    if x_tenant_id is not None and x_tenant_id.strip():
        try:
            requested = UUID(x_tenant_id.strip())
        except ValueError as exc:
            raise ForbiddenError("Invalid institutional tenant header.") from exc
        require_tenant_access(principal, requested, allowed_roles=_COLLEGE_ADMIN_ROLES)
        await set_tenant_context(session, requested)
        return principal, requested

    eligible = sorted(
        {
            g.tenant_id
            for g in principal.grants
            if g.membership_active
            and g.role_code == RoleCode.COLLEGE_ADMIN
            and g.scope_type == RoleScopeType.TENANT
            and g.tenant_id is not None
        },
        key=str,
    )
    if len(eligible) == 1:
        tenant_id = eligible[0]
        await set_tenant_context(session, tenant_id)
        return principal, tenant_id
    if len(eligible) > 1:
        raise ForbiddenError(
            "Multiple college tenants available; specify the target 'X-Tenant-ID' header."
        )
    raise ForbiddenError("College Admin authorization required.")


def _map_dept(d: Department) -> DepartmentResponse:
    return DepartmentResponse(
        id=d.id,
        tenant_id=d.tenant_id,
        name=d.name,
        code=d.code,
        status=d.status,
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


def _map_user_detail(detail: InstitutionalUserDetail) -> InstitutionalUserResponse:
    return InstitutionalUserResponse(
        id=detail.user.id,
        email=detail.user.email,
        full_name=detail.user.full_name,
        phone=detail.user.phone,
        account_status=detail.user.account_status,
        membership_id=detail.membership.id,
        membership_status=detail.membership.status,
        institutional_identifier=detail.membership.institutional_identifier,
        department_code=detail.department_code,
        department_name=detail.department_name,
        roles=list(detail.roles),
        student_type=(
            detail.student_profile.student_type if detail.student_profile is not None else None
        ),
        graduation_year=(
            detail.student_profile.graduation_year if detail.student_profile is not None else None
        ),
        created_at=detail.user.created_at,
    )


def _map_batch_summary(batch: InstitutionalImportBatch) -> ImportBatchSummaryResponse:
    return ImportBatchSummaryResponse(
        id=batch.id,
        source_filename=batch.source_filename,
        file_format=batch.file_format,
        import_mode=batch.import_mode,
        status=batch.status,
        total_rows=batch.total_rows,
        valid_rows=batch.valid_rows,
        invalid_rows=batch.invalid_rows,
        created_rows=batch.created_rows,
        failed_rows=batch.failed_rows,
        expires_at=batch.expires_at,
        confirmed_at=batch.confirmed_at,
        completed_at=batch.completed_at,
        created_at=batch.created_at,
    )


def _map_batch_detail(
    batch: InstitutionalImportBatch,
    rows: list[InstitutionalImportRow],
) -> ImportBatchDetailResponse:
    base = _map_batch_summary(batch)
    return ImportBatchDetailResponse(
        **base.model_dump(),
        rows=[
            ImportRowResponse(
                row_number=r.row_number,
                status=r.status,
                email_normalized=r.email_normalized,
                full_name=r.full_name,
                department_code=r.department_code,
                role_code=r.role_code,
                account_type=r.account_type,
                validation_errors=list(r.validation_errors_json or []),
                execution_error=r.execution_error,
                created_user_id=r.created_user_id,
            )
            for r in rows
        ],
    )


# ------------------------------------------------------------------
# Institutional Users
# ------------------------------------------------------------------
@router.post("/users", response_model=ProvisionUserResponse, status_code=status.HTTP_201_CREATED)
async def create_institutional_user(
    payload: ProvisionUserRequest,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> ProvisionUserResponse:
    principal, tenant_id = ctx
    result = await service.provision_user(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        data=ProvisionUserInput(
            full_name=payload.full_name,
            email=payload.email,
            role_code=payload.role_code,
            department_code=payload.department_code,
            phone=payload.phone,
            institutional_identifier=payload.institutional_identifier,
            graduation_year=payload.graduation_year,
        ),
    )
    detail = await service.get_user_detail(
        session, tenant_id=tenant_id, target_user_id=result.user.id
    )
    return ProvisionUserResponse(
        user=_map_user_detail(detail),
        delivery_status=result.delivery_status,
    )


@router.get("/users", response_model=InstitutionalUserListResponse, status_code=status.HTTP_200_OK)
async def list_institutional_users(
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    department_code: str | None = Query(default=None, max_length=64),
    role_code: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> InstitutionalUserListResponse:
    _, tenant_id = ctx
    items, total = await service.list_users(
        session,
        tenant_id=tenant_id,
        search=search,
        status_filter=status_filter,
        department_code=department_code,
        role_code=role_code,
        limit=limit,
        offset=offset,
    )
    return InstitutionalUserListResponse(
        items=[_map_user_detail(d) for d in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/users/{user_id}", response_model=InstitutionalUserResponse, status_code=status.HTTP_200_OK
)
async def get_institutional_user(
    user_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> InstitutionalUserResponse:
    _, tenant_id = ctx
    detail = await service.get_user_detail(session, tenant_id=tenant_id, target_user_id=user_id)
    return _map_user_detail(detail)


@router.patch(
    "/users/{user_id}", response_model=InstitutionalUserResponse, status_code=status.HTTP_200_OK
)
async def update_institutional_user(
    user_id: UUID,
    payload: UpdateInstitutionalUserRequest,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> InstitutionalUserResponse:
    principal, tenant_id = ctx
    detail = await service.update_user(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        target_user_id=user_id,
        full_name=payload.full_name,
        phone=payload.phone,
        department_code=payload.department_code,
        graduation_year=payload.graduation_year,
    )
    return _map_user_detail(detail)


@router.post(
    "/users/{user_id}/suspend", response_model=MessageResponse, status_code=status.HTTP_200_OK
)
async def suspend_institutional_user(
    user_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> MessageResponse:
    principal, tenant_id = ctx
    await service.set_account_status(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        target_user_id=user_id,
        target_status="suspended",
    )
    return MessageResponse(message="Account suspended and active sessions revoked.")


@router.post(
    "/users/{user_id}/reactivate", response_model=MessageResponse, status_code=status.HTTP_200_OK
)
async def reactivate_institutional_user(
    user_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> MessageResponse:
    principal, tenant_id = ctx
    await service.set_account_status(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        target_user_id=user_id,
        target_status="active",
    )
    return MessageResponse(message="Account reactivated.")


@router.post(
    "/users/{user_id}/deactivate", response_model=MessageResponse, status_code=status.HTTP_200_OK
)
async def deactivate_institutional_user(
    user_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> MessageResponse:
    principal, tenant_id = ctx
    await service.set_account_status(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        target_user_id=user_id,
        target_status="deactivated",
    )
    return MessageResponse(message="Account deactivated and active sessions revoked.")


@router.post(
    "/users/{user_id}/resend-activation",
    response_model=ResendActivationResponse,
    status_code=status.HTTP_200_OK,
)
async def resend_user_activation(
    user_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> ResendActivationResponse:
    principal, tenant_id = ctx
    delivery_status = await service.resend_activation(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        target_user_id=user_id,
    )
    return ResendActivationResponse(
        message="Activation link reissued. Previous unused tokens were invalidated.",
        delivery_status=delivery_status,
    )


# ------------------------------------------------------------------
# Bulk Imports
# ------------------------------------------------------------------
@router.post(
    "/imports/preview",
    response_model=ImportBatchDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def preview_bulk_import(
    file: UploadFile = File(...),  # noqa: B008
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> ImportBatchDetailResponse:
    principal, tenant_id = ctx
    content = await file.read()
    batch = await service.preview_import(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        filename=file.filename,
        content=content,
        idempotency_key=idempotency_key,
    )
    batch_db, rows = await service.get_import_batch_with_rows(
        session, tenant_id=tenant_id, batch_id=batch.id
    )
    return _map_batch_detail(batch_db, rows)


@router.post(
    "/imports/confirm",
    response_model=ImportBatchDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def confirm_bulk_import(
    payload: ConfirmImportRequest,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> ImportBatchDetailResponse:
    principal, tenant_id = ctx
    batch = await service.confirm_import(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        batch_id=payload.batch_id,
    )
    batch_db, rows = await service.get_import_batch_with_rows(
        session, tenant_id=tenant_id, batch_id=batch.id
    )
    return _map_batch_detail(batch_db, rows)


@router.get(
    "/imports", response_model=list[ImportBatchSummaryResponse], status_code=status.HTTP_200_OK
)
async def list_bulk_imports(
    limit: int = Query(default=50, ge=1, le=100),
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> list[ImportBatchSummaryResponse]:
    _, tenant_id = ctx
    batches = await service.list_import_batches(session, tenant_id=tenant_id, limit=limit)
    return [_map_batch_summary(b) for b in batches]


@router.get(
    "/imports/{batch_id}",
    response_model=ImportBatchDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_bulk_import(
    batch_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> ImportBatchDetailResponse:
    _, tenant_id = ctx
    batch, rows = await service.get_import_batch_with_rows(
        session, tenant_id=tenant_id, batch_id=batch_id
    )
    return _map_batch_detail(batch, rows)


# ------------------------------------------------------------------
# Departments
# ------------------------------------------------------------------
@router.post(
    "/departments", response_model=DepartmentResponse, status_code=status.HTTP_201_CREATED
)
async def create_department(
    payload: DepartmentCreateRequest,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> DepartmentResponse:
    principal, tenant_id = ctx
    dept = await service.create_department(
        session,
        tenant_id=tenant_id,
        actor_user_id=principal.user_id,
        name=payload.name,
        code=payload.code,
    )
    return _map_dept(dept)


@router.get("/departments", response_model=list[DepartmentResponse], status_code=status.HTTP_200_OK)
async def list_departments(
    include_archived: bool = Query(default=False),
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> list[DepartmentResponse]:
    _, tenant_id = ctx
    depts = await service.list_departments(
        session, tenant_id=tenant_id, include_archived=include_archived
    )
    return [_map_dept(d) for d in depts]


@router.get(
    "/departments/{department_id}",
    response_model=DepartmentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_department(
    department_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> DepartmentResponse:
    _, tenant_id = ctx
    dept = await service.get_department(
        session, tenant_id=tenant_id, department_id=department_id
    )
    return _map_dept(dept)


@router.patch(
    "/departments/{department_id}",
    response_model=DepartmentResponse,
    status_code=status.HTTP_200_OK,
)
async def update_department(
    department_id: UUID,
    payload: DepartmentUpdateRequest,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> DepartmentResponse:
    principal, tenant_id = ctx
    dept = await service.update_department(
        session,
        tenant_id=tenant_id,
        department_id=department_id,
        actor_user_id=principal.user_id,
        name=payload.name,
        code=payload.code,
        status=payload.status,
    )
    return _map_dept(dept)


@router.post(
    "/departments/{department_id}/archive",
    response_model=DepartmentResponse,
    status_code=status.HTTP_200_OK,
)
async def archive_department(
    department_id: UUID,
    ctx: tuple[AuthenticatedPrincipal, UUID] = Depends(resolve_college_admin_tenant),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    service: InstitutionService = Depends(get_institution_service),  # noqa: B008
) -> DepartmentResponse:
    principal, tenant_id = ctx
    dept = await service.archive_department(
        session,
        tenant_id=tenant_id,
        department_id=department_id,
        actor_user_id=principal.user_id,
    )
    return _map_dept(dept)
