"""Transaction-local PostgreSQL RLS context helpers.

Uses parameterized ``set_config(..., is_local => true)`` so context is:
- Immune to SQL injection (never string-interpolated).
- Strictly transaction-local (cleared automatically on COMMIT / ROLLBACK
  so pooled connections never leak tenant or platform context).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def set_tenant_context(session: AsyncSession, tenant_id: UUID) -> None:
    """Set transaction-local tenant scope (clears platform scope)."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', 'tenant', true), "
            "set_config('app.tenant_id', :tenant_id, true), "
            "set_config('app.university_id', '', true), "
            "set_config('app.user_id', '', true), "
            "set_config('app.department_id', '', true)"
        ),
        {"tenant_id": str(tenant_id)},
    )


async def set_university_context(
    session: AsyncSession, university_id: UUID, *, actor_user_id: UUID
) -> None:
    """Bind an authorized university grant without granting platform RLS access."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', 'university', true), "
            "set_config('app.university_id', :university_id, true), "
            "set_config('app.tenant_id', '', true), "
            "set_config('app.user_id', :user_id, true), "
            "set_config('app.department_id', '', true)"
        ),
        {"university_id": str(university_id), "user_id": str(actor_user_id)},
    )


async def set_user_context(
    session: AsyncSession,
    user_id: UUID,
    *,
    tenant_id: UUID | None = None,
) -> None:
    """Set transaction-local user self-scope (optionally paired with tenant)."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', 'self', true), "
            "set_config('app.tenant_id', :tenant_id, true), "
            "set_config('app.university_id', '', true), "
            "set_config('app.user_id', :user_id, true), "
            "set_config('app.department_id', '', true)"
        ),
        {
            "tenant_id": str(tenant_id) if tenant_id is not None else "",
            "user_id": str(user_id),
        },
    )


async def set_department_context(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    department_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Bind a server-authorized department grant for the current transaction."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', 'department', true), "
            "set_config('app.tenant_id', :tenant_id, true), "
            "set_config('app.department_id', :department_id, true), "
            "set_config('app.university_id', '', true), "
            "set_config('app.user_id', :user_id, true)"
        ),
        {
            "tenant_id": str(tenant_id),
            "department_id": str(department_id),
            "user_id": str(actor_user_id),
        },
    )


async def set_platform_context(
    session: AsyncSession,
    *,
    actor_user_id: UUID | None = None,
) -> None:
    """Explicitly activate transaction-local platform-wide administrative scope."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', 'platform', true), "
            "set_config('app.tenant_id', '', true), "
            "set_config('app.university_id', '', true), "
            "set_config('app.user_id', :user_id, true), "
            "set_config('app.department_id', '', true)"
        ),
        {"user_id": str(actor_user_id) if actor_user_id is not None else ""},
    )


async def clear_rls_context(session: AsyncSession) -> None:
    """Explicitly reset RLS session variables within the current transaction."""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.scope', '', true), "
            "set_config('app.tenant_id', '', true), "
            "set_config('app.university_id', '', true), "
            "set_config('app.user_id', '', true), "
            "set_config('app.department_id', '', true)"
        )
    )
