"""Extract Salesforce record data using Bulk API 2.0."""

import csv
import io
import logging
import time

from simple_salesforce import Salesforce

from .metadata import get_queryable_fields

logger = logging.getLogger(__name__)

# Threshold for using Bulk API vs REST API
BULK_THRESHOLD = 2000

# Maximum SOQL query length
MAX_SOQL_LENGTH = 100_000


def _build_soql(object_name: str, fields: list[str], where: str | None = None) -> str:
    """Build a SOQL SELECT query for the given object and fields."""
    field_list = ", ".join(fields)
    query = f"SELECT {field_list} FROM {object_name}"
    if where:
        query += f" WHERE {where}"
    return query


def estimate_record_count(sf: Salesforce, object_name: str) -> int:
    """Get approximate record count for an object."""
    try:
        result = sf.query(f"SELECT COUNT() FROM {object_name}")
        return result.get("totalSize", 0)
    except Exception:
        logger.debug("Could not count records for %s", object_name)
        return 0


def extract_data_rest(
    sf: Salesforce,
    object_name: str,
    fields: list[str],
    where: str | None = None,
) -> list[dict]:
    """Extract data using REST API (for small objects)."""
    query = _build_soql(object_name, fields, where)
    if len(query) > MAX_SOQL_LENGTH:
        # If query is too long, reduce fields to essential ones
        essential = [f for f in fields if f in ("Id", "Name", "SystemModstamp")]
        query = _build_soql(object_name, essential, where)

    records = []
    result = sf.query(query)
    while True:
        for record in result.get("records", []):
            # Remove the attributes metadata key
            record.pop("attributes", None)
            records.append(record)
        if result.get("done", True):
            break
        result = sf.query_more(result["nextRecordsUrl"], identifier_is_url=True)

    return records


def extract_data_bulk(
    sf: Salesforce,
    object_name: str,
    fields: list[str],
    where: str | None = None,
) -> list[dict]:
    """Extract data using Bulk API 2.0 (for large objects).

    Returns records as list of dicts, streamed in batches.
    """
    query = _build_soql(object_name, fields, where)

    sobject_bulk = getattr(sf.bulk2, object_name)

    records = []
    try:
        results = sobject_bulk.download(
            query,
            max_records=1_000_000,
        )
        # results is a generator of CSV strings
        for csv_chunk in results:
            reader = csv.DictReader(io.StringIO(csv_chunk))
            for row in reader:
                # Convert empty strings to None
                cleaned = {k: (v if v != "" else None) for k, v in row.items()}
                records.append(cleaned)
    except Exception:
        logger.exception("Bulk API 2.0 query failed for %s, falling back to REST", object_name)
        return extract_data_rest(sf, object_name, fields, where)

    return records


def extract_object_data(
    sf: Salesforce,
    object_name: str,
    describe: dict,
    where: str | None = None,
) -> list[dict]:
    """Extract all data for an object, choosing the best API method.

    Uses Bulk API 2.0 for large objects, REST for small ones.
    """
    fields = get_queryable_fields(describe)
    if not fields:
        logger.warning("No queryable fields for %s", object_name)
        return []

    # Ensure Id and SystemModstamp are included
    for required in ("Id", "SystemModstamp"):
        if required not in fields:
            # Check if field exists in describe
            field_names = {f["name"] for f in describe.get("fields", [])}
            if required in field_names:
                fields.insert(0, required)

    count = estimate_record_count(sf, object_name)
    logger.info(
        "Extracting %s (~%d records, %d fields)...",
        object_name, count, len(fields),
    )

    start = time.time()

    if count > BULK_THRESHOLD:
        records = extract_data_bulk(sf, object_name, fields, where)
    else:
        records = extract_data_rest(sf, object_name, fields, where)

    elapsed = time.time() - start
    logger.info(
        "Extracted %d records from %s in %.1fs",
        len(records), object_name, elapsed,
    )

    return records
