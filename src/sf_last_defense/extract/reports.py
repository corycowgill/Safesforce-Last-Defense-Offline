"""Extract Salesforce report and dashboard metadata."""

import logging

from simple_salesforce import Salesforce

logger = logging.getLogger(__name__)


def extract_reports(sf: Salesforce) -> list[dict]:
    """Extract all report definitions from the org."""
    logger.info("Fetching report list...")
    try:
        result = sf.restful("analytics/reports")
    except Exception:
        logger.warning("Could not retrieve reports")
        return []

    reports = []
    for report_summary in result:
        report_id = report_summary.get("id")
        report_info = {
            "id": report_id,
            "name": report_summary.get("name", ""),
            "report_type": report_summary.get("reportFormat", ""),
            "folder_name": report_summary.get("folderName", ""),
            "describe": None,
        }

        # Get full report describe (columns, groupings, filters, etc.)
        try:
            describe = sf.restful(f"analytics/reports/{report_id}/describe")
            report_info["describe"] = describe
        except Exception:
            logger.debug("Could not describe report %s", report_id)

        reports.append(report_info)

    logger.info("Extracted %d reports", len(reports))
    return reports


def extract_dashboards(sf: Salesforce) -> list[dict]:
    """Extract all dashboard definitions from the org."""
    logger.info("Fetching dashboard list...")
    try:
        result = sf.restful("analytics/dashboards")
    except Exception:
        logger.warning("Could not retrieve dashboards")
        return []

    dashboards = []
    for db_summary in result.get("dashboards", []):
        db_id = db_summary.get("id")
        db_info = {
            "id": db_id,
            "name": db_summary.get("name", ""),
            "folder_name": db_summary.get("folderName", ""),
            "components": None,
        }

        # Get full dashboard with components
        try:
            detail = sf.restful(f"analytics/dashboards/{db_id}")
            db_info["components"] = [
                {
                    "component_type": c.get("componentType", ""),
                    "header": c.get("header", ""),
                    "report_id": (c.get("properties") or {}).get("reportId"),
                }
                for c in detail.get("components", [])
            ]
        except Exception:
            logger.debug("Could not describe dashboard %s", db_id)

        dashboards.append(db_info)

    logger.info("Extracted %d dashboards", len(dashboards))
    return dashboards
