"""Extract Salesforce object and field metadata."""

import json
import logging

from simple_salesforce import Salesforce

logger = logging.getLogger(__name__)

# Objects that are not useful or not queryable for backup purposes
SKIP_OBJECTS = {
    "AIPredictionEvent", "AIInsightAction", "AIInsightFeedback",
    "AIInsightReason", "AIInsightValue", "AIRecordInsight",
    "ApexLog", "AppTabMember", "AsyncApexJob", "BackgroundOperation",
    "BatchApexErrorEvent", "ColorDefinition", "CronJobDetail",
    "CronTrigger", "DataStatistics", "DataType",
    "EntityParticle", "EventLogFile", "FieldDefinition",
    "FlexQueueItem", "FlowDefinitionView", "FlowInterview",
    "FlowInterviewShare", "FormulaFunction", "FormulaFunctionAllowedType",
    "FormulaFunctionCategory", "IconDefinition", "IdeaComment",
    "ListViewChartInstance", "LoginHistory", "OauthCustomScope",
    "OauthToken", "OwnerChangeOptionInfo", "PicklistValueInfo",
    "PlatformAction", "PlatformEventUsageMetric",
    "RelationshipDomain", "RelationshipInfo",
    "SearchLayout", "SiteDetail", "UserEntityAccess",
    "UserFieldAccess",
}


def extract_global_describe(sf: Salesforce) -> list[dict]:
    """Get the global describe — list of all sObjects in the org."""
    logger.info("Fetching global describe...")
    result = sf.describe()
    sobjects = result["sobjects"]
    logger.info("Found %d sObjects in org", len(sobjects))
    return sobjects


def filter_queryable_objects(
    sobjects: list[dict], exclude: list[str] | None = None
) -> list[dict]:
    """Filter to objects that are queryable, retrievable, and useful for backup."""
    exclude_set = set(exclude or []) | SKIP_OBJECTS

    filtered = []
    for obj in sobjects:
        name = obj["name"]
        if name in exclude_set:
            continue
        if not obj.get("queryable", False):
            continue
        if not obj.get("retrieveable", False):
            continue
        # Skip feed and history tracking objects
        if name.endswith("Feed") or name.endswith("History"):
            continue
        if name.endswith("Share") and name != "ContentDocumentLink":
            continue
        if name.endswith("ChangeEvent"):
            continue
        filtered.append(obj)

    logger.info("Filtered to %d queryable objects for backup", len(filtered))
    return filtered


def extract_object_describe(sf: Salesforce, object_name: str) -> dict:
    """Get full describe for a single sObject (fields, relationships, picklists)."""
    logger.debug("Describing %s...", object_name)
    sobject = getattr(sf, object_name)
    return sobject.describe()


def extract_all_metadata(
    sf: Salesforce, exclude_objects: list[str] | None = None
) -> tuple[list[dict], dict[str, dict]]:
    """Extract metadata for all queryable objects.

    Returns:
        (global_sobjects, {object_name: full_describe_dict})
    """
    sobjects = extract_global_describe(sf)
    queryable = filter_queryable_objects(sobjects, exclude_objects)

    describes = {}
    total = len(queryable)
    for i, obj in enumerate(queryable, 1):
        name = obj["name"]
        try:
            describes[name] = extract_object_describe(sf, name)
            if i % 50 == 0 or i == total:
                logger.info("Described %d/%d objects", i, total)
        except Exception:
            logger.exception("Failed to describe %s, skipping", name)

    return queryable, describes


def get_field_map(describe: dict) -> dict[str, dict]:
    """Build a {field_name: field_info} map from an object describe."""
    return {f["name"]: f for f in describe.get("fields", [])}


def get_queryable_fields(describe: dict) -> list[str]:
    """Get list of field API names that can be included in a SOQL query."""
    fields = []
    for f in describe.get("fields", []):
        # Skip compound fields (e.g. BillingAddress) — query sub-fields instead
        if f["type"] == "address":
            continue
        if f["type"] == "location":
            continue
        fields.append(f["name"])
    return fields


def get_reference_fields(describe: dict) -> list[dict]:
    """Get lookup/master-detail reference fields for an object."""
    refs = []
    for f in describe.get("fields", []):
        if f["type"] == "reference" and f.get("referenceTo"):
            refs.append({
                "field": f["name"],
                "relationship_name": f.get("relationshipName"),
                "references": f["referenceTo"],
            })
    return refs


def serialize_describe(describe: dict) -> str:
    """Serialize a describe result to JSON for storage."""
    return json.dumps(describe, default=str)
