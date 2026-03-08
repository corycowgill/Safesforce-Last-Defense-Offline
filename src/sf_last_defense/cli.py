"""CLI interface for Salesforce Last Defense Offline."""

import logging
import sys
from pathlib import Path

import click

from .config import load_config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("sf_last_defense")


@click.group()
@click.option("--config", "-c", "config_path", default=None,
              help="Path to config.yaml file")
@click.option("--verbose", "-v", is_flag=True, help="Enable debug logging")
@click.pass_context
def cli(ctx, config_path, verbose):
    """Salesforce Last Defense Offline - Emergency backup and viewer."""
    if verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


def _get_config(ctx):
    return load_config(ctx.obj.get("config_path"))


# ── Setup ──

@cli.command()
@click.pass_context
def setup(ctx):
    """Interactive setup: configure connection and test authentication."""
    try:
        config = _get_config(ctx)
    except FileNotFoundError:
        click.echo("No config.yaml found. Let's create one.")
        _create_config_interactive()
        config = load_config("config.yaml")

    click.echo(f"Testing connection to {config.salesforce.login_url}...")
    click.echo(f"  Username: {config.salesforce.username}")
    click.echo(f"  Consumer Key: {config.salesforce.consumer_key[:20]}...")

    try:
        from .auth import authenticate
        sf = authenticate(config)
        org_info = sf.restful("limits")
        click.echo(click.style("Authentication successful!", fg="green"))
        click.echo(f"  Instance: {sf.sf_instance}")

        # Show API limits
        daily = org_info.get("DailyApiRequests", {})
        click.echo(
            f"  API Requests: {daily.get('Remaining', '?')}"
            f"/{daily.get('Max', '?')} remaining"
        )
    except Exception as e:
        click.echo(click.style(f"Authentication failed: {e}", fg="red"))
        sys.exit(1)

    # Ensure backup directory exists
    Path(config.backup.directory).mkdir(parents=True, exist_ok=True)
    click.echo(f"  Backup directory: {config.backup.directory}")
    click.echo("\nSetup complete. Run 'sf-backup backup full' to start your first backup.")


def _create_config_interactive():
    """Create config.yaml interactively."""
    login_url = click.prompt("Salesforce login URL",
                             default="https://login.salesforce.com")
    consumer_key = click.prompt("Connected App Consumer Key")
    username = click.prompt("Salesforce username")
    key_path = click.prompt("Path to JWT private key", default="./server.key")
    backup_dir = click.prompt("Backup directory", default="./backups")

    config_content = f"""salesforce:
  login_url: "{login_url}"
  consumer_key: "{consumer_key}"
  username: "{username}"
  private_key_path: "{key_path}"
  api_version: "62.0"

backup:
  directory: "{backup_dir}"
  max_file_workers: 4
  insert_batch_size: 10000

sync:
  incremental_cron: "0 * * * *"
  metadata_cron: "0 2 * * *"
  enabled: false

viewer:
  host: "127.0.0.1"
  port: 5000
  page_size: 100
"""
    Path("config.yaml").write_text(config_content)
    click.echo(click.style("Created config.yaml", fg="green"))


# ── Backup ──

@cli.group()
def backup():
    """Backup commands."""
    pass


@backup.command("full")
@click.pass_context
def backup_full(ctx):
    """Run a full backup (metadata + data + documents)."""
    config = _get_config(ctx)
    click.echo("Starting full backup...")

    from .auth import authenticate
    from .extract.orchestrator import run_full_backup
    from .storage.database import BackupDatabase

    sf = authenticate(config)
    db_path = f"{config.backup.directory}/salesforce_backup.db"
    Path(config.backup.directory).mkdir(parents=True, exist_ok=True)

    with BackupDatabase(db_path) as db:
        summary = run_full_backup(sf, db, config)

    click.echo("\n" + "=" * 60)
    click.echo(click.style("BACKUP COMPLETE", fg="green", bold=True))
    click.echo(f"  Status:      {summary['status']}")
    click.echo(f"  Objects:     {summary['objects_synced']}")
    click.echo(f"  Records:     {summary['total_records']:,}")
    click.echo(f"  Layouts:     {summary['layouts']}")
    click.echo(f"  List Views:  {summary['list_views']}")
    click.echo(f"  Reports:     {summary['reports']}")
    click.echo(f"  Dashboards:  {summary['dashboards']}")
    click.echo(f"  Files:       {summary.get('files', {})}")
    click.echo(f"  Time:        {summary['elapsed_seconds']}s")

    if summary.get("errors"):
        click.echo(click.style(f"\n  Errors ({len(summary['errors'])}):", fg="yellow"))
        for err in summary["errors"][:10]:
            click.echo(f"    - {err}")

    click.echo(f"\nDatabase: {db_path}")


