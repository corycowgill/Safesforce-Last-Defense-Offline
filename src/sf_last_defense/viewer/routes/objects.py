"""Routes for object listing and list views."""

import json

from flask import Blueprint, current_app, render_template, request

from ...storage.database import BackupDatabase

objects_bp = Blueprint("objects", __name__)


@objects_bp.route("/")
def home():
    """Home page showing all backed-up objects and stats."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    objects = db.get_objects()
    stats = db.get_db_stats()
    sync_history = db.get_sync_history(limit=10)
    db.close()
    return render_template("home.html", objects=objects, stats=stats,
                           sync_history=sync_history)


@objects_bp.route("/objects/<name>")
def object_detail(name):
    """Show list views and default data table for an object."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    describe = db.get_object_describe(name)
    list_views = db.get_list_views(name)
    page_size = current_app.config["PAGE_SIZE"]
    page = request.args.get("page", 1, type=int)
    sort = request.args.get("sort", "")
    sort_dir = request.args.get("dir", "ASC")
    offset = (page - 1) * page_size

    # Get columns from describe (show key fields by default)
    columns = _get_default_columns(describe) if describe else ["Id", "Name"]

    order_by = f'"{sort}" {sort_dir}' if sort else None
    records = db.get_records(name, columns=columns, order_by=order_by,
                             limit=page_size, offset=offset)
    total = db.get_record_count(name)
    total_pages = max(1, (total + page_size - 1) // page_size)

    # Get field labels from describe
    field_labels = {}
    if describe:
        for f in describe.get("fields", []):
            field_labels[f["name"]] = f.get("label", f["name"])

    db.close()
    return render_template(
        "list_view.html",
        object_name=name,
        object_label=describe.get("label", name) if describe else name,
        list_views=list_views,
        active_view=None,
        columns=columns,
        field_labels=field_labels,
        records=records,
        page=page,
        total_pages=total_pages,
        total_records=total,
        sort=sort,
        sort_dir=sort_dir,
    )


@objects_bp.route("/objects/<name>/list/<view_id>")
def list_view(name, view_id):
    """Render a specific list view."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    describe = db.get_object_describe(name)
    list_views = db.get_list_views(name)
    view = db.get_list_view(view_id)
    page_size = current_app.config["PAGE_SIZE"]
    page = request.args.get("page", 1, type=int)
    sort = request.args.get("sort", "")
    sort_dir = request.args.get("dir", "ASC")
    offset = (page - 1) * page_size

    # Use list view columns if available
    columns = ["Id", "Name"]
    if view and view.get("columns_json"):
        view_cols = json.loads(view["columns_json"])
        if view_cols:
            columns = [c["field"] for c in view_cols if c.get("field")]
            # Ensure Id is included
            if "Id" not in columns:
                columns.insert(0, "Id")

    # Build WHERE clause from list view filters
    where = _build_where_from_filter(view) if view else None

    order_by = f'"{sort}" {sort_dir}' if sort else None
    records = db.get_records(name, columns=columns, where=where,
                             order_by=order_by, limit=page_size, offset=offset)
    total = db.get_record_count(name, where=where)
    total_pages = max(1, (total + page_size - 1) // page_size)

    field_labels = {}
    if describe:
        for f in describe.get("fields", []):
            field_labels[f["name"]] = f.get("label", f["name"])

    db.close()
    return render_template(
        "list_view.html",
        object_name=name,
        object_label=describe.get("label", name) if describe else name,
        list_views=list_views,
        active_view=view,
        columns=columns,
        field_labels=field_labels,
        records=records,
        page=page,
        total_pages=total_pages,
        total_records=total,
        sort=sort,
        sort_dir=sort_dir,
    )


def _get_default_columns(describe: dict) -> list[str]:
    """Get a sensible default column list for an object."""
    columns = ["Id"]
    priority_fields = ["Name", "Subject", "Title", "Email", "Phone",
                       "Status", "Type", "StageName", "Amount",
                       "CreatedDate", "LastModifiedDate"]
    for f in priority_fields:
        for field in describe.get("fields", []):
            if field["name"] == f:
                columns.append(f)
                break
        if len(columns) >= 8:
            break

    return columns


def _build_where_from_filter(view: dict) -> str | None:
    """Build a SQL WHERE clause from list view filter JSON.

    This is a best-effort conversion — not all Salesforce filter
    operators map cleanly to SQL.
    """
    if not view or not view.get("filter_json"):
        return None

    try:
        filter_data = json.loads(view["filter_json"])
    except (json.JSONDecodeError, TypeError):
        return None

    if not filter_data:
        return None

    # Handle simple condition structures
    conditions = filter_data.get("conditions", [])
    if not conditions:
        return None

    parts = []
    for cond in conditions:
        field = cond.get("field")
        op = cond.get("operator", "")
        values = cond.get("values", [])
        if not field or not values:
            continue

        value = values[0] if values else ""

        op_map = {
            "equals": f'"{field}" = \'{value}\'',
            "notEqual": f'"{field}" != \'{value}\'',
            "contains": f'"{field}" LIKE \'%{value}%\'',
            "startsWith": f'"{field}" LIKE \'{value}%\'',
            "greaterThan": f'"{field}" > \'{value}\'',
            "lessThan": f'"{field}" < \'{value}\'',
        }

        if op in op_map:
            parts.append(op_map[op])

    if not parts:
        return None

    conjunction = filter_data.get("conjunction", "AND")
    return f" {conjunction} ".join(parts)
