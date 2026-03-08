"""Load extracted Salesforce data into SQLite."""

import json
import logging

from .database import BackupDatabase

logger = logging.getLogger(__name__)


def store_metadata(db: BackupDatabase, describes: dict[str, dict]):
    """Store object metadata and create data tables."""
    for object_name, describe in describes.items():
        db.upsert_object(
            api_name=object_name,
            label=describe.get("label", object_name),
            key_prefix=describe.get("keyPrefix", ""),
            describe_json=json.dumps(describe, default=str),
        )
        db.create_object_table(object_name, describe)

    logger.info("Stored metadata for %d objects", len(describes))


def store_layouts(db: BackupDatabase, layouts: list[dict]):
    """Store page layout definitions."""
    for layout in layouts:
        layout_id = layout.get("id")
        if not layout_id:
            continue
        db.upsert_layout(
            layout_id=layout_id,
            object_name=layout["object_name"],
            layout_json=json.dumps(layout, default=str),
            record_type_ids=json.dumps(layout.get("record_type_ids", [])),
        )
    logger.info("Stored %d layouts", len(layouts))


def store_list_views(db: BackupDatabase, list_views: list[dict]):
    """Store list view definitions."""
    for view in list_views:
        db.upsert_list_view(
            view_id=view["id"],
            object_name=view["object_name"],
            label=view.get("label", ""),
            developer_name=view.get("developer_name", ""),
            columns_json=json.dumps(view.get("columns", []), default=str),
            filter_json=json.dumps(view.get("filter"), default=str) if view.get("filter") else None,
            order_by_json=json.dumps(view.get("order_by"), default=str) if view.get("order_by") else None,
            soql_compatible=view.get("soql_compatible", False),
        )
    logger.info("Stored %d list views", len(list_views))


def store_reports(db: BackupDatabase, reports: list[dict]):
    """Store report definitions."""
    for report in reports:
        db.upsert_report(
            report_id=report["id"],
            name=report.get("name", ""),
            report_type=report.get("report_type", ""),
            folder_name=report.get("folder_name", ""),
            describe_json=json.dumps(report.get("describe"), default=str) if report.get("describe") else "{}",
        )
    logger.info("Stored %d reports", len(reports))


def store_dashboards(db: BackupDatabase, dashboards: list[dict]):
    """Store dashboard definitions."""
    for dash in dashboards:
        db.upsert_dashboard(
            dash_id=dash["id"],
            name=dash.get("name", ""),
            folder_name=dash.get("folder_name", ""),
            components_json=json.dumps(dash.get("components"), default=str) if dash.get("components") else "[]",
        )
    logger.info("Stored %d dashboards", len(dashboards))


def store_records(db: BackupDatabase, object_name: str, records: list[dict],
                  batch_size: int = 10000):
    """Store records and update search index."""
    db.upsert_records(object_name, records, batch_size)

    # Get describe for search indexing
    describe = db.get_object_describe(object_name)
    if describe:
        db.rebuild_search_index(object_name, describe)