@backup.command("metadata")
@click.pass_context
def backup_metadata(ctx):
    """Backup only metadata and layouts (no record data)."""
    config = _get_config(ctx)
    click.echo("Starting metadata backup...")

    from .auth import authenticate
    from .extract.orchestrator import run_metadata_backup
    from .storage.database import BackupDatabase

    sf = authenticate(config)
    db_path = f"{config.backup.directory}/salesforce_backup.db"
    Path(config.backup.directory).mkdir(parents=True, exist_ok=True)

    with BackupDatabase(db_path) as db:
        summary = run_metadata_backup(sf, db, config)

    click.echo(click.style("Metadata backup complete!", fg="green"))
    click.echo(f"  Objects:     {summary['objects']}")
    click.echo(f"  Layouts:     {summary['layouts']}")
    click.echo(f"  List Views:  {summary['list_views']}")
    click.echo(f"  Reports:     {summary['reports']}")
    click.echo(f"  Dashboards:  {summary['dashboards']}")
    click.echo(f"  Time:        {summary['elapsed_seconds']}s")


# ── Sync ──

@cli.group()
def sync():
    """Incremental sync commands."""
    pass


@sync.command("run")
@click.pass_context
def sync_run(ctx):
    """Run one incremental sync cycle."""
    config = _get_config(ctx)
    click.echo("Running incremental sync...")

    from .auth import authenticate
    from .sync.incremental import run_incremental_sync
    from .storage.database import BackupDatabase

    sf = authenticate(config)
    db_path = f"{config.backup.directory}/salesforce_backup.db"

    with BackupDatabase(db_path) as db:
        summary = run_incremental_sync(sf, db, config)

    click.echo(click.style("Incremental sync complete!", fg="green"))
    click.echo(f"  Objects synced:    {summary['objects_synced']}")
    click.echo(f"  Records updated:   {summary['records_updated']:,}")
    click.echo(f"  Records deleted:   {summary['records_deleted']:,}")
    click.echo(f"  Time:              {summary['elapsed_seconds']}s")

    if summary.get("errors"):
        click.echo(click.style(f"\n  Errors ({len(summary['errors'])}):", fg="yellow"))
        for err in summary["errors"][:10]:
            click.echo(f"    - {err}")


@sync.command("start")
@click.pass_context
def sync_start(ctx):
    """Start the scheduled sync daemon."""
    config = _get_config(ctx)

    from .sync.state import is_sync_running
    if is_sync_running(config.backup.directory):
        click.echo(click.style("Sync daemon is already running.", fg="yellow"))
        sys.exit(1)

    click.echo(f"Starting sync daemon...")
    click.echo(f"  Incremental: {config.sync.incremental_cron}")
    click.echo(f"  Metadata:    {config.sync.metadata_cron}")
    click.echo("Press Ctrl+C to stop.")

    from .sync.scheduler import start_scheduler
    start_scheduler(config)


@sync.command("stop")
@click.pass_context
def sync_stop(ctx):
    """Stop the sync daemon."""
    config = _get_config(ctx)

    from .sync.state import get_pid_file
    import os
    import signal

    pid_file = get_pid_file(config.backup.directory)
    if not pid_file.exists():
        click.echo("No sync daemon running.")
        return

    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, signal.SIGTERM)
        click.echo(click.style(f"Sent stop signal to sync daemon (PID {pid})", fg="green"))
    except ProcessLookupError:
        click.echo("Sync daemon is not running (stale PID file removed).")
        pid_file.unlink(missing_ok=True)
    except Exception as e:
        click.echo(click.style(f"Error stopping daemon: {e}", fg="red"))


# ── Viewer ──

@cli.command()
@click.option("--host", "-h", default=None, help="Host to bind to")
@click.option("--port", "-p", default=None, type=int, help="Port to listen on")
@click.pass_context
def viewer(ctx, host, port):
    """Start the offline web viewer."""
    config = _get_config(ctx)
    db_path = f"{config.backup.directory}/salesforce_backup.db"

    if not Path(db_path).exists():
        click.echo(click.style(
            "No backup database found. Run 'sf-backup backup full' first.",
            fg="red",
        ))
        sys.exit(1)

    host = host or config.viewer.host
    port = port or config.viewer.port

    from .viewer.app import create_app
    app = create_app(config)

    click.echo(f"Starting offline viewer at http://{host}:{port}")
    click.echo("Press Ctrl+C to stop.\n")
    app.run(host=host, port=port, debug=False)


