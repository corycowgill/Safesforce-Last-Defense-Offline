"""Scheduled sync daemon using APScheduler."""

import logging
import signal
import sys

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from ..auth import authenticate
from ..config import AppConfig
from ..storage.database import BackupDatabase
from .incremental import run_incremental_sync
from .state import remove_pid, write_pid

logger = logging.getLogger(__name__)


def _parse_cron(expr: str) -> dict:
    """Parse a standard cron expression into APScheduler kwargs."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError(f"Invalid cron expression: {expr}")
    return {
        "minute": parts[0],
        "hour": parts[1],
        "day": parts[2],
        "month": parts[3],
        "day_of_week": parts[4],
    }


def _run_sync_job(config: AppConfig):
    """Job function that runs an incremental sync."""
    logger.info("Scheduled sync starting...")
    try:
        sf = authenticate(config)
        db_path = f"{config.backup.directory}/salesforce_backup.db"
        with BackupDatabase(db_path) as db:
            result = run_incremental_sync(sf, db, config)
            logger.info("Scheduled sync result: %s", result)
    except Exception:
        logger.exception("Scheduled sync failed")


def start_scheduler(config: AppConfig):
    """Start the sync scheduler daemon."""
    backup_dir = config.backup.directory
    write_pid(backup_dir)

    scheduler = BlockingScheduler()

    # Add incremental sync job
    cron_kwargs = _parse_cron(config.sync.incremental_cron)
    scheduler.add_job(
        _run_sync_job,
        CronTrigger(**cron_kwargs),
        args=[config],
        id="incremental_sync",
        name="Incremental Sync",
        max_instances=1,
    )

    # Add metadata refresh job (nightly)
    meta_cron_kwargs = _parse_cron(config.sync.metadata_cron)
    scheduler.add_job(
        _run_sync_job,
        CronTrigger(**meta_cron_kwargs),
        args=[config],
        id="metadata_sync",
        name="Metadata Refresh",
        max_instances=1,
    )

    def _shutdown(signum, frame):
        logger.info("Shutting down scheduler...")
        scheduler.shutdown(wait=False)
        remove_pid(backup_dir)
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    logger.info(
        "Sync scheduler started. Incremental: %s, Metadata: %s",
        config.sync.incremental_cron, config.sync.metadata_cron,
    )

    try:
        scheduler.start()
    finally:
        remove_pid(backup_dir)
