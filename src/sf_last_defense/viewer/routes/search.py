"""Routes for global search."""

from flask import Blueprint, current_app, render_template, request

from ...storage.database import BackupDatabase

search_bp = Blueprint("search", __name__)


@search_bp.route("/search")
def search():
    """Global full-text search across all objects."""
    query = request.args.get("q", "").strip()
    results = []
    grouped = {}

    if query:
        db = BackupDatabase(current_app.config["DB_PATH"])
        # Prepare FTS query — wrap in quotes for exact phrase or add * for prefix
        fts_query = query
        if " " not in query:
            fts_query = f"{query}*"

        try:
            results = db.search(fts_query, limit=100)
        except Exception:
            # Fall back to simpler query if FTS syntax is invalid
            try:
                results = db.search(f'"{query}"', limit=100)
            except Exception:
                results = []

        # Group results by object
        for r in results:
            obj = r["object_name"]
            if obj not in grouped:
                grouped[obj] = []
            grouped[obj].append(r)

        # Get object labels
        objects = db.get_objects()
        obj_labels = {o["api_name"]: o["label"] for o in objects}
        for obj_name in grouped:
            for r in grouped[obj_name]:
                r["object_label"] = obj_labels.get(obj_name, obj_name)

        db.close()

    return render_template(
        "search.html",
        query=query,
        results=results,
        grouped=grouped,
        total=len(results),
    )