# ── Status ──

@cli.command()
@click.pass_context
def status(ctx):
    """Show backup status and statistics."""
    config = _get_config(ctx)
    db_path = f"{config.backup.directory}/salesforce_backup.db"

    if not Path(db_path).exists():
        click.echo("No backup database found.")
        click.echo(f"Expected at: {db_path}")
        click.echo("Run 'sf-backup backup full' to create your first backup.")
        return

    from .storage.database import BackupDatabase
    from .storage.files import get_files_size

    with BackupDatabase(db_path) as db:
        stats = db.get_db_stats()
        history = db.get_sync_history(limit=5)
        objects = db.get_objects()

    files_size = get_files_size(config.backup.directory)

    click.echo("=" * 60)
    click.echo(click.style("SALESFORCE LAST DEFENSE - BACKUP STATUS", bold=True))
    click.echo("=" * 60)
    click.echo(f"  Database:       {db_path}")
    click.echo(f"  DB Size:        {stats['db_size_mb']} MB")
    click.echo(f"  Files Size:     {files_size / (1024*1024):.1f} MB")
    click.echo(f"  Objects:        {stats['objects']}")
    click.echo(f"  Total Records:  {stats['total_records']:,}")
    click.echo(f"  Files:          {stats['files']}")
    click.echo(f"  Last Sync:      {stats['last_sync'] or 'Never'}")

    if objects:
        click.echo(f"\n  Top objects by record count:")
        sorted_objs = sorted(objects, key=lambda o: o.get("record_count", 0),
                             reverse=True)
        for obj in sorted_objs[:10]:
            click.echo(
                f"    {obj['label']:30s}  {obj.get('record_count', 0):>10,}  "
                f"({obj['api_name']})"
            )

    if history:
        click.echo(f"\n  Recent sync history:")
        for h in history:
            status_icon = "OK" if h["status"] == "success" else "!!"
            click.echo(
                f"    [{status_icon}] {h.get('completed_at', '?'):20s}  "
                f"{h['sync_type']:12s}  {h.get('records_synced', 0):>8,} records"
            )


# ── Verify ──

@cli.command()
@click.pass_context
def verify(ctx):
    """Verify backup integrity."""
    config = _get_config(ctx)
    db_path = f"{config.backup.directory}/salesforce_backup.db"

    if not Path(db_path).exists():
        click.echo(click.style("No backup database found.", fg="red"))
        sys.exit(1)

    from .storage.database import BackupDatabase

    click.echo("Verifying backup integrity...")
    issues = []

    with BackupDatabase(db_path) as db:
        # Check database integrity
        result = db.conn.execute("PRAGMA integrity_check").fetchone()
        if result[0] != "ok":
            issues.append(f"Database integrity check failed: {result[0]}")
            click.echo(click.style("  Database integrity: FAILED", fg="red"))
        else:
            click.echo(click.style("  Database integrity: OK", fg="green"))

        # Check object tables exist and have data
        objects = db.get_objects()
        empty_objects = []
        for obj in objects:
            if (obj.get("record_count") or 0) == 0:
                empty_objects.append(obj["api_name"])

        click.echo(f"  Objects with data: {len(objects) - len(empty_objects)}/{len(objects)}")
        if empty_objects:
            click.echo(f"  Empty objects: {', '.join(empty_objects[:5])}")
            if len(empty_objects) > 5:
                click.echo(f"    ... and {len(empty_objects) - 5} more")

        # Check file integrity
        files = db.conn.execute("SELECT * FROM _sf_files").fetchall()
        missing_files = 0
        for f in files:
            if not Path(f["file_path"]).exists():
                missing_files += 1

        if missing_files:
            issues.append(f"{missing_files} files referenced but missing from disk")
            click.echo(click.style(
                f"  Files on disk: {len(files) - missing_files}/{len(files)} "
                f"({missing_files} missing)", fg="yellow"
            ))
        else:
            click.echo(click.style(f"  Files on disk: {len(files)}/{len(files)} OK", fg="green"))

    if issues:
        click.echo(click.style(f"\n{len(issues)} issue(s) found.", fg="yellow"))
    else:
        click.echo(click.style("\nBackup verification passed!", fg="green"))


if __name__ == "__main__":
    cli()
