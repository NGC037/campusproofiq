"""FastAPI application factory for CampusProof IQ."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_var
from app.db.session import DatabaseManager
from app.services.auth_service import AuthService
from app.services.email_delivery import EmailDeliveryProvider, SandboxEmailDeliveryProvider
from app.services.institution_service import InstitutionService
from app.services.password_service import PasswordService
from app.services.student_service import StudentService

logger = logging.getLogger(__name__)

_REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def _resolve_request_id(incoming: str | None) -> str:
    if incoming and _SAFE_REQUEST_ID_RE.match(incoming):
        return incoming
    return uuid4().hex


def create_app(
    settings: Settings | None = None,
    *,
    email_provider: EmailDeliveryProvider | None = None,
) -> FastAPI:
    """Build and configure a FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(
        log_level=resolved_settings.log_level,
        log_format=resolved_settings.log_format,
    )
    resolved_email_provider: EmailDeliveryProvider = (
        email_provider
        if email_provider is not None
        else SandboxEmailDeliveryProvider(app_env=resolved_settings.app_env)
    )
    password_service = PasswordService(resolved_settings)
    auth_service = AuthService(resolved_settings, password_service, resolved_email_provider)
    institution_service = InstitutionService(resolved_settings)
    student_service = StudentService()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        db_manager = DatabaseManager(resolved_settings)
        application.state.settings = resolved_settings
        application.state.db_manager = db_manager
        application.state.password_service = password_service
        application.state.email_provider = resolved_email_provider
        application.state.auth_service = auth_service
        application.state.institution_service = institution_service
        application.state.student_service = student_service
        logger.info(
            "application_starting",
            extra={
                "app_env": resolved_settings.app_env,
                "database_configured": db_manager.is_configured,
            },
        )
        try:
            yield
        finally:
            await db_manager.dispose()
            logger.info("application_stopped")

    application = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        docs_url="/docs" if resolved_settings.app_env != "production" else None,
        redoc_url="/redoc" if resolved_settings.app_env != "production" else None,
        lifespan=lifespan,
    )

    # Allow dependency injection override cleanly when custom settings are supplied
    application.dependency_overrides[get_settings] = lambda: resolved_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = _resolve_request_id(request.headers.get(_REQUEST_ID_HEADER))
        token = request_id_var.set(req_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.error(
                "request_failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                },
            )
            request_id_var.reset(token)
            raise
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers[_REQUEST_ID_HEADER] = req_id
        logger.info(
            "request_completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        request_id_var.reset(token)
        return response

    register_exception_handlers(application)
    application.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return application


app = create_app()
