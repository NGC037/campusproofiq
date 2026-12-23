"""Standalone CLI runner for the PostgreSQL transactional outbox relay.

Usage (native Windows 11, with .venv activated from backend/):
    python -m app.workers.outbox_relay --once
    python -m app.workers.outbox_relay --poll
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.email_delivery import SandboxEmailDeliveryProvider
from app.services.outbox_relay import OutboxRelay, build_default_registry

logger = logging.getLogger(__name__)


async def _main_async(*, poll: bool, worker_id: str) -> int:
    settings = get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)

    if not settings.is_database_configured:
        logger.error("outbox_relay_unconfigured_database")
        return 1

    engine = create_async_engine(
        settings.get_database_url(),
        pool_size=2,
        max_overflow=2,
        pool_pre_ping=True,
    )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    email_provider = SandboxEmailDeliveryProvider(app_env=settings.app_env)
    registry = build_default_registry(settings, email_provider)
    relay = OutboxRelay(
        factory,
        registry,
        worker_id=worker_id,
        batch_size=settings.outbox_batch_size,
        stale_after_seconds=settings.outbox_stale_after_seconds,
    )

    try:
        if not poll:
            summary = await relay.run_once()
            logger.info(
                "outbox_relay_batch_completed",
                extra={
                    "claimed": summary.claimed,
                    "processed": summary.processed,
                    "failed": summary.failed,
                    "recovered_stale": summary.recovered_stale,
                },
            )
            return 0

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                # Windows SelectorEventLoop uses KeyboardInterrupt fallback.
                with contextlib.suppress(NotImplementedError):
                    loop.add_signal_handler(sig, stop_event.set)
        try:
            await relay.run_forever(
                poll_interval_seconds=settings.outbox_poll_interval_seconds,
                stop_event=stop_event,
            )
        except KeyboardInterrupt:
            stop_event.set()
            logger.info("outbox_relay_interrupted")
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CampusProof IQ PostgreSQL outbox relay")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Process one bounded batch and exit.")
    mode.add_argument("--poll", action="store_true", help="Poll continuously until stopped.")
    parser.add_argument("--worker-id", default="outbox-relay-1", help="Worker identifier.")
    args = parser.parse_args(argv)

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(_main_async(poll=bool(args.poll), worker_id=str(args.worker_id)))


if __name__ == "__main__":
    sys.exit(main())
