"""CSV and JSON export helpers for HeronIDP MIS."""
from __future__ import annotations

import csv
import io
import json
from typing import Any


def export_json(report: dict[str, Any]) -> bytes:
    return json.dumps(report, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def export_csv(report: dict[str, Any]) -> bytes:
    """Export finding-level rows as UTF-8 with BOM for spreadsheet compatibility."""
    rows = report.get("findings", [])
    columns = [
        "finding_id", "loan_id", "branch_id", "rule_id", "outcome",
        "severity", "status", "observation", "created_at",
        "requires_human_signoff",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
