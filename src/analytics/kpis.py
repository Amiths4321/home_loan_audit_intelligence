"""Executive KPI calculations (Stage 1 of the enterprise enhancement plan).

Pure functions over plain records, so they can be tested without a database.
Each metric returns a value plus its source and calculation, or ``None`` with a
reason when the input data needed for it is not available. Nothing here invents
figures: a missing input produces an explicit "unavailable" result.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean
from typing import Any, Iterable, Mapping, Optional

# Case statuses observed in the codebase (audit_cases.status is free text).
OPEN_CASE_STATES = frozenset({
    "DRAFT", "OPEN", "PENDING", "PENDING_REVIEW", "PENDING_APPROVAL", "PENDING_DISBURSEMENT",
    "PENDING_HUMAN_REVIEW", "IN_REVIEW", "UNDER_REVIEW", "SUBMITTED", "REWORK",
})
CLOSED_CASE_STATES = frozenset({"CLOSED", "COMPLETED", "APPROVED", "REJECTED"})
SEVERE_LEVELS = frozenset({"CRITICAL", "HIGH"})
# audit_findings.review_status values that are waiting for a human decision.
PENDING_FINDING_STATES = frozenset({"PENDING_HUMAN_REVIEW", "NEEDS_MORE_EVIDENCE"})


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    value: Optional[Any]
    source: str
    calculation: str
    unavailable_reason: Optional[str] = None

    @property
    def available(self) -> bool:
        return self.value is not None


def _unavailable(key: str, label: str, source: str, calculation: str, reason: str) -> Metric:
    return Metric(key, label, None, source, calculation, reason)


def normalise_state(value: Any) -> str:
    """Upper-case and underscore-joined, so 'Under Review' matches 'UNDER_REVIEW'."""
    return "_".join(str(value or "").upper().split())


def _states(cases: Iterable[Mapping[str, Any]]) -> list[str]:
    return [normalise_state(c.get("status")) for c in cases]


def total_cases(cases: list[Mapping[str, Any]]) -> Metric:
    return Metric("total_cases", "Loan files processed", len(cases),
                  "audit_cases", "Count of case records")


def pending_cases(cases: list[Mapping[str, Any]]) -> Metric:
    count = sum(1 for s in _states(cases) if s in OPEN_CASE_STATES)
    return Metric("pending_cases", "Pending loan files", count,
                  "audit_cases.status", f"Count with status in {sorted(OPEN_CASE_STATES)}")


def completed_cases(cases: list[Mapping[str, Any]]) -> Metric:
    count = sum(1 for s in _states(cases) if s in CLOSED_CASE_STATES)
    return Metric("completed_cases", "Completed audits", count,
                  "audit_cases.status", f"Count with status in {sorted(CLOSED_CASE_STATES)}")


def severe_findings(findings: list[Mapping[str, Any]]) -> Metric:
    count = sum(1 for f in findings if str(f.get("severity", "")).upper() in SEVERE_LEVELS)
    return Metric("severe_findings", "Critical and high findings", count,
                  "findings.severity", f"Count with severity in {sorted(SEVERE_LEVELS)}")


def pending_approvals(findings: list[Mapping[str, Any]]) -> Metric:
    count = sum(1 for f in findings if normalise_state(f.get("review_status")) in PENDING_FINDING_STATES)
    return Metric("pending_approvals", "Pending maker-checker items", count,
                  "audit_findings.review_status",
                  f"Count with review_status in {sorted(PENDING_FINDING_STATES)}")


def sla_breaches(cases: list[Mapping[str, Any]], now: datetime) -> Metric:
    """Open cases past their due date. Needs a ``due_at`` value on each case."""
    if not cases or not any("due_at" in c for c in cases):
        return _unavailable("sla_breaches", "SLA breaches", "audit_cases.due_at",
                            "Count of open cases with due_at < now",
                            "No due dates are recorded yet; SLA values are not set")
    count = 0
    for c in cases:
        due = c.get("due_at")
        if due is None:
            continue
        if normalise_state(c.get("status")) in OPEN_CASE_STATES and due < now:
            count += 1
    return Metric("sla_breaches", "SLA breaches", count, "audit_cases.due_at",
                  "Count of open cases with due_at before now")


def average_turnaround_days(records: list[Mapping[str, Any]], *, start: str, end: str,
                            key: str, label: str, source: str) -> Metric:
    """Mean days from ``start`` to ``end`` for records that have both timestamps."""
    spans = []
    for r in records:
        begin, finish = r.get(start), r.get(end)
        if begin is None or finish is None or finish < begin:
            continue
        spans.append((finish - begin).total_seconds() / 86400.0)
    calc = f"Mean of ({end} - {start}) in days, records with both timestamps"
    if not spans:
        return _unavailable(key, label, source, calc,
                            f"No records with both {start} and {end}")
    return Metric(key, label, round(mean(spans), 1), source, calc)


def case_turnaround_days(cases: list[Mapping[str, Any]]) -> Metric:
    return average_turnaround_days(
        cases, start="opened_at", end="closed_at", key="case_turnaround_days",
        label="Case turnaround (days)", source="audit_cases opened and closed timestamps")


def review_turnaround_days(findings: list[Mapping[str, Any]]) -> Metric:
    return average_turnaround_days(
        findings, start="created_at", end="reviewed_at", key="review_turnaround_days",
        label="Finding review turnaround (days)", source="audit_findings.created_at, reviewed_at")


def severity_distribution(findings: list[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in findings:
        level = str(f.get("severity", "UNKNOWN")).upper() or "UNKNOWN"
        counts[level] = counts.get(level, 0) + 1
    return dict(sorted(counts.items()))


def monthly_counts(cases: list[Mapping[str, Any]], field: str = "opened_at") -> dict[str, int]:
    """Count cases per calendar month of ``field`` (YYYY-MM)."""
    out: dict[str, int] = {}
    for c in cases:
        when = c.get(field)
        if when is None:
            continue
        key = when.strftime("%Y-%m")
        out[key] = out.get(key, 0) + 1
    return dict(sorted(out.items()))


def by_branch(cases: list[Mapping[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cases:
        branch = str(c.get("branch_code") or "UNASSIGNED")
        out[branch] = out.get(branch, 0) + 1
    return dict(sorted(out.items()))


def operational_summary(cases: list[Mapping[str, Any]], findings: list[Mapping[str, Any]],
                        now: datetime) -> dict[str, Any]:
    """All executive metrics in one structure, with sources and explicit unavailability."""
    metrics = [
        total_cases(cases),
        pending_cases(cases),
        completed_cases(cases),
        severe_findings(findings),
        pending_approvals(findings),
        sla_breaches(cases, now),
        case_turnaround_days(cases),
        review_turnaround_days(findings),
    ]
    return {
        "metrics": {m.key: m for m in metrics},
        "severity_distribution": severity_distribution(findings),
        "monthly_cases": monthly_counts(cases),
        "cases_by_branch": by_branch(cases),
        "generated_at": now.isoformat(timespec="seconds"),
    }
