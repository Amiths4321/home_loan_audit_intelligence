"""Per-loan audit report and portfolio summary (Step 8). Pure logic over rule results.

A report lists: masked loan reference, sanction date, rate type, rule set used, the findings table
(id, check, status, evidence reference, rule reference, effective date), items needing human review,
the audit-run ID, and the time it was generated. Nothing here changes a rule result.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Iterable, Optional

from src.security.masking import _keep_last

STATUSES = ("PASS", "VIOLATION", "OBSERVATION", "VERIFY", "NOT_APPLICABLE")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_loan_report(*, loan_reference: str, sanction_date, rate_type: Optional[str], results: Iterable,
                      run_id: str, rule_set: str, generated_at: Optional[str] = None,
                      evidence_refs: Optional[dict] = None, rate_credit: Optional[Iterable] = None) -> dict:
    from src.regulatory import rate_and_credit_display as rcd

    evidence_refs = evidence_refs or {}
    rc_results = list(rate_credit) if rate_credit is not None else rcd.not_run_results()
    rows = []
    for r in results:
        rows.append({
            "finding_id": f"{run_id[:8]}-{r.rule_id}",
            "check": r.clause,
            "status": r.status,
            "reason_code": r.reason_code,
            "evidence_ref": evidence_refs.get(r.rule_id, "not recorded"),
            "rule_ref": f"{r.rule_id} v{r.rule_version or 'n/a'} ({r.source_id})",
            "effective_date": _effective(r),
            "explanation": r.explanation,
            "human_review": bool(r.needs_human_review or r.status == "VERIFY"),
        })
    review = [row for row in rows if row["human_review"]]
    counts = Counter(row["status"] for row in rows)
    return {
        "loan_reference": _keep_last(loan_reference),
        "sanction_date": sanction_date.isoformat() if sanction_date else None,
        "rate_type": rate_type,
        "rule_set": rule_set,
        "audit_run_id": run_id,
        "generated_at": generated_at or _now(),
        "findings": rows,
        "counts": {s: counts.get(s, 0) for s in STATUSES},
        "human_review_items": [row["finding_id"] for row in review],
        "rate_credit_rows": rcd.rows(rc_results),
        "rate_credit_summary": rcd.summary_line(rc_results),
        "disclaimer": "Audit observations only. Not a legal conclusion. No loan is approved, rejected or changed.",
    }


def _effective(r) -> Optional[str]:
    return None  # effective dates are shown only once verified in the registry; none are verified yet


def render_markdown(report: dict) -> str:
    lines = [
        f"# Loan audit report: {report['loan_reference']}",
        f"Audit run: {report['audit_run_id']} | Generated: {report['generated_at']}",
        f"Sanction date: {report['sanction_date'] or 'not recorded'} | Rate type: {report['rate_type'] or 'not recorded'}",
        f"Rule set used: {report['rule_set']}",
        "",
        "| Finding | Check | Status | Reason | Evidence | Rule | Effective | Human review |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in report["findings"]:
        lines.append(f"| {row['finding_id']} | {row['check']} | {row['status']} | {row['reason_code'] or ''} | "
                     f"{row['evidence_ref']} | {row['rule_ref']} | {row['effective_date'] or 'not verified'} | "
                     f"{'yes' if row['human_review'] else 'no'} |")
    lines += ["", "Counts: " + ", ".join(f"{k} {v}" for k, v in report["counts"].items()), ""]
    if report.get("rate_credit_rows") is not None:
        lines += ["#### Rate and credit checks", "| Rule | Status | Label | Reason |", "|---|---|---|---|"]
        for row in report["rate_credit_rows"]:
            lines.append(f"| {row['rule_id']} | {row['status']} | {row['label']} | {row['reason']} |")
        lines += ["", report["rate_credit_summary"], ""]
    lines += [report["disclaimer"]]
    return "\n".join(lines)


def portfolio_summary(reports: Iterable[dict]) -> dict:
    reports = list(reports)
    by_status: Counter = Counter()
    by_rule: Counter = Counter()
    open_items = []
    for rep in reports:
        for row in rep["findings"]:
            by_status[row["status"]] += 1
            rule = row["rule_ref"].split(" ")[0]
            by_rule[(rule, row["status"])] += 1
            if row["human_review"]:
                open_items.append({"loan": rep["loan_reference"], "finding": row["finding_id"],
                                   "status": row["status"], "check": row["check"]})
    return {
        "loans": len(reports),
        "counts_by_status": {s: by_status.get(s, 0) for s in STATUSES},
        "counts_by_rule": {f"{rule}:{status}": n for (rule, status), n in sorted(by_rule.items())},
        "human_review_items": open_items,
    }
