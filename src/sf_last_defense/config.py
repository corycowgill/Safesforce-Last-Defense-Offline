"""Configuration loader for Salesforce Last Defense Offline."""

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class SalesforceConfig:
    login_url: str = "https://login.salesforce.com"
    consumer_key: str = ""
    username: str = ""
    private_key_path: str = "./server.key"
    api_version: str = "62.0"


@dataclass
class BackupConfig:
    directory: str = "./backups"
    exclude_objects: list[str] = field(default_factory=list)
    max_file_workers: int = 4
    insert_batch_size: int = 10000


@dataclass
class SyncConfig:
    incremental_cron: str = "0 * * * *"
    metadata_cron: str = "0 2 * * *"
    enabled: bool = False


@dataclass
class ViewerConfig:
    host: str = "127.0.0.1"
    port: int = 5000
    page_size: int = 100


@dataclass
class AppConfig:
    salesforce: SalesforceConfig = field(default_factory=SalesforceConfig)
    backup: BackupConfig = field(default_factory=BackupConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    viewer: ViewerConfig = field(default_factory=ViewerConfig)


def load_config(config_path: str | None = None) -> AppConfig:
    """Load configuration from YAML file."""
    if config_path is None:
        config_path = os.environ.get("SF_BACKUP_CONFIG", "config.yaml")

    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Config file not found: {path}\n"
            "Copy config.example.yaml to config.yaml and fill in your values."
        )

    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    config = AppConfig()

    if sf := raw.get("salesforce"):
        config.salesforce = SalesforceConfig(**{
            k: v for k, v in sf.items()
            if k in SalesforceConfig.__dataclass_fields__
        })

    if bk := raw.get("backup"):
        config.backup = BackupConfig(**{
            k: v for k, v in bk.items()
            if k in BackupConfig.__dataclass_fields__
        })

    if sy := raw.get("sync"):
        config.sync = SyncConfig(**{
            k: v for k, v in sy.items()
            if k in SyncConfig.__dataclass_fields__
        })

    if vw := raw.get("viewer"):
        config.viewer = ViewerConfig(**{
            k: v for k, v in vw.items()
            if k in ViewerConfig.__dataclass_fields__
        })

    return config
