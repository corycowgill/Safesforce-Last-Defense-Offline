"""Routes for viewing reports and dashboards."""

import json
import re

from flask import Blueprint, current_app, render_template

from ...storage.database import BackupDatabase

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/reports")
def report_list():
    """List all backed-up reports and dashboards."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    reports = db.get_reports()
    dashboards = db.get_dashboards()
    db.close()
    return render_template("reports_list.html", reports=reports,
                           dashboards=dashboards)


@reports_bp.route("/reports/<report_id>")
def report_detail(report_id):
    """Re-execute a report against local data and display results."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    report = db.get_report(report_id)

    if not report:
        db.close()
        return render_template("report.html", report=None,
                               error="Report not found")

    describe = None
    if report.get("describe_json"):
        try:
            describe = json.loads(report["describe_json"])
        except (json.JSONDecodeError, TypeError):
            pass

    # Try to execute report against local data
    columns = []
    rows = []
    groupings = []
    error = None

    if describe:
        try:
            columns, rows, groupings = _execute_report(db, describe)
        except Exception as e:
            error = f"Could not execute report locally: {e}"

    db.close()
    return render_template(
        "report.html",
        report=report,
        describe=describe,
        columns=columns,
        rows=rows,
        groupings=groupings,
        error=error,
    )


@reports_bp.route("/dashboards/<dash_id>")
def dashboard_detail(dash_id):
    """Display a dashboard with its components."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    dashboard = db.get_dashboard(dash_id)

    components_data = []
    if dashboard and dashboard.get("components_json"):
        try:
            components = json.loads(dashboard["components_json"])
            for comp in components:
                comp_data = {"header": comp.get("header", ""), "rows": []}
                report_id = comp.get("report_id")
                if report_id:
                    report = db.get_report(report_id)
                    if report and report.get("describe_json"):
                        try:
                            desc = json.loads(report["describe_json"])
                            cols, rows, _ = _execute_report(db, desc)
                            comp_data["columns"] = cols
                            comp_data["rows"] = rows[:10]  # Limit for dashboard
                        except Exception:
                            pass
                components_data.append(comp_data)
        except (json.JSONDecodeError, TypeError):
            pass

    db.close()
    return render_template(
        "dashboard.html",
        dashboard=dashboard,
        components=components_data,
    )


def _execute_report(db: BackupDatabase, describe: dict):
    """Execute a Salesforce report definition against local SQLite data.

    This is a best-effort translation — complex reports may not render perfectly.
    """
    report_metadata = describe.get("reportMetadata", {})
    report_type_metadata = describe.get("reportTypeMetadata", {})

    # Get the primary object from report type
    report_type = report_metadata.get("reportType", {})
    # Try to find the base object
    entity_map = report_type_metadata.get("entities", {})
    base_object = None
    for entity_name, entity_info in entity_map.items():
        base_object = entity_name
        break

    if not base_object:
        # Try to extract from report type name
        rt_name = report_type.get("type", "")
        base_object = rt_name.split("$")[0] if "$" in rt_name else rt_name

    if not base_object:
        raise ValueError("Cannot determine base object for report")

    # Get columns
    detail_columns = report_metadata.get("detailColumns", [])
    column_info = describe.get("reportExtendedMetadata", {}).get(
        "detailColumnInfo", {}
    )

    columns = []
    select_fields = []
    for col_key in detail_columns:
        col_meta = column_info.get(col_key, {})
        field_name = col_meta.get("name", col_key)
        # Strip object prefix (e.g., "Account.Name" -> "Name")
        if "." in field_name:
            field_name = field_name.split(".")[-1]
        columns.append({
            "field": field_name,
            "label": col_meta.get("label", field_name),
        })
        select_fields.append(f'"{field_name}"')

    if not select_fields:
        select_fields = ["*"]
        columns = [{"field": "Id", "label": "Id"}]

    # Build WHERE from report filters
    where_parts = []
    for f in report_metadata.get("reportFilters", []):
        field = f.get("column", "")
        if "." in field:
            field = field.split(".")[-1]
        op = f.get("operator", "")
        value = f.get("value", "")
        sql_cond = _filter_to_sql(field, op, value)
        if sql_cond:
            where_parts.append(sql_cond)

    # Build GROUP BY from groupings
    grouping_columns = []
    for g in report_metadata.get("groupingsDown", []):
        gfield = g.get("name", "")
        if "." in gfield:
            gfield = gfield.split(".")[-1]
        grouping_columns.append(gfield)

    # Build SQL
    select_sql = ", ".join(select_fields)
    sql = f'SELECT {select_sql} FROM "{base_object}"'
    if where_parts:
        sql += " WHERE " + " AND ".join(where_parts)
    if grouping_columns:
        sql += " ORDER BY " + ", ".join(f'"{g}"' for g in grouping_columns)
    sql += " LIMIT 500"

    rows = db.get_records(base_object, limit=500)

    return columns, rows, grouping_columns


def _filter_to_sql(field: str, operator: str, value: str) -> str | None:
    """Convert a Salesforce report filter to SQL."""
    # Sanitize field name
    field = re.sub(r"[^a-zA-Z0-9_]", "", field)
    if not field:
        return None

    op_map = {
        "equals": f'"{field}" = \'{value}\'',
        "notEqual": f'"{field}" != \'{value}\'',
        "greaterThan": f'"{field}" > \'{value}\'',
        "lessThan": f'"{field}" < \'{value}\'',
        "greaterOrEqual": f'"{field}" >= \'{value}\'',
        "lessOrEqual": f'"{field}" <= \'{value}\'',
        "contains": f'"{field}" LIKE \'%{value}%\'',
        "startsWith": f'"{field}" LIKE \'{value}%\'',
    }

    return op_map.get(operator)
