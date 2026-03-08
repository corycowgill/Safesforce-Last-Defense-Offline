"""Routes for record detail views (layout-driven)."""

import json

from flask import Blueprint, current_app, render_template

from ...storage.database import BackupDatabase

records_bp = Blueprint("records", __name__)


@records_bp.route("/objects/<name>/record/<record_id>")
def record_detail(name, record_id):
    """Display a single record using page layout metadata."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    record = db.get_record(name, record_id)
    describe = db.get_object_describe(name)
    layout_row = db.get_default_layout(name)
    files = db.get_files_for_record(record_id)

    if not record:
        db.close()
        return render_template("record_detail.html", object_name=name,
                               record=None, error="Record not found")

    # Build field metadata map
    field_map = {}
    if describe:
        for f in describe.get("fields", []):
            field_map[f["name"]] = f

    # Parse layout if available
    layout = None
    if layout_row and layout_row.get("layout_json"):
        try:
            layout = json.loads(layout_row["layout_json"])
        except (json.JSONDecodeError, TypeError):
            pass

    # Build sections from layout or fall back to all fields
    if layout and layout.get("sections"):
        sections = _build_sections_from_layout(layout, record, field_map)
    else:
        sections = _build_sections_from_describe(describe, record, field_map)

    # Get related lists
    related_lists = _get_related_lists(db, name, record_id, layout, describe)

    # Get record name for title
    record_name = (
        record.get("Name")
        or record.get("Subject")
        or record.get("Title")
        or record.get("CaseNumber")
        or record_id
    )

    db.close()
    return render_template(
        "record_detail.html",
        object_name=name,
        object_label=describe.get("label", name) if describe else name,
        record=record,
        record_name=record_name,
        sections=sections,
        related_lists=related_lists,
        files=files,
        field_map=field_map,
    )


def _build_sections_from_layout(layout, record, field_map):
    """Build display sections from page layout metadata."""
    sections = []
    for section in layout.get("sections", []):
        sec = {
            "heading": section.get("heading", ""),
            "columns": section.get("columns", 2),
            "fields": [],
        }
        for row in section.get("rows", []):
            for field_info in row:
                fname = field_info.get("field", "")
                if not fname or fname not in record:
                    continue
                fmeta = field_map.get(fname, {})
                sec["fields"].append({
                    "name": fname,
                    "label": field_info.get("label") or fmeta.get("label", fname),
                    "value": record.get(fname),
                    "type": fmeta.get("type", "string"),
                    "reference_to": fmeta.get("referenceTo", []),
                    "relationship_name": fmeta.get("relationshipName"),
                    "picklist_values": [
                        pv.get("value", "")
                        for pv in fmeta.get("picklistValues", [])
                        if pv.get("active")
                    ],
                })
        if sec["fields"]:
            sections.append(sec)
    return sections


def _build_sections_from_describe(describe, record, field_map):
    """Build display sections from field describe when no layout is available."""
    if not describe:
        # Fall back to raw record fields
        return [{
            "heading": "Details",
            "columns": 2,
            "fields": [
                {"name": k, "label": k, "value": v, "type": "string",
                 "reference_to": [], "relationship_name": None,
                 "picklist_values": []}
                for k, v in record.items() if k != "Id"
            ],
        }]

    sections = [{"heading": "Record Details", "columns": 2, "fields": []}]
    for f in describe.get("fields", []):
        fname = f["name"]
        if fname not in record or fname == "Id":
            continue
        if f.get("type") in ("address", "location"):
            continue
        sections[0]["fields"].append({
            "name": fname,
            "label": f.get("label", fname),
            "value": record.get(fname),
            "type": f.get("type", "string"),
            "reference_to": f.get("referenceTo", []),
            "relationship_name": f.get("relationshipName"),
            "picklist_values": [
                pv.get("value", "")
                for pv in f.get("picklistValues", [])
                if pv.get("active")
            ],
        })

    return sections


def _get_related_lists(db, object_name, record_id, layout, describe):
    """Get related list data for the record."""
    related_lists = []

    # Use layout related lists if available
    if layout and layout.get("related_lists"):
        for rl in layout["related_lists"]:
            child_object = rl.get("sobject")
            relationship_field = rl.get("field")
            if not child_object or not relationship_field:
                continue

            columns = [c["field"] for c in rl.get("columns", []) if c.get("field")]
            if not columns:
                columns = ["Id", "Name"]
            if "Id" not in columns:
                columns.insert(0, "Id")

            try:
                where = f'"{relationship_field}" = \'{record_id}\''
                records = db.get_records(child_object, columns=columns,
                                         where=where, limit=25)
                col_labels = {c["field"]: c["label"] for c in rl.get("columns", [])}
            except Exception:
                records = []
                col_labels = {}

            if records:
                related_lists.append({
                    "label": rl.get("label", child_object),
                    "object_name": child_object,
                    "columns": columns,
                    "column_labels": col_labels,
                    "records": records,
                    "count": len(records),
                })

    # Also check child relationships from describe
    elif describe:
        for cr in describe.get("childRelationships", []):
            child_object = cr.get("childSObject")
            field = cr.get("field")
            if not child_object or not field:
                continue
            # Only show a few key relationships
            if child_object in ("ContentDocumentLink", "FeedItem", "FeedComment"):
                continue
            try:
                where = f'"{field}" = \'{record_id}\''
                records = db.get_records(child_object, limit=10, where=where)
                if records:
                    columns = list(records[0].keys())[:6]
                    related_lists.append({
                        "label": cr.get("relationshipName", child_object),
                        "object_name": child_object,
                        "columns": columns,
                        "column_labels": {},
                        "records": records,
                        "count": len(records),
                    })
            except Exception:
                continue

            if len(related_lists) >= 10:
                break

    return related_lists
