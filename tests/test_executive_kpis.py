"""Unit tests for executive KPI calculations. Synthetic records only; no database."""
from datetime import datetime, timedelta

from src.analytics import kpis

NOW = datetime(2026, 12, 22, 12, 0, 0)


def _case(status, opened=None, closed=None, due=None, branch="B01"):
    c = {"status": status, "branch_code": branch}
    if opened is not None:
        c["opened_at"] = opened
    if closed is not None:
        c["closed_at"] = closed
    if due is not None:
        c["due_at"] = due
    return c


def test_total_and_pending_and_completed_counts():
    cases = [_case("OPEN"), _case("CLOSED"), _case("PENDING_APPROVAL"), _case("APPROVED")]
    assert kpis.total_cases(cases).value == 4
    assert kpis.pending_cases(cases).value == 2
    assert kpis.completed_cases(cases).value == 2


def test_status_matching_is_case_insensitive():
    assert kpis.pending_cases([_case("open")]).value == 1


def test_empty_input_gives_zero_not_fabricated_values():
    assert kpis.total_cases([]).value == 0
    assert kpis.severe_findings([]).value == 0


def test_severe_findings_counts_critical_and_high_only():
    findings = [{"severity": "CRITICAL"}, {"severity": "HIGH"}, {"severity": "LOW"}, {"severity": "high"}]
    assert kpis.severe_findings(findings).value == 3


def test_sla_breaches_unavailable_without_due_dates():
    m = kpis.sla_breaches([_case("OPEN")], NOW)
    assert m.value is None
    assert m.unavailable_reason and "due dates" in m.unavailable_reason


def test_sla_breaches_counts_only_open_past_due():
    cases = [
        _case("OPEN", due=NOW - timedelta(days=1)),       # breach
        _case("OPEN", due=NOW + timedelta(days=1)),       # not yet due
        _case("CLOSED", due=NOW - timedelta(days=5)),     # closed, not a breach
    ]
    assert kpis.sla_breaches(cases, NOW).value == 1


def test_case_turnaround_uses_records_with_both_timestamps():
    cases = [
        _case("CLOSED", opened=NOW - timedelta(days=4), closed=NOW - timedelta(days=2)),  # 2 days
        _case("CLOSED", opened=NOW - timedelta(days=6), closed=NOW - timedelta(days=2)),  # 4 days
        _case("OPEN", opened=NOW - timedelta(days=9)),                                    # ignored
    ]
    assert kpis.case_turnaround_days(cases).value == 3.0


def test_case_turnaround_unavailable_without_timestamps():
    m = kpis.case_turnaround_days([_case("OPEN")])
    assert m.value is None and m.unavailable_reason


def test_turnaround_ignores_inverted_timestamps():
    cases = [_case("CLOSED", opened=NOW, closed=NOW - timedelta(days=1))]
    assert kpis.case_turnaround_days(cases).value is None


def test_review_turnaround_from_findings_timestamps():
    findings = [
        {"created_at": NOW - timedelta(days=3), "reviewed_at": NOW - timedelta(days=1)},  # 2 days
        {"created_at": NOW - timedelta(days=5), "reviewed_at": None},                     # ignored
    ]
    m = kpis.review_turnaround_days(findings)
    assert m.value == 2.0
    assert m.source.startswith("audit_findings")


def test_pending_approvals_uses_review_status_values_from_schema():
    findings = [
        {"review_status": "PENDING_HUMAN_REVIEW"},
        {"review_status": "NEEDS_MORE_EVIDENCE"},
        {"review_status": "ACCEPTED"},
        {"status": "OPEN"},  # no review_status: not counted
    ]
    assert kpis.pending_approvals(findings).value == 2


def test_title_case_statuses_from_database_are_classified():
    # The application database stores 'Draft' and 'Under Review' (title case, with spaces).
    cases = [_case("Draft"), _case("Under Review"), _case("Under Review")]
    assert kpis.total_cases(cases).value == 3
    assert kpis.pending_cases(cases).value == 3
    assert kpis.completed_cases(cases).value == 0


def test_case_states_observed_in_code_are_classified():
    cases = [_case("PENDING_REVIEW"), _case("IN_REVIEW"), _case("REJECTED"), _case("COMPLETED")]
    assert kpis.pending_cases(cases).value == 2
    assert kpis.completed_cases(cases).value == 2


def test_severity_distribution_and_unknown_bucket():
    findings = [{"severity": "HIGH"}, {"severity": "HIGH"}, {}, {"severity": ""}]
    dist = kpis.severity_distribution(findings)
    assert dist["HIGH"] == 2
    assert dist["UNKNOWN"] == 2


def test_monthly_counts_group_by_month_and_skip_missing():
    cases = [
        _case("OPEN", opened=datetime(2026, 11, 3)),
        _case("OPEN", opened=datetime(2026, 11, 20)),
        _case("OPEN", opened=datetime(2026, 12, 1)),
        _case("OPEN"),
    ]
    assert kpis.monthly_counts(cases) == {"2026-11": 2, "2026-12": 1}


def test_branch_counts_use_unassigned_bucket():
    cases = [_case("OPEN", branch="B01"), _case("OPEN", branch=None), _case("OPEN", branch="B01")]
    assert kpis.by_branch(cases) == {"B01": 2, "UNASSIGNED": 1}


def test_summary_carries_source_for_every_metric():
    summary = kpis.operational_summary([_case("OPEN")], [{"severity": "HIGH", "status": "OPEN"}], NOW)
    for key, metric in summary["metrics"].items():
        assert metric.source, key
        assert metric.calculation, key
    assert summary["metrics"]["sla_breaches"].available is False
    assert summary["metrics"]["total_cases"].value == 1
    assert summary["generated_at"] == NOW.isoformat(timespec="seconds")
