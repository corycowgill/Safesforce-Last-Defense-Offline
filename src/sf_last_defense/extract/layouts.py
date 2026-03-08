"""Extract Salesforce page layouts and list views."""

import logging

from simple_salesforce import Salesforce

logger = logging.getLogger(__name__)


def extract_layouts_for_object(sf: Salesforce, object_name: str) -> list[dict]:
    """Extract all page layouts for an sObject.

    Uses the sObject Layouts REST endpoint to get layout structure
    including sections, fields, related lists, and buttons.
    """
    try:
        result = sf.restful(f"sobjects/{object_name}/describe/layouts")
    except Exception:
        logger.warning("Could not retrieve layouts for %s", object_name)
        return []

    layouts = []
    for layout in result.get("layouts", []):
        layout_info = {
            "id": layout.get("id"),
            "object_name": object_name,
            "sections": [],
            "related_lists": [],
        }

        # Extract detail layout sections
        for section in layout.get("detailLayoutSections", []):
            sec = {
                "heading": section.get("heading", ""),
                "columns": section.get("columns", 2),
                "rows": [],
            }
            for row in section.get("layoutRows", []):
                row_fields = []
                for item in row.get("layoutItems", []):
                    components = item.get("layoutComponents", [])
                    if components:
                        for comp in components:
                            if comp.get("type") == "Field":
                                row_fields.append({
                                    "field": comp.get("value", ""),
                                    "label": item.get("label", ""),
                                })
                sec["rows"].append(row_fields)
            layout_info["sections"].append(sec)

        # Extract related lists
        for rl in layout.get("relatedLists", []):
            layout_info["related_lists"].append({
                "name": rl.get("name", ""),
                "label": rl.get("label", ""),
                "sobject": rl.get("sobject", ""),
                "field": rl.get("field", ""),
                "columns": [
                    {"field": c.get("name", ""), "label": c.get("label", "")}
                    for c in rl.get("columns", [])
                ],
            })

        layouts.append(layout_info)

    # Map record types to layouts
    record_type_mappings = result.get("recordTypeMappings", [])
    for mapping in record_type_mappings:
        rt_id = mapping.get("recordTypeId")
        layout_id = mapping.get("layoutId")
        for layout in layouts:
            if layout["id"] == layout_id:
                layout.setdefault("record_type_ids", []).append(rt_id)

    logger.debug("Extracted %d layouts for %s", len(layouts), object_name)
    return layouts


def extract_list_views_for_object(sf: Salesforce, object_name: str) -> list[dict]:
    """Extract all list views for an sObject."""
    try:
        result = sf.restful(f"sobjects/{object_name}/listviews")
    except Exception:
        logger.warning("Could not retrieve list views for %s", object_name)
        return []

    views = []
    for lv in result.get("listviews", []):
        view_id = lv.get("id")
        view_info = {
            "id": view_id,
            "object_name": object_name,
            "label": lv.get("label", ""),
            "developer_name": lv.get("developerName", ""),
            "soql_compatible": lv.get("soqlCompatible", False),
            "columns": [],
            "filter": None,
            "order_by": None,
        }

        # Get detailed describe for each list view
        try:
            describe = sf.restful(
                f"sobjects/{object_name}/listviews/{view_id}/describe"
            )
            view_info["columns"] = [
                {
                    "field": c.get("fieldNameOrPath", ""),
                    "label": c.get("label", ""),
                    "type": c.get("type", ""),
                    "sortable": c.get("sortable", False),
                }
                for c in describe.get("columns", [])
            ]
            if wc := describe.get("whereCondition"):
                view_info["filter"] = wc
            if ob := describe.get("orderBy"):
                view_info["order_by"] = ob
        except Exception:
            logger.debug("Could not describe list view %s for %s", view_id, object_name)

        views.append(view_info)

    logger.debug("Extracted %d list views for %s", len(views), object_name)
    return views


def extract_all_layouts(
    sf: Salesforce, object_names: list[str]
) -> tuple[list[dict], list[dict]]:
    """Extract layouts and list views for all objects.

    Returns:
        (all_layouts, all_list_views)
    """
    all_layouts = []
    all_list_views = []
    total = len(object_names)

    for i, name in enumerate(object_names, 1):
        layouts = extract_layouts_for_object(sf, name)
        all_layouts.extend(layouts)

        views = extract_list_views_for_object(sf, name)
        all_list_views.extend(views)

        if i % 25 == 0 or i == total:
            logger.info(
                "Extracted layouts/views for %d/%d objects "
                "(%d layouts, %d list views)",
                i, total, len(all_layouts), len(all_list_views),
            )

    return all_layouts, all_list_views
