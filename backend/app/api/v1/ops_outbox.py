"""Platform-operator-only outbox status and dead-letter replay endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_platform_principal
from app.db.session import get_db_session
from app.db.tenant_context import set_platform_context
from app.schemas.auth import MessageResponse
from app.schemas.institution import DeadLetterEventResponse, OutboxStatusResponse
from app.services.authorization import AuthenticatedPrincipal
from app.services.outbox_relay import (
    get_outbox_status_counts,
    list_dead_letter_events,
    replay_dead_letter_event,
)

router = APIRouter(prefix="/ops/outbox", tags=["Outbox Operations"])

_require_platform_admin = require_platform_principal()


@router.get("/status", response_model=OutboxStatusResponse, status_code=status.HTTP_200_OK)
async def outbox_status(
    principal: AuthenticatedPrincipal = Depends(_require_platform_admin),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OutboxStatusResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    counts = await get_outbox_status_counts(session)
    return OutboxStatusResponse(counts=counts)


@router.get(
    "/dead-letters",
    response_model=list[DeadLetterEventResponse],
    status_code=status.HTTP_200_OK,
)
async def get_dead_letters(
    limit: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(_require_platform_admin),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> list[DeadLetterEventResponse]:
    await set_platform_context(session, actor_user_id=principal.user_id)
    events = await list_dead_letter_events(session, limit=limit)
    return [
        DeadLetterEventResponse(
            id=e.id,
            event_type=e.event_type,
            tenant_id=e.tenant_id,
            aggregate_type=e.aggregate_type,
            aggregate_id=e.aggregate_id,
            attempt_count=e.attempt_count,
            max_attempts=e.max_attempts,
            last_error=e.last_error,
            updated_at=e.updated_at,
        )
        for e in events
    ]


@router.post(
    "/dead-letters/{event_id}/replay",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
async def replay_dead_letter(
    event_id: UUID,
    principal: AuthenticatedPrincipal = Depends(_require_platform_admin),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> MessageResponse:
    await set_platform_context(session, actor_user_id=principal.user_id)
    await replay_dead_letter_event(session, event_id=event_id, actor_user_id=principal.user_id)
    return MessageResponse(message="Dead-letter event queued for retry.")
