# Salesforce Last Defense Offline

Emergency offline backup and viewer for Salesforce data. Designed as a last-resort tool for catastrophic scenarios where internet access and all Salesforce regions are unavailable.

Unlike standard Salesforce backup tools that export raw CSVs or require online access, this tool:

- **Downloads everything**: metadata, record data, documents, page layouts, list views, reports, and dashboards
- **Stores locally**: all data in a single SQLite database with files on disk
- **Recreates the UI**: browse your data through a local web viewer that renders page layouts, list views, and reports
- **Stays current**: incremental sync (hourly/nightly) pulls only changes — no full re-download needed
- **Works air-gapped**: once synced, the viewer works with zero internet connectivity

## Quick Start

### 1. Prerequisites

- Python 3.10+
- A Salesforce Connected App configured for JWT Bearer flow

### 2. Install

```bash
pip install -e .
```

### 3. Configure

```bash
cp config.example.yaml config.yaml
# Edit config.yaml with your Salesforce credentials
```

### 4. Test Connection

```bash
sf-backup setup
```

### 5. Run First Backup

```bash
sf-backup backup full
```

### 6. Browse Offline

```bash
sf-backup viewer
# Open http://127.0.0.1:5000 in your browser
```

## Salesforce Connected App Setup

To use JWT authentication, you need a Connected App in your Salesforce org:

1. **Generate a certificate/key pair:**
   ```bash
   openssl genrsa -out server.key 2048
   openssl req -new -x509 -key server.key -out server.crt -days 3650
   ```

2. **Create Connected App in Salesforce:**
   - Setup > App Manager > New Connected App
   - Enable OAuth Settings
   - Callback URL: `https://login.salesforce.com/services/oauth2/callback`
   - Selected OAuth Scopes: `api`, `refresh_token`, `offline_access`
   - Check "Use digital signatures" and upload `server.crt`
   - Save

3. **Pre-authorize the Connected App:**
   - Setup > Manage Connected Apps > your app > Edit Policies
   - Permitted Users: "Admin approved users are pre-authorized"
   - Add your user's Profile or Permission Set

4. **Configure `config.yaml`:**
   ```yaml
   salesforce:
     login_url: "https://login.salesforce.com"
     consumer_key: "YOUR_CONSUMER_KEY_FROM_CONNECTED_APP"
     username: "admin@yourorg.com"
     private_key_path: "./server.key"
   ```

## CLI Commands

| Command | Description |
|---------|-------------|
| `sf-backup setup` | Interactive setup and connection test |
| `sf-backup backup full` | Full backup (metadata + data + documents) |
| `sf-backup backup metadata` | Backup only metadata and layouts |
| `sf-backup sync run` | Run one incremental sync cycle |
| `sf-backup sync start` | Start scheduled sync daemon |
| `sf-backup sync stop` | Stop the sync daemon |
| `sf-backup viewer` | Start the offline web viewer |
| `sf-backup status` | Show backup statistics |
| `sf-backup verify` | Verify backup integrity |

### Common Options

- `--config / -c PATH` — Specify config file (default: `config.yaml`)
- `--verbose / -v` — Enable debug logging
- `--host / -h` — Viewer host (default: `127.0.0.1`)
- `--port / -p` — Viewer port (default: `5000`)

## How It Works

### Data Extraction

1. **Metadata**: Uses `describe()` API to get all object definitions, field types, relationships, and picklist values
2. **Page Layouts**: Extracts layout sections, field placements, and related lists via sObject Layouts API
3. **List Views**: Retrieves column definitions and filter criteria for each list view
4. **Record Data**: Uses **Bulk API 2.0** for large objects (>2000 records) and REST API for smaller ones
5. **Documents**: Downloads Attachments, ContentVersions, and Documents with parallel workers
6. **Reports/Dashboards**: Extracts report definitions for offline re-execution

### Local Storage

- **SQLite database** with one table per Salesforce object (real SQL columns, not key-value)
- **FTS5 full-text search** index across all text fields
- **Files on disk** under `backups/files/` (keeps the database lean)
- Indexes on Id, Name, SystemModstamp, and all reference/lookup fields

### Incremental Sync

- Queries `SystemModstamp > {last_sync}` to find changed records
- Uses Salesforce `getDeleted()` API to detect deletions
- Updates only changed records (UPSERT) and removes deleted ones
- Configurable schedule via cron expressions in `config.yaml`

### Offline Viewer

- Flask web app serving bundled Bootstrap CSS/JS (no CDN needed)
- **Object browser**: paginated tables with sorting
- **List views**: recreated from Salesforce list view metadata with filtering
- **Record detail**: layout-driven display with sections, field labels, and type-aware rendering
- **Related lists**: child records shown based on layout or relationship metadata
- **Global search**: FTS5-powered search across all objects
- **Reports**: best-effort re-execution of report definitions against local data
- **File viewer**: serve downloaded attachments and documents

## Architecture

```
sf-backup CLI
    |
    +-- auth.py .................. JWT Bearer Token authentication
    +-- extract/
    |   +-- metadata.py ......... Object/field describe extraction
    |   +-- layouts.py .......... Page layout and list view extraction
    |   +-- data.py ............. Bulk API 2.0 + REST data extraction
    |   +-- documents.py ........ Attachment/ContentVersion download
    |   +-- reports.py .......... Report/dashboard metadata extraction
    |   +-- orchestrator.py ..... Full backup coordination
    |
    +-- storage/
    |   +-- schema.py ........... SQLite DDL and type mapping
    |   +-- database.py ......... Database manager (CRUD, search, sync state)
    |   +-- loader.py ........... Bulk data loading into SQLite
    |   +-- files.py ............ File storage utilities
    |
    +-- sync/
    |   +-- incremental.py ...... Change/deletion detection and sync
    |   +-- scheduler.py ........ APScheduler cron-based daemon
    |   +-- state.py ............ PID file and daemon state
    |
    +-- viewer/
        +-- app.py .............. Flask application factory
        +-- routes/ ............. URL route handlers
        +-- templates/ .......... Jinja2 HTML templates
        +-- static/ ............. Bundled CSS/JS (Bootstrap 5)
```

## Backup Directory Structure

```
backups/
  salesforce_backup.db        # SQLite database (all metadata + records)
  files/
    Attachment/{id}/file.pdf  # Downloaded attachments
    ContentVersion/{id}/...   # Downloaded files
    Document/{id}/...         # Downloaded documents
```

## Security Notes

- **config.yaml** contains credentials — never commit it (listed in `.gitignore`)
- **server.key** is your JWT private key — protect it carefully
- The viewer binds to `127.0.0.1` by default (localhost only)
- Store the backup laptop in a physically secure location
- Consider encrypting the backup directory at the OS level (LUKS, FileVault, BitLocker)

## License

MIT
