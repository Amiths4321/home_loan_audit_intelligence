"""Scan job state, saved after every batch so an interrupted job can resume safely.

Stored as JSON under the project's git-ignored data/ folder. It holds file metadata and status
codes only: never document text, never exception messages, never file contents.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from src.folder_scan.discovery import FileRecord

JOB_ID = re.compile(r"^[a-f0-9]{24}$")


class JobStore:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, job_id: str) -> Path:
        if not JOB_ID.match(job_id):
            raise ValueError("invalid job id")
        return self.dir / f"{job_id}.json"

    def _write(self, job: dict) -> None:
        target = self._path(job["job_id"])
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, target)                       # atomic on Windows and POSIX

    def create(self, *, folder: str, recursive: bool, requested_by: str, records: list[FileRecord],
               summary: dict) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        job = {
            "job_id": secrets.token_hex(12),
            "created": now,
            "updated": now,
            "folder": folder,
            "recursive": recursive,
            "requested_by": requested_by,
            "status": "READY",           # READY | RUNNING | COMPLETED | INTERRUPTED
            "summary": summary,
            "files": [r.as_dict() for r in records],
        }
        self._write(job)
        return job

    def load(self, job_id: str) -> dict:
        path = self._path(job_id)
        if not path.exists():
            raise FileNotFoundError("scan job not found")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, job: dict) -> None:
        job["updated"] = datetime.now(timezone.utc).isoformat()
        self._write(job)

    def list_jobs(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("*.json"), reverse=True):
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({k: j[k] for k in ("job_id", "created", "updated", "folder", "status")})
        return out

    @staticmethod
    def pending(job: dict) -> list[dict]:
        return [f for f in job["files"] if f["scan_status"] == "PENDING"]

    @staticmethod
    def requeue_failed(job: dict) -> int:
        n = 0
        for f in job["files"]:
            if f["scan_status"] == "FAILED":
                f["scan_status"], f["error_code"] = "PENDING", ""
                n += 1
        return n

    @staticmethod
    def mark_interrupted(job: dict) -> None:
        """Called when a run stops early: anything still RUNNING goes back to PENDING."""
        if job["status"] == "RUNNING":
            job["status"] = "INTERRUPTED"
