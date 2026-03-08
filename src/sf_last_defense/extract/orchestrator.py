"""Orchestrates full and partial backup extraction from Salesforce."""

import logging
import time
from datetime import datetime, timezone

from simple_salesforce import Salesforce

from ..config import AppConfig
from ..storage.database import BackupDatabase
from ..storage.loader import (
    store_dashboards,
    store_layouts,
    store_list_views,
    store_metadata,
    store_records,
    store_reports,
)
from .data import extract_object_data
from .documents import download_all_files
from .layouts import extract_all_layouts
from .metadata import extract_all_metadata, serialize_describe
from .reports import extract_dashboards, extract_reports

logger = logging.getLogger(__name__)


def run_full_backup(sf: Salesforce, db: BackupDatabase, config: AppConfig) -> dict:
    """Run a full backup of the Salesforce org.

    Returns summary statistics.
    """
    start_time = time.time()
    errors = []
    total_records = 0
    objects_synced = 0

    # Phase 1: Metadata
    logger.info("=== Phase 1: Extracting metadata ===")
    queryable, describes = extract_all_metadata(
        sf, config.backup.exclude_objects
    )
    store_metadata(db, describes)
    logger.info("Metadata stored for %d objects", len(describes))

    # Phase 2: Layouts & List Views
    logger.info("=== Phase 2: Extracting layouts and list views ===")
    object_names = list(describes.keys())
    layouts, list_views = extract_all_layouts(sf, object_names)
    store_layouts(db, layouts)
    store_list_views(db, list_views)

    # Phase 3: Reports & Dashboards
    logger.info("=== Phase 3: Extracting reports and dashboards ===")
    reports = extract_reports(sf)
    store_reports(db, reports)
    dashboards = extract_dashboards(sf)
    store_dashboards(db, dashboards)

    # Phase 4: Record data
    logger.info("=== Phase 4: Extracting record data ===")
    for object_name, describe in describes.items():
        try:
            records = extract_object_data(sf, object_name, describe)
            if records:
                store_records(db, object_name, records,
                              config.backup.insert_batch_size)
                total_records += len(records)
                objects_synced += 1

                now = datetime.now(timezone.utc).isoformat()
                db.update_sync_state(object_name, now, "full", len(records))
        except Exception as e:
            logger.exception("Failed to extract data for %s", object_name)
            errors.append(f"{object_name}: {e}")

    # Phase 5: Documents & Files
    logger.info("=== Phase 5: Downloading documents and files ===")
    try:
        file_counts = download_all_files(
            sf, config.backup.directory, db, config.backup.max_file_workers
        )
    except Exception as e:
        logger.exception("Failed to download files")
        file_counts = {}
        errors.append(f"files: {e}")

    elapsed = time.time() - start_time
    status = "success" if not errors else "partial"

    summary = {
        "status": status,
        "objects_synced": objects_synced,
        "total_records": total_records,
        "layouts": len(layouts),
        "list_views": len(list_views),
        "reports": len(reports),
        "dashboards": len(dashboards),
        "files": file_counts,
        "errors": errors,
        "elapsed_seconds": round(elapsed, 1),
    }

    db.log_sync(
        sync_type="full",
        status=status,
        objects_synced=objects_synced,
        records_synced=total_records,
        errors="\n".join(errors) if errors else None,
    )

    logger.info(
        "Full backup complete in %.1fs: %d objects, %d records, %d errors",
        elapsed, objects_synced, total_records, len(errors),
    )

    return summary


def run_metadata_backup(sf: Salesforce, db: BackupDatabase,
                        config: AppConfig) -> dict:
    """Run a metadata-only backup (layouts, reports, etc. — no record data)."""
    start_time = time.time()

    queryable, describes = extract_all_metadata(
        sf, config.backup.exclude_objects
    )
    store_metadata(db, describes)

    object_names = list(describes.keys())
    layouts, list_views = extract_all_layouts(sf, object_names)
    store_layouts(db, layouts)
    store_list_views(db, list_views)

    reports = extract_reports(sf)
    store_reports(db, reports)
    dashboards = extract_dashboards(sf)
    store_dashboards(db, dashboards)

    elapsed = time.time() - start_time

    summary = {
        "status": "success",
        "objects": len(describes),
        "layouts": len(layouts),
        "list_views": len(list_views),
        "reports": len(reports),
        "dashboards": len(dashboards),
        "elapsed_seconds": round(elapsed, 1),
    }

    logger.info("Metadata backup complete in %.1fs", elapsed)
    return summary
