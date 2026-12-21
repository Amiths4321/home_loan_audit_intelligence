"""Batch runner: sends discovered files through the existing HeronIDP scanner, in bounded batches.

The scanner is injected (in the app it is scan_uploaded_zip), so this module never builds its own OCR
or extraction. Every file in a batch is packed into one in-memory ZIP with a unique, safe name, so
results map back to files by file id. Batches are capped in count and bytes to bound memory.
"""
from __future__ import annotations

import logging
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Callable

from src.folder_scan.jobs import JobStore
from src.security.audit_logger import log_security_event

logger = logging.getLogger("heronidp.folder_scan")

MAX_BATCH_FILES = 40
MAX_BATCH_BYTES = 80 * 1024 * 1024       # the existing scanner refuses ZIPs over 100 MB
MAX_FILE_BYTES = 40 * 1024 * 1024
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

Scanner = Callable[..., object]          # (zip_bytes, details, pdf_files, progress_callback=) -> DataFrame


def plan_batches(files: list[dict]) -> list[list[dict]]:
    batches, current, size = [], [], 0
    for f in files:
        b = int(f["size_bytes"])
        if current and (len(current) >= MAX_BATCH_FILES or size + b > MAX_BATCH_BYTES):
            batches.append(current)
            current, size = [], 0
        current.append(f)
        size += b
    if current:
        batches.append(current)
    return batches


def _pack(source_root: Path, batch: list[dict]) -> tuple[bytes, dict[str, dict]]:
    buffer = BytesIO()
    by_arcname: dict[str, dict] = {}
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for f in batch:
            if int(f["size_bytes"]) > MAX_FILE_BYTES:
                f["scan_status"], f["error_code"] = "FAILED", "FILE_TOO_LARGE"
                continue
            arcname = f"{f['file_id']}_{SAFE_NAME.sub('_', f['name'])[:120]}"
            archive.writestr(arcname, (source_root / f["relative_path"]).read_bytes())
            by_arcname[arcname] = f
    return buffer.getvalue(), by_arcname


def _text(row: dict, key: str) -> str:
    value = row.get(key, "")
    return value if isinstance(value, str) else ""     # pandas NaN for missing cells


def _apply_result(record: dict, row: dict | None) -> None:
    if row is None:
        record["scan_status"], record["error_code"] = "FAILED", "NO_RESULT"
        return
    status = _text(row, "Scan status")
    lowered = status.lower()
    if status.startswith("Scan error"):
        record["scan_status"], record["error_code"] = "FAILED", "SCANNER_ERROR"
    elif status.startswith("Rejected") or status.startswith("Skipped"):
        record["scan_status"], record["error_code"] = "FAILED", "REJECTED_BY_SCANNER"
    elif "encrypted" in lowered or "password" in lowered:
        record["scan_status"], record["error_code"] = "SCANNED", "ENCRYPTED_PDF"
    elif status.startswith("Needs review"):
        record["scan_status"] = "SCANNED"
        record["error_code"] = "LOW_RESOLUTION" if "dpi" in lowered else "OCR_NEEDS_REVIEW"
    else:
        record["scan_status"], record["error_code"] = "SCANNED", ""
    record["ocr_status"] = _text(row, "OCR status")[:120]
    record["document_type"] = _text(row, "Document type")[:120]
    try:
        record["text_characters"] = int(row.get("OCR character count", 0) or 0)
    except (TypeError, ValueError):
        record["text_characters"] = 0


def run_batches(store: JobStore, job: dict, *, source_root: Path, scanner: Scanner,
                progress: Callable[[str], None] | None = None, max_batches: int | None = None,
                actor: str = "SYSTEM") -> dict:
    """Process pending files batch by batch, saving after each one. Safe to call again to resume."""
    job["status"] = "RUNNING"
    store.save(job)
    done_batches = 0
    try:
        while True:
            pending = store.pending(job)
            if not pending or (max_batches is not None and done_batches >= max_batches):
                break
            batch = plan_batches(pending)[0]
            for f in batch:
                f["scan_status"] = "RUNNING"
            if progress:
                progress(f"Batch {done_batches + 1}: {len(batch)} file(s)")
            try:
                payload, by_arc = _pack(source_root, batch)
                if by_arc:
                    frame = scanner(payload, [], {}, progress_callback=(
                        (lambda label: progress(str(label))) if progress else None))
                    rows = {}
                    for row in frame.to_dict("records") if hasattr(frame, "to_dict") else []:
                        rows.setdefault(str(row.get("Document", "")), row)
                    for arc, record in by_arc.items():
                        _apply_result(record, rows.get(arc))
                for f in batch:
                    if f["scan_status"] == "RUNNING":
                        f["scan_status"] = "FAILED"
                        f["error_code"] = "NOT_PROCESSED"
            except Exception as exc:                 # never store exception text
                for f in batch:
                    if f["scan_status"] in ("RUNNING", "PENDING"):
                        f["scan_status"], f["error_code"] = "FAILED", "BATCH_ERROR"
                logger.warning("folder scan batch failed: %s", type(exc).__name__)
                log_security_event("folder_scan.batch_failed", actor_id=actor, outcome="FAILURE",
                                   resource_type="scan_job", resource_id=job["job_id"],
                                   details={"files": len(batch), "error": type(exc).__name__})
            store.save(job)
            done_batches += 1
        remaining = store.pending(job)
        job["status"] = "COMPLETED" if not remaining else "INTERRUPTED"
    except BaseException:
        JobStore.mark_interrupted(job)
        store.save(job)
        raise
    store.save(job)
    log_security_event("folder_scan.progress", actor_id=actor, outcome="SUCCESS",
                       resource_type="scan_job", resource_id=job["job_id"],
                       details={"status": job["status"], "batches_this_run": done_batches,
                                "pending": len(store.pending(job))})
    return job
