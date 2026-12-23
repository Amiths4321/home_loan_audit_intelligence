"""Labels and summary for rate and credit results, and their appearance in the report. Synthetic data."""
from datetime import date

from src.regulatory import rate_and_credit_display as rcd
from src.regulatory.prepayment import RuleResult
from src.regulatory.rate_and_credit import _r
from src.reporting.loan_audit_report import build_loan_report, render_markdown


def _res(rule_id, status, rule_status=None):
    return RuleResult(rule_id, status, "clause", "reason text", reason_code=None,
                      rule_status=rule_status or ("DRAFT" if rule_id.startswith("DR") else "VERIFY"))


def test_not_run_covers_every_rate_and_credit_rule_as_verify():
    results = rcd.not_run_results()
    assert [r.rule_id for r in results] == list(rcd.RATE_CREDIT_IDS)
    assert all(r.status == "VERIFY" for r in results)


def test_verify_status_is_labelled_pending_verification():
    assert rcd.display_label(_res("RR-01", "VERIFY")) == rcd.LABEL_PENDING


def test_pass_on_unverified_rule_is_not_called_firm():
    label = rcd.display_label(_res("RR-05", "PASS"))
    assert label == rcd.LABEL_COMPUTED and "pending verification" in label


def test_draft_rule_is_labelled_not_enforced_and_observation_only_when_switched_on():
    assert rcd.display_label(_res("DR-01", "VERIFY")) == rcd.LABEL_DRAFT
    assert rcd.display_label(_res("DR-01", "OBSERVATION")) == rcd.LABEL_DRAFT + " (observation only)"


def test_draft_label_never_says_active_or_passing():
    for status in ("PASS", "VIOLATION", "OBSERVATION", "VERIFY"):
        label = rcd.display_label(_res("DR-02", status))
        assert "not enforced" in label and "PASS" not in label and "VIOLATION" not in label


def test_no_result_is_firm_while_no_rule_is_active():
    results = [_res("RR-05", "PASS"), _res("DR-01", "OBSERVATION"), _res("CR-01", "VIOLATION")]
    assert not any(rcd.is_firm(r) for r in results)


def test_firm_only_when_rule_is_active_allowlisted_and_not_draft():
    allowed = frozenset({"RR-05", "DR-01"})
    assert rcd.is_firm(_res("RR-05", "PASS", rule_status="ACTIVE"), allowed)
    assert not rcd.is_firm(_res("DR-01", "VIOLATION", rule_status="ACTIVE"), allowed)
    assert not rcd.is_firm(_res("RR-05", "PASS", rule_status="ACTIVE"), frozenset())
    assert not rcd.is_firm(_res("RR-05", "PASS", rule_status="VERIFY"), allowed)


def test_active_rule_not_on_allowlist_is_not_firm():
    assert not rcd.is_firm(_res("RR-01", "VIOLATION", rule_status="ACTIVE"), frozenset())
    assert not rcd.is_firm(_res("RR-01", "VIOLATION", rule_status="ACTIVE"))


def test_shipped_allowlist_is_empty_so_no_result_is_firm():
    assert rcd.allowed_active_ids() == frozenset()
    results = [_res("RR-01", "VIOLATION", rule_status="ACTIVE"), _res("RR-05", "PASS", rule_status="ACTIVE")]
    assert rcd.summary_line(results).endswith("0 firm results.")


def test_missing_allowlist_file_means_nothing_is_firm(tmp_path):
    assert rcd.allowed_active_ids(tmp_path / "absent.json") == frozenset()


def test_draft_rules_never_firm_even_if_allowlisted_and_active():
    allowed = frozenset({"DR-01", "DR-02"})
    for rid in ("DR-01", "DR-02"):
        for status in ("PASS", "VIOLATION", "OBSERVATION", "VERIFY"):
            assert not rcd.is_firm(_res(rid, status, rule_status="ACTIVE"), allowed)


def test_summary_line_format_and_counts():
    results = [_res("RR-01", "VERIFY"), _res("RR-05", "PASS"), _res("DR-01", "VERIFY"), _res("DR-02", "OBSERVATION")]
    assert rcd.summary_line(results) == "Rate and credit checks: 2 pending verification, 2 draft, 0 firm results."


def test_summary_line_for_not_run_set():
    assert rcd.summary_line(rcd.not_run_results()) == (
        "Rate and credit checks: 9 pending verification, 2 draft, 0 firm results.")


def test_report_shows_rule_id_status_label_reason_and_summary():
    rep = build_loan_report(loan_reference="SYNTH-0001", sanction_date=date(2026, 3, 1), rate_type="FLOATING",
                            results=[], run_id="run-test", rule_set="test")
    md = render_markdown(rep)
    assert "#### Rate and credit checks" in md
    assert "| RR-01 | VERIFY | Pending verification |" in md
    assert "| DR-01 | VERIFY | Draft rule, not enforced |" in md
    assert "Rate and credit checks: 9 pending verification, 2 draft, 0 firm results." in md
    assert "Not run: inputs not supplied" in md


def test_report_with_supplied_results_uses_them():
    rep = build_loan_report(loan_reference="SYNTH-0001", sanction_date=None, rate_type=None, results=[],
                            run_id="run-test", rule_set="test", rate_credit=[_r("RR-05", "PASS", "benchmark source",
                                                                              "ok")])
    assert rep["rate_credit_summary"] == "Rate and credit checks: 1 pending verification, 0 draft, 0 firm results."
