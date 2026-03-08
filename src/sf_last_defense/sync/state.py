"""Sync state management utilities."""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def get_pid_file(backup_dir: str) -> Path:
    """Get the path to the sync daemon PID file."""
    return Path(backup_dir) / ".sync.pid"


def is_sync_running(backup_dir: str) -> bool:
    """Check if a sync daemon is currently running."""
    pid_file = get_pid_file(backup_dir)
    if not pid_file.exists():
        return False

    try:
        pid = int(pid_file.read_text().strip())
        # Check if process is alive
        import os
        os.kill(pid, 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        # Stale PID file
        pid_file.unlink(missing_ok=True)
        return False


def write_pid(backup_dir: str):
    """Write current process PID to the PID file."""
    import os
    pid_file = get_pid_file(backup_dir)
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text(str(os.getpid()))


def remove_pid(backup_dir: str):
    """Remove the PID file."""
    get_pid_file(backup_dir).unlink(missing_ok=True)
