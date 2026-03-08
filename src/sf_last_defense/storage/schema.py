"""SQLite schema definitions for Salesforce offline backup."""

CORE_TABLES_DDL = """
-- Registry of all backed-up Salesforce objects
CREATE TABLE IF NOT EXISTS _sf_objects (
    api_name TEXT PRIMARY KEY,
    label TEXT,
    key_prefix TEXT,
    describe_json TEXT,
    record_count INTEGER DEFAULT 0,
    last_synced_at TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

-- Page layout metadata
CREATE TABLE IF NOT EXISTS _sf_layouts (
    id TEXT PRIMARY KEY,
    object_name TEXT NOT NULL,
    layout_json TEXT,
    record_type_ids TEXT,
    FOREIGN KEY (object_name) REFERENCES _sf_objects(api_name)
);
CREATE INDEX IF NOT EXISTS idx_layouts_object ON _sf_layouts(object_name);

-- List view definitions
CREATE TABLE IF NOT EXISTS _sf_list_views (
    id TEXT PRIMARY KEY,
    object_name TEXT NOT NULL,
    label TEXT,
    developer_name TEXT,
    columns_json TEXT,
    filter_json TEXT,
    order_by_json TEXT,
    soql_compatible INTEGER DEFAULT 0,
    FOREIGN KEY (object_name) REFERENCES _sf_objects(api_name)
);
CREATE INDEX IF NOT EXISTS idx_listviews_object ON _sf_list_views(object_name);

-- Report definitions
CREATE TABLE IF NOT EXISTS _sf_reports (
    id TEXT PRIMARY KEY,
    name TEXT,
    report_type TEXT,
    folder_name TEXT,
    describe_json TEXT
);

-- Dashboard definitions
CREATE TABLE IF NOT EXISTS _sf_dashboards (
    id TEXT PRIMARY KEY,
    name TEXT,
    folder_name TEXT,
    components_json TEXT
);

-- File/blob metadata
CREATE TABLE IF NOT EXISTS _sf_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    object_name TEXT NOT NULL,
    record_id TEXT NOT NULL,
    parent_id TEXT,
    filename TEXT,
    content_type TEXT,
    size INTEGER DEFAULT 0,
    file_path TEXT NOT NULL,
    downloaded_at TEXT DEFAULT (datetime('now')),
    UNIQUE(object_name, record_id)
);
CREATE INDEX IF NOT EXISTS idx_files_parent ON _sf_files(parent_id);
CREATE INDEX IF NOT EXISTS idx_files_record ON _sf_files(object_name, record_id);

-- Sync state tracking
CREATE TABLE IF NOT EXISTS _sf_sync_state (
    object_name TEXT PRIMARY KEY,
    last_sync_timestamp TEXT,
    last_full_sync TEXT,
    sync_type TEXT,
    records_synced INTEGER DEFAULT 0,
    FOREIGN KEY (object_name) REFERENCES _sf_objects(api_name)
);

-- Sync log
CREATE TABLE IF NOT EXISTS _sf_sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT DEFAULT (datetime('now')),
    completed_at TEXT,
    sync_type TEXT,
    status TEXT,
    objects_synced INTEGER DEFAULT 0,
    records_synced INTEGER DEFAULT 0,
    errors TEXT
);

-- Full-text search index
CREATE VIRTUAL TABLE IF NOT EXISTS _sf_search USING fts5(
    object_name,
    record_id,
    searchable_text,
    content='',
    tokenize='unicode61'
);
"""

# Mapping from Salesforce field types to SQLite column types
SF_TO_SQLITE_TYPE = {
    "string": "TEXT",
    "textarea": "TEXT",
    "picklist": "TEXT",
    "multipicklist": "TEXT",
    "combobox": "TEXT",
    "reference": "TEXT",
    "id": "TEXT",
    "url": "TEXT",
    "email": "TEXT",
    "phone": "TEXT",
    "encryptedstring": "TEXT",
    "base64": "TEXT",
    "date": "TEXT",
    "datetime": "TEXT",
    "time": "TEXT",
    "double": "REAL",
    "currency": "REAL",
    "percent": "REAL",
    "int": "INTEGER",
    "long": "INTEGER",
    "boolean": "INTEGER",
    "anyType": "TEXT",
    "address": "TEXT",
    "location": "TEXT",
    "complexvalue": "TEXT",
}


def build_create_table_sql(object_name: str, describe: dict) -> str:
    """Build CREATE TABLE statement for a Salesforce object."""
    columns = []
    indexes = []

    for field in describe.get("fields", []):
        fname = field["name"]
        ftype = field.get("type", "string")

        # Skip compound fields
        if ftype in ("address", "location"):
            continue

        sqlite_type = SF_TO_SQLITE_TYPE.get(ftype, "TEXT")

        if fname == "Id":
            columns.append(f'    "{fname}" {sqlite_type} PRIMARY KEY')
        else:
            columns.append(f'    "{fname}" {sqlite_type}')

        # Index reference fields for relationship queries
        if ftype == "reference":
            indexes.append(
                f'CREATE INDEX IF NOT EXISTS "idx_{object_name}_{fname}" '
                f'ON "{object_name}"("{fname}");'
            )

    # Index SystemModstamp for incremental sync
    field_names = {f["name"] for f in describe.get("fields", [])}
    if "SystemModstamp" in field_names:
        indexes.append(
            f'CREATE INDEX IF NOT EXISTS "idx_{object_name}_SystemModstamp" '
            f'ON "{object_name}"("SystemModstamp");'
        )
    if "Name" in field_names:
        indexes.append(
            f'CREATE INDEX IF NOT EXISTS "idx_{object_name}_Name" '
            f'ON "{object_name}"("Name");'
        )

    col_sql = ",\n".join(columns)
    create = f'CREATE TABLE IF NOT EXISTS "{object_name}" (\n{col_sql}\n);'

    return create + "\n" + "\n".join(indexes)
