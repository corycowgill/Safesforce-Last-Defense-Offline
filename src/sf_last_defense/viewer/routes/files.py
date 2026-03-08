"""Routes for file/document serving."""

from pathlib import Path

from flask import Blueprint, current_app, send_file, abort

from ...storage.database import BackupDatabase

files_bp = Blueprint("files", __name__)


@files_bp.route("/files/<object_name>/<record_id>")
def download_file(object_name, record_id):
    """Serve a downloaded file from local storage."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    file_meta = db.get_file(object_name, record_id)
    db.close()

    if not file_meta:
        abort(404, "File not found in backup")

    file_path = Path(file_meta["file_path"])
    if not file_path.exists():
        abort(404, "File exists in metadata but not on disk")

    return send_file(
        file_path,
        download_name=file_meta.get("filename", file_path.name),
        as_attachment=False,
    )


@files_bp.route("/files/<object_name>/<record_id>/download")
def force_download(object_name, record_id):
    """Force download a file as attachment."""
    db = BackupDatabase(current_app.config["DB_PATH"])
    file_meta = db.get_file(object_name, record_id)
    db.close()

    if not file_meta:
        abort(404, "File not found in backup")

    file_path = Path(file_meta["file_path"])
    if not file_path.exists():
        abort(404, "File exists in metadata but not on disk")

    return send_file(
        file_path,
        download_name=file_meta.get("filename", file_path.name),
        as_attachment=True,
    )
