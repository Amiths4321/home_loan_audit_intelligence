"""Deterministic MIS aggregation for already-authorized audit findings.

Security boundary: callers MUST fetch findings through the existing scoped
repository/API authorization layer before passing them to these functions.
This module deliberately does not accept user-supplied organization filters.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Any, Iterable


def _value(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def finding_rows(findings: Iterable[Any]) -> list[dict[str, Any]]:
    """Normalize finding objects/dicts into stable, export-friendly rows."""
    rows = []
    for f in findings:
        rows.append({
            "finding_id": _value(f, "finding_id"),
            "loan_id": _value(f, "loan_id"),
            "branch_id": _value(f, "branch_id"),
            "rule_id": _value(f, "rule_id"),
            "outcome": str(_value(f, "outcome", "UNKNOWN")),
            "severity": str(_value(f, "severity", "UNSPECIFIED")),
            "status": str(_value(f, "status", "UNKNOWN")),
            "observation": _value(f, "observation"),
            "created_at": _iso(_value(f, "created_at")),
            "requires_human_signoff": bool(_value(f, "requires_human_signoff", False)),
        })
    return rows


def _counts(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts = Counter(str(row.get(field) or "UNKNOWN") for row in rows)
    return dict(sorted(counts.items()))


def _group(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        buckets[str(row.get(field) or "UNKNOWN")].append(row)
    return [
        {
            field: key,
            "total": len(items),
            "open": sum(1 for x in items if x["status"].upper() == "OPEN"),
            "closed": sum(1 for x in items if x["status"].upper() == "CLOSED"),
            "failed": sum(1 for x in items if x["outcome"].upper() == "FAIL"),
            "unable_to_check": sum(1 for x in items if x["outcome"].upper() == "UNABLE_TO_CHECK"),
        }
        for key, items in sorted(buckets.items())
    ]


def build_finding_mis(findings: Iterable[Any], generated_at: datetime | None = None) -> dict[str, Any]:
    """Build a deterministic summary; input must already be scope-authorized."""
    rows = finding_rows(findings)
    generated_at = generated_at or datetime.now(timezone.utc)
    total = len(rows)
    status = _counts(rows, "status")
    outcomes = _counts(rows, "outcome")
    severity = _counts(rows, "severity")
    return {
        "report_name": "HeronIDP Audit Finding MIS",
        "report_version": "1.0",
        "generated_at": generated_at.astimezone(timezone.utc).isoformat(),
        "data_scope": "authorized_findings_supplied_by_caller",
        "summary": {
            "total_findings": total,
            "open_findings": sum(1 for r in rows if r["status"].upper() == "OPEN"),
            "closed_findings": sum(1 for r in rows if r["status"].upper() == "CLOSED"),
            "failed_findings": sum(1 for r in rows if r["outcome"].upper() == "FAIL"),
            "unable_to_check": sum(1 for r in rows if r["outcome"].upper() == "UNABLE_TO_CHECK"),
            "requiring_human_signoff": sum(1 for r in rows if r["requires_human_signoff"]),
        },
        "by_status": status,
        "by_outcome": outcomes,
        "by_severity": severity,
        "by_branch": _group(rows, "branch_id"),
        "by_rule": _group(rows, "rule_id"),
        "findings": rows,
        "limitations": [
            "This report summarizes only the authorized findings supplied to the reporting function.",
            "It is an operational MIS, not a regulatory return or a declaration of fraud/default.",
            "UNABLE_TO_CHECK is reported separately and is never treated as PASS.",
            "Human review and bank-approved policy interpretation remain mandatory.",
        ],
    }
