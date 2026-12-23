"""Saved per-loan reports (append-only). Stores only the masked report produced by loan_audit_report.

Each report is written once as a file named by its SHA-256, and an append-only index records the save.
Nothing is edited or deleted here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "data" / "reports"


def save_report(report: dict, directory: Path = DEFAULT_DIR) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    body = json.dumps(report, sort_keys=True, default=str)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    target = directory / f"{digest}.json"
    if not target.exists():
        target.write_text(body, encoding="utf-8")
    with (directory / "index.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"sha256": digest, "audit_run_id": report.get("audit_run_id"),
                             "generated_at": report.get("generated_at")}) + "\n")
    return digest


def load_report(digest: str, directory: Path = DEFAULT_DIR) -> dict:
    data = (directory / f"{digest}.json").read_text(encoding="utf-8")
    if hashlib.sha256(data.encode("utf-8")).hexdigest() != digest:
        raise ValueError("stored report does not match its hash")
    return json.loads(data)
