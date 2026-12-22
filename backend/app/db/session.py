"""Async SQLAlchemy 2.0 + Psycopg 3 engine, session, and readiness helpers."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

ReadinessState = Literal["ok", "unconfigured", "unavailable"]


class DatabaseManager:
    """Owns the async SQLAlchemy engine lifecycle and connection pooling."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def is_configured(self) -> bool:
        """Return True if a database URL is configured."""
        return self._settings.is_database_configured

    def _ensure_initialized(self) -> async_sessionmaker[AsyncSession]:
        if not self._settings.is_database_configured:
            raise ServiceUnavailableError(
                "Database is not configured.",
                code="DATABASE_UNCONFIGURED",
            )
        if self._engine is None or self._session_factory is None:
            self._engine = create_async_engine(
                self._settings.get_database_url(),
                pool_size=self._settings.db_pool_size,
                max_overflow=self._settings.db_max_overflow,
                pool_timeout=self._settings.db_pool_timeout_seconds,
                pool_recycle=self._settings.db_pool_recycle_seconds,
                pool_pre_ping=True,
                echo=self._settings.db_echo,
            )
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
        return self._session_factory

    @asynccontextmanager
    async def session_scope(self) -> AsyncIterator[AsyncSession]:
        """Provide an explicit transactional session boundary."""
        factory = self._ensure_initialized()
        session = factory()
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    async def check_readiness(self) -> ReadinessState:
        """Run a lightweight ``SELECT 1`` probe without exposing internals."""
        if not self.is_configured:
            return "unconfigured"
        try:
            factory = self._ensure_initialized()
            async with asyncio.timeout(self._settings.db_readiness_timeout_seconds):
                async with factory() as session:
                    await session.execute(text("SELECT 1"))
            return "ok"
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.warning("database_readiness_failed", extra={"error_type": type(exc).__name__})
            return "unavailable"

    async def dispose(self) -> None:
        """Cleanly dispose pooled connections on application shutdown."""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None


def get_db_manager(request: Request) -> DatabaseManager:
    """Resolve the app-scoped ``DatabaseManager`` from FastAPI state."""
    manager: DatabaseManager = request.app.state.db_manager
    return manager


async def get_db_session(
    db_manager: DatabaseManager = Depends(get_db_manager),  # noqa: B008
) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a transaction-scoped ``AsyncSession``."""
    async with db_manager.session_scope() as session:
        yield session
