"""Bounded and idempotent PostgreSQL maintenance task runner."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models.auth import RateLimitBucket
from app.db.models.governance import MaintenanceJob, MaintenanceJobRun
from app.db.models.provisioning import (
    DeliverySecret,
    InstitutionalImportBatch,
    InstitutionalImportRow,
)
from app.db.tenant_context import set_platform_context

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MaintenanceResult:
    key: str
    status: str
    records_affected: int
    error: str | None = None


class MaintenanceRunner:
    """Runs named allow-listed cleanup jobs with DB advisory locking and records."""

    _jobs = (
        "delivery_secret_cleanup",
        "expired_import_preview_cleanup",
        "rate_limit_bucket_cleanup",
    )

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    async def run_once(self) -> list[MaintenanceResult]:
        results: list[MaintenanceResult] = []
        for key in self._jobs:
            results.append(await self._run_job(key))
        return results

    async def _run_job(self, key: str) -> MaintenanceResult:
        await self._ensure_job(key)
        last_error: Exception | None = None
        max_attempts = 0
        attempt = 1
        last_error_type = "UnknownError"
        while attempt <= max_attempts:
            started = datetime.now(UTC)
            async with self._factory() as session:
                await set_platform_context(session)
                lock = (
                    await session.execute(
                        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
                        {"key": f"campusproof:maintenance:{key}"},
                    )
                ).scalar_one()
                if not lock:
                    await session.rollback()
                    return MaintenanceResult(key, "skipped_locked", 0)
                job = (
                    await session.execute(
                        select(MaintenanceJob).where(MaintenanceJob.key == key).with_for_update()
                    )
                ).scalar_one()
                max_attempts = min(job.max_attempts, 3)
                if job.max_attempts < 1:
                    await session.rollback()
                    return MaintenanceResult(key, "skipped", 0)
                run = MaintenanceJobRun(
                    job_id=job.id,
                    status="running",
                    attempt=attempt,
                    started_at=started,
                    records_affected=0,
                )
                session.add(run)
                if not job.enabled:
                    run.status = "skipped"
                    run.finished_at = datetime.now(UTC)
                    await session.commit()
                    return MaintenanceResult(key, "skipped", 0)
                try:
                    affected = await self._execute(session, key, started)
                    run.status = "succeeded"
                    run.records_affected = affected
                    run.finished_at = datetime.now(UTC)
                    await session.commit()
                    logger.info(
                        "maintenance_job_completed",
                        extra={"job": key, "attempt": attempt, "records_affected": affected},
                    )
                    return MaintenanceResult(key, "succeeded", affected)
                except Exception as exc:
                    await session.rollback()
                    last_error = exc
                    current_error = type(exc).__name__
                    last_error_type = current_error
            if last_error is None:
                raise RuntimeError("Maintenance attempt exited without a result.")
            assert last_error is not None
            async with self._factory() as failed_session:
                await set_platform_context(failed_session)
                failed_job = (
                    await failed_session.execute(
                        select(MaintenanceJob).where(MaintenanceJob.key == key)
                    )
                ).scalar_one()
                failed_session.add(
                    MaintenanceJobRun(
                        job_id=failed_job.id,
                        status="failed",
                        attempt=attempt,
                        started_at=started,
                        finished_at=datetime.now(UTC),
                        records_affected=0,
                        safe_error_summary=current_error,
                    )
                )
                await failed_session.commit()
            logger.warning(
                "maintenance_job_attempt_failed",
                extra={"job": key, "attempt": attempt, "error_type": current_error},
            )
            attempt += 1
            if attempt > max_attempts:
                break
        assert last_error is not None
        return MaintenanceResult(key, "failed", 0, last_error_type)

    async def _ensure_job(self, key: str) -> None:
        async with self._factory() as session:
            await set_platform_context(session)
            await session.execute(
                insert(MaintenanceJob)
                .values(key=key, enabled=True, max_attempts=3)
                .on_conflict_do_nothing(index_elements=[MaintenanceJob.key])
            )
            await session.commit()

    async def _execute(self, session: AsyncSession, key: str, now: datetime) -> int:
        if key == "delivery_secret_cleanup":
            candidates = (
                select(DeliverySecret.id)
                .where(DeliverySecret.expires_at < now)
                .order_by(DeliverySecret.expires_at)
                .limit(500)
                .with_for_update(skip_locked=True)
            )
            result = await session.execute(
                delete(DeliverySecret).where(DeliverySecret.id.in_(candidates))
            )
        elif key == "expired_import_preview_cleanup":
            batches = (
                select(InstitutionalImportBatch.id)
                .where(
                    InstitutionalImportBatch.status == "previewed",
                    InstitutionalImportBatch.expires_at < now - timedelta(days=7),
                )
                .order_by(InstitutionalImportBatch.expires_at)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            await session.execute(
                delete(InstitutionalImportRow).where(InstitutionalImportRow.batch_id.in_(batches))
            )
            result = await session.execute(
                delete(InstitutionalImportBatch).where(
                    InstitutionalImportBatch.status == "previewed",
                    InstitutionalImportBatch.expires_at < now - timedelta(days=7),
                )
            )
        elif key == "rate_limit_bucket_cleanup":
            rate_candidates = (
                select(RateLimitBucket.bucket_key)
                .where(RateLimitBucket.expires_at < now)
                .order_by(RateLimitBucket.expires_at)
                .limit(1000)
                .with_for_update(skip_locked=True)
            )
            result = await session.execute(
                delete(RateLimitBucket).where(RateLimitBucket.bucket_key.in_(rate_candidates))
            )
        else:
            raise ValueError("Unknown maintenance job.")
        return int(getattr(result, "rowcount", 0) or 0)
