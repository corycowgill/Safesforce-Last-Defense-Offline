"""File storage utilities for downloaded Salesforce documents."""

import mimetypes
from pathlib import Path


def get_file_path(backup_dir: str, object_name: str, record_id: str,
                  filename: str) -> Path:
    """Get the storage path for a downloaded file."""
    return Path(backup_dir) / "files" / object_name / record_id / filename


def guess_content_type(filename: str) -> str:
    """Guess MIME type from filename."""
    content_type, _ = mimetypes.guess_type(filename)
    return content_type or "application/octet-stream"


def get_files_size(backup_dir: str) -> int:
    """Get total size of all downloaded files in bytes."""
    files_dir = Path(backup_dir) / "files"
    if not files_dir.exists():
        return 0
    return sum(f.stat().st_size for f in files_dir.rglob("*") if f.is_file())
