"""Liveness and readiness health check endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.db.session import DatabaseManager, ReadinessState, get_db_manager

router = APIRouter(prefix="/health", tags=["Health"])


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    service: str
    environment: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, ReadinessState]


@router.get("/live", response_model=LivenessResponse, status_code=status.HTTP_200_OK)
async def get_liveness(
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> LivenessResponse:
    """Report whether the FastAPI process is alive and serving requests."""
    return LivenessResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.app_env,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_200_OK: {"description": "Service and database are ready."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Database is unconfigured or unavailable."
        },
    },
)
async def get_readiness(
    response: Response,
    db_manager: DatabaseManager = Depends(get_db_manager),  # noqa: B008
) -> ReadinessResponse:
    """Verify database connectivity without exposing sensitive config."""
    db_state = await db_manager.check_readiness()
    if db_state != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="not_ready", checks={"database": db_state})
    return ReadinessResponse(status="ready", checks={"database": db_state})
