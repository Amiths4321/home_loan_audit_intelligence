"""File discovery: enumerate without following links, classify, hash, and find duplicates.

Read-only. Source files are opened for reading only and are never modified, moved or deleted.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.folder_scan.policy import is_link

HASH_CHUNK = 1024 * 1024


@dataclass
class FileRecord:
    file_id: str
    relative_path: str
    name: str
    extension: str
    size_bytes: int
    modified: str
    sha256: str = ""
    discovery_status: str = "Supported"   # Supported | Unsupported | Unreadable | Empty
    duplicate_of: str = ""                # relative path of the first copy, if duplicate
    scan_status: str = "PENDING"          # PENDING | SCANNED | FAILED | NOT_SCANNED
    error_code: str = ""
    ocr_status: str = ""
    document_type: str = ""
    text_characters: int = 0
    audit_status: str = ""
    audit_remarks: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _walk(root: Path, recursive: bool):
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            yield ("unreadable_dir", folder)
            continue
        for entry in entries:
            path = Path(entry.path)
            if is_link(path):
                continue                        # never follow links or junctions
            if entry.is_dir(follow_symlinks=False):
                if recursive:
                    stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                yield ("file", path)


def discover(root: Path, *, supported_extensions: set[str], recursive: bool = True,
             max_files: int = 5000) -> tuple[list[FileRecord], dict]:
    root = Path(root).resolve()
    records: list[FileRecord] = []
    unreadable_dirs = 0
    seen_hash: dict[str, str] = {}
    for kind, path in _walk(root, recursive):
        if kind == "unreadable_dir":
            unreadable_dirs += 1
            continue
        if len(records) >= max_files:
            raise ValueError(f"Folder holds more than {max_files} files; narrow the selection")
        rel = path.relative_to(root).as_posix()
        ext = path.suffix.lower()
        try:
            st = path.stat()
            modified = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat()
            size = st.st_size
            with path.open("rb") as fh:
                fh.read(1)
        except OSError:
            records.append(FileRecord(file_id=f"F{len(records)+1:05d}", relative_path=rel, name=path.name,
                                      extension=ext, size_bytes=0, modified="", discovery_status="Unreadable",
                                      scan_status="NOT_SCANNED", error_code="ACCESS_DENIED"))
            continue
        rec = FileRecord(file_id=f"F{len(records)+1:05d}", relative_path=rel, name=path.name, extension=ext,
                         size_bytes=size, modified=modified)
        if size == 0:
            rec.discovery_status, rec.scan_status = "Empty", "NOT_SCANNED"
        elif ext not in supported_extensions:
            rec.discovery_status, rec.scan_status = "Unsupported", "NOT_SCANNED"
        else:
            try:
                rec.sha256 = _sha256(path)
            except OSError:
                rec.discovery_status, rec.scan_status, rec.error_code = "Unreadable", "NOT_SCANNED", "ACCESS_DENIED"
                records.append(rec)
                continue
            first = seen_hash.get(rec.sha256)
            if first is None:
                seen_hash[rec.sha256] = rec.relative_path
            else:
                rec.duplicate_of, rec.scan_status = first, "NOT_SCANNED"   # never scanned twice
        records.append(rec)
    summary = {
        "files_found": len(records),
        "supported": sum(r.discovery_status == "Supported" for r in records),
        "unsupported": sum(r.discovery_status == "Unsupported" for r in records),
        "unreadable": sum(r.discovery_status == "Unreadable" for r in records) + unreadable_dirs,
        "empty": sum(r.discovery_status == "Empty" for r in records),
        "duplicates": sum(bool(r.duplicate_of) for r in records),
        "to_scan": sum(r.scan_status == "PENDING" for r in records),
        "unreadable_folders": unreadable_dirs,
    }
    return records, summary
