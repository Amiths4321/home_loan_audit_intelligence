"""Read-only inventory of document storage: how many files are plaintext, legacy or encrypted.

Reads only the first bytes of each file to classify it. Prints counts and sizes, never file contents.
Makes no changes. Run from the project root:  python scripts/encryption_inventory.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCATIONS = [
    "data/vault",
    "heron_storage_objects",
    "heronidp_case_files",
    "backups",
]


def classify(head: bytes) -> str:
    if head.startswith(b"HDOC1"):
        return "encrypted_HDOC1"
    if head.startswith(b"HERONENC1:"):
        return "legacy_HERONENC1"
    if head.startswith(b"%PDF-"):
        return "plaintext_pdf"
    if head.startswith((b"PK\x03\x04",)):
        return "plaintext_zip_or_office"
    if head.startswith(b"SQLite format"):
        return "plaintext_sqlite"
    return "plaintext_other"


def inventory() -> dict:
    report = {}
    for loc in LOCATIONS:
        base = ROOT / loc
        if not base.exists():
            report[loc] = {"present": False}
            continue
        counts: Counter = Counter()
        sizes: Counter = Counter()
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            try:
                with p.open("rb") as fh:
                    head = fh.read(16)
                kind = classify(head)
                size = p.stat().st_size
            except OSError:
                kind, size = "unreadable", 0
            counts[kind] += 1
            sizes[kind] += size
        report[loc] = {
            "present": True,
            "files": sum(counts.values()),
            "by_format": {k: {"files": counts[k], "bytes": sizes[k]} for k in counts},
        }
    return report


if __name__ == "__main__":
    out = inventory()
    print(json.dumps(out, indent=2))
    plaintext = sum(
        v["files"] for loc in out.values() if loc.get("present")
        for k, v in loc["by_format"].items() if k.startswith("plaintext")
    ) if any(loc.get("present") for loc in out.values()) else 0
    print(f"\nplaintext files found: {plaintext}")
    sys.exit(0)
