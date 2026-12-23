"""Native Python CLI for scheduled CampusProof IQ maintenance jobs."""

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
from app.services.maintenance_service import MaintenanceRunner

logger = logging.getLogger(__name__)


async def _run(*, poll: bool, interval_seconds: float) -> int:
    settings = get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)
    if not settings.is_database_configured:
        logger.error("maintenance_unconfigured_database")
        return 1
    engine = create_async_engine(
        settings.get_database_url(), pool_size=2, max_overflow=1, pool_pre_ping=True
    )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    runner = MaintenanceRunner(factory)
    stop = asyncio.Event()
    try:
        if not poll:
            results = await runner.run_once()
            return 1 if any(result.status == "failed" for result in results) else 0
        loop = asyncio.get_running_loop()
        for name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, name, None)
            if sig is not None:
                with contextlib.suppress(NotImplementedError):
                    loop.add_signal_handler(sig, stop.set)
        while not stop.is_set():
            await runner.run_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
            except TimeoutError:
                continue
        return 0
    except KeyboardInterrupt:
        logger.info("maintenance_interrupted")
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CampusProof IQ maintenance runner")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Run one bounded pass (default).")
    mode.add_argument("--poll", action="store_true", help="Poll until stopped.")
    parser.add_argument("--interval-seconds", type=float, default=300.0)
    args = parser.parse_args(argv)
    if args.interval_seconds < 1 or args.interval_seconds > 86400:
        parser.error("--interval-seconds must be between 1 and 86400")
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(_run(poll=bool(args.poll), interval_seconds=float(args.interval_seconds)))


if __name__ == "__main__":
    sys.exit(main())
