"""Incremental sync engine — pulls only changed/deleted records."""

import logging
import time
from datetime import datetime, timezone

from simple_salesforce import Salesforce

from ..config import AppConfig
from ..extract.data import extract_data_bulk, extract_data_rest, BULK_THRESHOLD
from ..extract.metadata import get_queryable_fields
from ..storage.database import BackupDatabase
from ..storage.loader import store_records

logger = logging.getLogger(__name__)


def _get_deleted_ids(
    sf: Salesforce, object_name: str, start_iso: str, end_iso: str,
) -> list[str]:
    """Get IDs of records deleted in the given time window using getDeleted API."""
    try:
        result = sf.restful(
            f"sobjects/{object_name}/deleted/"
            f"?start={start_iso}&end={end_iso}"
        )
        return [r["id"] for r in result.get("deletedRecords", [])]
    except Exception:
        logger.debug("Could not get deleted records for %s", object_name)
        return []


def sync_object(
    sf: Salesforce, db: BackupDatabase, object_name: str, describe: dict,
) -> dict:
    """Incrementally sync a single object.

    Returns: {"updated": int, "deleted": int}
    """
    state = db.get_sync_state(object_name)
    if not state or not state.get("last_sync_timestamp"):
        logger.info("No previous sync state for %s, skipping incremental", object_name)
        return {"updated": 0, "deleted": 0, "skipped": True}

    last_sync = state["last_sync_timestamp"]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

    # Get changed records
    fields = get_queryable_fields(describe)
    if not fields:
        return {"updated": 0, "deleted": 0}

    for required in ("Id", "SystemModstamp"):
        field_names = {f["name"] for f in describe.get("fields", [])}
        if required not in fields and required in field_names:
            fields.insert(0, required)

    where = f"SystemModstamp > {last_sync}"

    # Check if SystemModstamp exists
    field_names = {f["name"] for f in describe.get("fields", [])}
    if "SystemModstamp" not in field_names:
        # Fall back to LastModifiedDate
        if "LastModifiedDate" in field_names:
            where = f"LastModifiedDate > {last_sync}"
        else:
            logger.debug("%s has no timestamp field for incremental sync", object_name)
            return {"updated": 0, "deleted": 0}

    # Estimate changed records count
    try:
        count_result = sf.query(f"SELECT COUNT() FROM {object_name} WHERE {where}")
        changed_count = count_result.get("totalSize", 0)
    except Exception:
        changed_count = 0

    updated = 0
    if changed_count > 0:
        logger.info("Syncing %d changed records for %s", changed_count, object_name)
        if changed_count > BULK_THRESHOLD:
            records = extract_data_bulk(sf, object_name, fields, where)
        else:
            records = extract_data_rest(sf, object_name, fields, where)

        if records:
            store_records(db, object_name, records)
            updated = len(records)

    # Get deleted records
    deleted_ids = _get_deleted_ids(sf, object_name, last_sync, now_iso)
    if deleted_ids:
        db.delete_records(object_name, deleted_ids)
        logger.info("Deleted %d records from %s", len(deleted_ids), object_name)

    # Update sync state
    db.update_sync_state(object_name, now_iso, "incremental", updated)

    return {"updated": updated, "deleted": len(deleted_ids)}


def run_incremental_sync(
    sf: Salesforce, db: BackupDatabase, config: AppConfig,
) -> dict:
    """Run incremental sync for all objects."""
    start_time = time.time()
    errors = []
    total_updated = 0
    total_deleted = 0
    objects_synced = 0

    # Get all objects with previous sync state
    objects = db.get_objects()
    total = len(objects)

    for i, obj in enumerate(objects, 1):
        object_name = obj["api_name"]
        describe = db.get_object_describe(object_name)
        if not describe:
            continue

        try:
            result = sync_object(sf, db, object_name, describe)
            if not result.get("skipped"):
                total_updated += result["updated"]
                total_deleted += result["deleted"]
                objects_synced += 1

            if i % 25 == 0 or i == total:
                logger.info("Incremental sync progress: %d/%d objects", i, total)
        except Exception as e:
            logger.exception("Incremental sync failed for %s", object_name)
            errors.append(f"{object_name}: {e}")

    elapsed = time.time() - start_time
    status = "success" if not errors else "partial"

    summary = {
        "status": status,
        "objects_synced": objects_synced,
        "records_updated": total_updated,
        "records_deleted": total_deleted,
        "errors": errors,
        "elapsed_seconds": round(elapsed, 1),
    }

    db.log_sync(
        sync_type="incremental",
        status=status,
        objects_synced=objects_synced,
        records_synced=total_updated,
        errors="\n".join(errors) if errors else None,
    )

    logger.info(
        "Incremental sync complete in %.1fs: %d objects, %d updated, %d deleted",
        elapsed, objects_synced, total_updated, total_deleted,
    )

    return summary
