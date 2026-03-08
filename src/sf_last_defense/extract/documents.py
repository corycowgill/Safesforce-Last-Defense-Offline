"""Download Salesforce documents, attachments, and content files."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from simple_salesforce import Salesforce

logger = logging.getLogger(__name__)


def _download_blob(
    sf: Salesforce,
    object_name: str,
    record_id: str,
    body_field: str,
    dest_path: Path,
) -> bool:
    """Download a binary blob from Salesforce and save to disk."""
    try:
        url = f"sobjects/{object_name}/{record_id}/{body_field}"
        response = sf.restful(url, raw_response=True)
        if response.status_code == 200:
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(dest_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            return True
        else:
            logger.warning(
                "Failed to download %s/%s: HTTP %d",
                object_name, record_id, response.status_code,
            )
            return False
    except Exception:
        logger.exception("Error downloading %s/%s", object_name, record_id)
        return False


def download_attachments(
    sf: Salesforce,
    backup_dir: str,
    db,
    max_workers: int = 4,
) -> int:
    """Download all Attachment records' body content."""
    files_dir = Path(backup_dir) / "files" / "Attachment"

    # Query attachment metadata
    try:
        result = sf.query_all(
            "SELECT Id, Name, ParentId, ContentType, BodyLength "
            "FROM Attachment"
        )
    except Exception:
        logger.warning("Could not query Attachments")
        return 0

    records = result.get("records", [])
    logger.info("Found %d attachments to download", len(records))

    # Filter out already-downloaded files
    to_download = []
    for rec in records:
        rec.pop("attributes", None)
        record_id = rec["Id"]
        filename = rec.get("Name", record_id)
        dest = files_dir / record_id / filename
        if dest.exists():
            continue
        to_download.append((rec, dest))

    if not to_download:
        logger.info("All attachments already downloaded")
        return 0

    logger.info("Downloading %d new attachments...", len(to_download))
    downloaded = 0

    def _do_download(item):
        rec, dest = item
        success = _download_blob(sf, "Attachment", rec["Id"], "Body", dest)
        if success:
            db.upsert_file_metadata(
                object_name="Attachment",
                record_id=rec["Id"],
                parent_id=rec.get("ParentId"),
                filename=rec.get("Name", ""),
                content_type=rec.get("ContentType", ""),
                size=rec.get("BodyLength", 0),
                file_path=str(dest),
            )
        return success

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_do_download, item): item for item in to_download}
        for future in as_completed(futures):
            if future.result():
                downloaded += 1
            if downloaded % 100 == 0 and downloaded > 0:
                logger.info("Downloaded %d/%d attachments", downloaded, len(to_download))

    logger.info("Downloaded %d attachments", downloaded)
    return downloaded


def download_content_versions(
    sf: Salesforce,
    backup_dir: str,
    db,
    max_workers: int = 4,
) -> int:
    """Download all ContentVersion (Files) content."""
    files_dir = Path(backup_dir) / "files" / "ContentVersion"

    try:
        result = sf.query_all(
            "SELECT Id, Title, FileExtension, ContentDocumentId, "
            "ContentSize, FileType, IsLatest "
            "FROM ContentVersion WHERE IsLatest = true"
        )
    except Exception:
        logger.warning("Could not query ContentVersions")
        return 0

    records = result.get("records", [])
    logger.info("Found %d content versions to download", len(records))

    to_download = []
    for rec in records:
        rec.pop("attributes", None)
        record_id = rec["Id"]
        ext = rec.get("FileExtension", "")
        filename = f"{rec.get('Title', record_id)}.{ext}" if ext else rec.get("Title", record_id)
        dest = files_dir / record_id / filename
        if dest.exists():
            continue
        to_download.append((rec, dest))

    if not to_download:
        logger.info("All content versions already downloaded")
        return 0

    logger.info("Downloading %d new content versions...", len(to_download))
    downloaded = 0

    def _do_download(item):
        rec, dest = item
        success = _download_blob(
            sf, "ContentVersion", rec["Id"], "VersionData", dest
        )
        if success:
            db.upsert_file_metadata(
                object_name="ContentVersion",
                record_id=rec["Id"],
                parent_id=rec.get("ContentDocumentId"),
                filename=dest.name,
                content_type=rec.get("FileType", ""),
                size=rec.get("ContentSize", 0),
                file_path=str(dest),
            )
        return success

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_do_download, item): item for item in to_download}
        for future in as_completed(futures):
            if future.result():
                downloaded += 1
            if downloaded % 100 == 0 and downloaded > 0:
                logger.info(
                    "Downloaded %d/%d content versions",
                    downloaded, len(to_download),
                )

    logger.info("Downloaded %d content versions", downloaded)
    return downloaded


def download_documents(
    sf: Salesforce,
    backup_dir: str,
    db,
    max_workers: int = 4,
) -> int:
    """Download all Document records' body content."""
    files_dir = Path(backup_dir) / "files" / "Document"

    try:
        result = sf.query_all(
            "SELECT Id, Name, FolderId, ContentType, BodyLength, Type "
            "FROM Document"
        )
    except Exception:
        logger.warning("Could not query Documents")
        return 0

    records = result.get("records", [])
    logger.info("Found %d documents to download", len(records))

    to_download = []
    for rec in records:
        rec.pop("attributes", None)
        record_id = rec["Id"]
        filename = rec.get("Name", record_id)
        dest = files_dir / record_id / filename
        if dest.exists():
            continue
        to_download.append((rec, dest))

    if not to_download:
        logger.info("All documents already downloaded")
        return 0

    logger.info("Downloading %d new documents...", len(to_download))
    downloaded = 0

    def _do_download(item):
        rec, dest = item
        success = _download_blob(sf, "Document", rec["Id"], "Body", dest)
        if success:
            db.upsert_file_metadata(
                object_name="Document",
                record_id=rec["Id"],
                parent_id=rec.get("FolderId"),
                filename=rec.get("Name", ""),
                content_type=rec.get("ContentType", ""),
                size=rec.get("BodyLength", 0),
                file_path=str(dest),
            )
        return success

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_do_download, item): item for item in to_download}
        for future in as_completed(futures):
            if future.result():
                downloaded += 1

    logger.info("Downloaded %d documents", downloaded)
    return downloaded


def download_all_files(
    sf: Salesforce,
    backup_dir: str,
    db,
    max_workers: int = 4,
) -> dict[str, int]:
    """Download all files from Salesforce (attachments, content, documents)."""
    return {
        "attachments": download_attachments(sf, backup_dir, db, max_workers),
        "content_versions": download_content_versions(sf, backup_dir, db, max_workers),
        "documents": download_documents(sf, backup_dir, db, max_workers),
    }
