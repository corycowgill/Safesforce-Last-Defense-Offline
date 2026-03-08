"""Flask application factory for the offline Salesforce viewer."""

import json
import logging
from pathlib import Path

from flask import Flask

from ..config import AppConfig
from ..storage.database import BackupDatabase

logger = logging.getLogger(__name__)


def create_app(config: AppConfig) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).parent / "templates"),
        static_folder=str(Path(__file__).parent / "static"),
    )

    app.config["APP_CONFIG"] = config
    db_path = f"{config.backup.directory}/salesforce_backup.db"
    app.config["DB_PATH"] = db_path
    app.config["BACKUP_DIR"] = config.backup.directory
    app.config["PAGE_SIZE"] = config.viewer.page_size

    # Template helpers
    @app.template_filter("from_json")
    def from_json_filter(value):
        if value:
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                pass
        return value

    @app.template_filter("file_size")
    def file_size_filter(size):
        if not size:
            return "0 B"
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"

    @app.context_processor
    def inject_nav():
        """Inject object list into all templates for navigation."""
        try:
            db = BackupDatabase(app.config["DB_PATH"])
            objects = db.get_objects()
            stats = db.get_db_stats()
            db.close()
        except Exception:
            objects = []
            stats = {}
        return {"nav_objects": objects, "db_stats": stats}

    # Register blueprints
    from .routes.objects import objects_bp
    from .routes.records import records_bp
    from .routes.search import search_bp
    from .routes.reports import reports_bp
    from .routes.files import files_bp

    app.register_blueprint(objects_bp)
    app.register_blueprint(records_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(files_bp)

    return app
