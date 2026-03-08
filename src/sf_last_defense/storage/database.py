"""SQLite database manager for Salesforce offline backup."""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .schema import CORE_TABLES_DDL, build_create_table_sql

logger = logging.getLogger(__name__)


class BackupDatabase:
    """Manages the SQLite database for offline Salesforce data."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA cache_size=-64000")  # 64MB cache
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self):
        """Create core metadata tables."""
        self.conn.executescript(CORE_TABLES_DDL)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    # ── Object metadata ──

    def upsert_object(self, api_name: str, label: str, key_prefix: str,
                      describe_json: str, record_count: int = 0):
        """Insert or update an object's metadata."""
        self.conn.execute(
            """INSERT INTO _sf_objects (api_name, label, key_prefix, describe_json,
               record_count, last_synced_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(api_name) DO UPDATE SET
               label=excluded.label, key_prefix=excluded.key_prefix,
               describe_json=excluded.describe_json,
               record_count=excluded.record_count,
               last_synced_at=excluded.last_synced_at""",
            (api_name, label, key_prefix, describe_json, record_count),
        )
        self.conn.commit()

    def get_objects(self) -> list[dict]:
        """Get all backed-up objects."""
        rows = self.conn.execute(
            "SELECT api_name, label, key_prefix, record_count, last_synced_at "
            "FROM _sf_objects ORDER BY label"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_object_describe(self, api_name: str) -> dict | None:
        """Get the full describe JSON for an object."""
        row = self.conn.execute(
            "SELECT describe_json FROM _sf_objects WHERE api_name = ?",
            (api_name,),
        ).fetchone()
        if row and row["describe_json"]:
            return json.loads(row["describe_json"])
        return None

    # ── Dynamic data tables ──

    def create_object_table(self, object_name: str, describe: dict):
        """Create a table for a Salesforce object based on its describe."""
        ddl = build_create_table_sql(object_name, describe)
        self.conn.executescript(ddl)
        self.conn.commit()
        logger.debug("Created table for %s", object_name)

    def upsert_records(self, object_name: str, records: list[dict],
                       batch_size: int = 10000):
        """Bulk insert/update records into an object's table."""
        if not records:
            return

        # Get column names from first record
        columns = list(records[0].keys())
        placeholders = ", ".join(["?"] * len(columns))
        col_names = ", ".join(f'"{c}"' for c in columns)

        sql = (
            f'INSERT OR REPLACE INTO "{object_name}" ({col_names}) '
            f"VALUES ({placeholders})"
        )

        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            rows = [tuple(rec.get(c) for c in columns) for rec in batch]
            self.conn.executemany(sql, rows)
            self.conn.commit()

        # Update record count
        count = self.conn.execute(
            f'SELECT COUNT(*) as cnt FROM "{object_name}"'
        ).fetchone()["cnt"]
        self.conn.execute(
            "UPDATE _sf_objects SET record_count = ?, last_synced_at = datetime('now') "
            "WHERE api_name = ?",
            (count, object_name),
        )
        self.conn.commit()

    def delete_records(self, object_name: str, record_ids: list[str]):
        """Delete records by their Salesforce Ids."""
        if not record_ids:
            return
        placeholders = ", ".join(["?"] * len(record_ids))
        self.conn.execute(
            f'DELETE FROM "{object_name}" WHERE "Id" IN ({placeholders})',
            record_ids,
        )
        self.conn.commit()

    def get_records(self, object_name: str, columns: list[str] | None = None,
                    where: str | None = None, order_by: str | None = None,
                    limit: int = 100, offset: int = 0) -> list[dict]:
        """Query records from an object table."""
        col_sql = ", ".join(f'"{c}"' for c in columns) if columns else "*"
        sql = f'SELECT {col_sql} FROM "{object_name}"'
        if where:
            sql += f" WHERE {where}"
        if order_by:
            sql += f" ORDER BY {order_by}"
        sql += f" LIMIT {limit} OFFSET {offset}"

        try:
            rows = self.conn.execute(sql).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.OperationalError:
            logger.warning("Query failed for %s: %s", object_name, sql)
            return []

    def get_record(self, object_name: str, record_id: str) -> dict | None:
        """Get a single record by Id."""
        row = self.conn.execute(
            f'SELECT * FROM "{object_name}" WHERE "Id" = ?',
            (record_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_record_count(self, object_name: str, where: str | None = None) -> int:
        """Get record count for an object, optionally filtered."""
        sql = f'SELECT COUNT(*) as cnt FROM "{object_name}"'
        if where:
            sql += f" WHERE {where}"
        try:
            return self.conn.execute(sql).fetchone()["cnt"]
        except sqlite3.OperationalError:
            return 0

    # ── Layouts ──

    def upsert_layout(self, layout_id: str, object_name: str,
                      layout_json: str, record_type_ids: str | None = None):
        self.conn.execute(
            """INSERT INTO _sf_layouts (id, object_name, layout_json, record_type_ids)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               layout_json=excluded.layout_json,
               record_type_ids=excluded.record_type_ids""",
            (layout_id, object_name, layout_json, record_type_ids),
        )
        self.conn.commit()

    def get_layouts(self, object_name: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM _sf_layouts WHERE object_name = ?",
            (object_name,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_default_layout(self, object_name: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_layouts WHERE object_name = ? LIMIT 1",
            (object_name,),
        ).fetchone()
        return dict(row) if row else None

    # ── List views ──

    def upsert_list_view(self, view_id: str, object_name: str, label: str,
                         developer_name: str, columns_json: str,
                         filter_json: str | None, order_by_json: str | None,
                         soql_compatible: bool):
        self.conn.execute(
            """INSERT INTO _sf_list_views
               (id, object_name, label, developer_name, columns_json,
                filter_json, order_by_json, soql_compatible)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               label=excluded.label, columns_json=excluded.columns_json,
               filter_json=excluded.filter_json,
               order_by_json=excluded.order_by_json""",
            (view_id, object_name, label, developer_name, columns_json,
             filter_json, order_by_json, int(soql_compatible)),
        )
        self.conn.commit()

    def get_list_views(self, object_name: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM _sf_list_views WHERE object_name = ? ORDER BY label",
            (object_name,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_list_view(self, view_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_list_views WHERE id = ?", (view_id,),
        ).fetchone()
        return dict(row) if row else None

    # ── Reports & Dashboards ──

    def upsert_report(self, report_id: str, name: str, report_type: str,
                      folder_name: str, describe_json: str):
        self.conn.execute(
            """INSERT INTO _sf_reports (id, name, report_type, folder_name, describe_json)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               name=excluded.name, describe_json=excluded.describe_json""",
            (report_id, name, report_type, folder_name, describe_json),
        )
        self.conn.commit()

    def get_reports(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, name, report_type, folder_name FROM _sf_reports ORDER BY name"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_report(self, report_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_reports WHERE id = ?", (report_id,),
        ).fetchone()
        return dict(row) if row else None

    def upsert_dashboard(self, dash_id: str, name: str, folder_name: str,
                         components_json: str):
        self.conn.execute(
            """INSERT INTO _sf_dashboards (id, name, folder_name, components_json)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               name=excluded.name, components_json=excluded.components_json""",
            (dash_id, name, folder_name, components_json),
        )
        self.conn.commit()

    def get_dashboards(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, name, folder_name FROM _sf_dashboards ORDER BY name"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_dashboard(self, dash_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_dashboards WHERE id = ?", (dash_id,),
        ).fetchone()
        return dict(row) if row else None

    # ── Files ──

    def upsert_file_metadata(self, object_name: str, record_id: str,
                             parent_id: str | None, filename: str,
                             content_type: str, size: int, file_path: str):
        self.conn.execute(
            """INSERT INTO _sf_files
               (object_name, record_id, parent_id, filename, content_type, size, file_path)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(object_name, record_id) DO UPDATE SET
               filename=excluded.filename, file_path=excluded.file_path,
               size=excluded.size""",
            (object_name, record_id, parent_id, filename, content_type,
             size, file_path),
        )
        self.conn.commit()

    def get_files_for_record(self, parent_id: str) -> list[dict]:
        """Get all files attached to a record (as parent)."""
        rows = self.conn.execute(
            "SELECT * FROM _sf_files WHERE parent_id = ?",
            (parent_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_file(self, object_name: str, record_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_files WHERE object_name = ? AND record_id = ?",
            (object_name, record_id),
        ).fetchone()
        return dict(row) if row else None

    # ── Full-text search ──

    def index_record_for_search(self, object_name: str, record_id: str,
                                searchable_text: str):
        """Add a record to the FTS search index."""
        self.conn.execute(
            "INSERT INTO _sf_search (object_name, record_id, searchable_text) "
            "VALUES (?, ?, ?)",
            (object_name, record_id, searchable_text),
        )

    def rebuild_search_index(self, object_name: str, describe: dict):
        """Rebuild FTS index for an object from its data table."""
        # Find text-like fields to index
        text_fields = []
        for f in describe.get("fields", []):
            if f["type"] in ("string", "textarea", "email", "url", "phone",
                             "picklist", "id"):
                text_fields.append(f["name"])

        if not text_fields:
            return

        # Remove existing entries for this object
        self.conn.execute(
            "DELETE FROM _sf_search WHERE object_name = ?",
            (object_name,),
        )

        # Build searchable text from key fields
        col_sql = ", ".join(f'"{c}"' for c in text_fields[:10])  # Limit to 10 fields
        try:
            rows = self.conn.execute(
                f'SELECT "Id", {col_sql} FROM "{object_name}"'
            ).fetchall()
        except sqlite3.OperationalError:
            return

        for row in rows:
            row_dict = dict(row)
            record_id = row_dict.pop("Id")
            text_parts = [str(v) for v in row_dict.values() if v is not None]
            searchable = " ".join(text_parts)
            if searchable.strip():
                self.conn.execute(
                    "INSERT INTO _sf_search (object_name, record_id, searchable_text) "
                    "VALUES (?, ?, ?)",
                    (object_name, record_id, searchable),
                )

        self.conn.commit()
        logger.debug("Indexed %d records for search in %s", len(rows), object_name)

    def search(self, query: str, limit: int = 50) -> list[dict]:
        """Full-text search across all objects."""
        rows = self.conn.execute(
            "SELECT object_name, record_id, "
            "snippet(_sf_search, 2, '<mark>', '</mark>', '...', 32) as snippet "
            "FROM _sf_search WHERE searchable_text MATCH ? "
            "ORDER BY rank LIMIT ?",
            (query, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Sync state ──

    def get_sync_state(self, object_name: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM _sf_sync_state WHERE object_name = ?",
            (object_name,),
        ).fetchone()
        return dict(row) if row else None

    def update_sync_state(self, object_name: str, timestamp: str,
                          sync_type: str, records_synced: int):
        now = datetime.now(timezone.utc).isoformat()
        self.conn.execute(
            """INSERT INTO _sf_sync_state
               (object_name, last_sync_timestamp, last_full_sync, sync_type, records_synced)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(object_name) DO UPDATE SET
               last_sync_timestamp=excluded.last_sync_timestamp,
               sync_type=excluded.sync_type,
               records_synced=excluded.records_synced,
               last_full_sync=CASE WHEN excluded.sync_type='full'
                   THEN excluded.last_sync_timestamp
                   ELSE last_full_sync END""",
            (object_name, timestamp, now if sync_type == "full" else None,
             sync_type, records_synced),
        )
        self.conn.commit()

    def log_sync(self, sync_type: str, status: str, objects_synced: int,
                 records_synced: int, errors: str | None = None) -> int:
        cur = self.conn.execute(
            """INSERT INTO _sf_sync_log
               (sync_type, status, objects_synced, records_synced, errors, completed_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))""",
            (sync_type, status, objects_synced, records_synced, errors),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_sync_history(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM _sf_sync_log ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Stats ──

    def get_db_stats(self) -> dict:
        """Get overall backup statistics."""
        objects = self.conn.execute(
            "SELECT COUNT(*) as cnt FROM _sf_objects"
        ).fetchone()["cnt"]
        total_records = self.conn.execute(
            "SELECT COALESCE(SUM(record_count), 0) as cnt FROM _sf_objects"
        ).fetchone()["cnt"]
        files = self.conn.execute(
            "SELECT COUNT(*) as cnt FROM _sf_files"
        ).fetchone()["cnt"]
        last_sync = self.conn.execute(
            "SELECT MAX(completed_at) as ts FROM _sf_sync_log WHERE status='success'"
        ).fetchone()["ts"]
        db_size = Path(self.db_path).stat().st_size if Path(self.db_path).exists() else 0

        return {
            "objects": objects,
            "total_records": total_records,
            "files": files,
            "last_sync": last_sync,
            "db_size_mb": round(db_size / (1024 * 1024), 1),
        }
