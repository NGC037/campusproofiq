"""Root router for API v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.governance import router as governance_router
from app.api.v1.health import router as health_router
from app.api.v1.institution import router as institution_router
from app.api.v1.ops_outbox import router as ops_outbox_router
from app.api.v1.students import router as students_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(institution_router)
api_v1_router.include_router(governance_router)
api_v1_router.include_router(ops_outbox_router)
api_v1_router.include_router(students_router)
