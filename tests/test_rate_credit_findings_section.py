"""Findings section and report show identical rate/credit rows and summary for the same results. Synthetic."""
from datetime import date

from src.regulatory import rate_and_credit_display as rcd
from src.regulatory.prepayment import RuleResult
from src.reporting.loan_audit_report import build_loan_report, render_markdown
from src.ui.rate_credit_section import section_model


def _res(rid, status, rule_status=None):
    return RuleResult(rid, status, "clause", f"{rid} reason", reason_code=None,
                      rule_status=rule_status or ("DRAFT" if rid.startswith("DR") else "VERIFY"))


def _report(results=None):
    return build_loan_report(loan_reference="SYNTH-0001", sanction_date=date(2026, 3, 1), rate_type="FLOATING",
                             results=[], run_id="run-test", rule_set="test", rate_credit=results)


def test_no_inputs_shows_every_rule_not_run_in_both_places():
    model = section_model()
    rep = _report()
    assert model["rows"] == rep["rate_credit_rows"]
    assert model["summary"] == rep["rate_credit_summary"]
    assert all(r["reason"].startswith("Not run:") for r in model["rows"])


def test_same_inputs_give_identical_labels_in_findings_and_report():
    results = [_res("RR-05", "PASS"), _res("DR-01", "OBSERVATION"), _res("CR-01", "VERIFY")]
    model = section_model(results)
    rep = _report(results)
    assert model["rows"] == rep["rate_credit_rows"]
    assert model["summary"] == rep["rate_credit_summary"]


def test_draft_rules_labelled_not_enforced_on_findings_screen():
    rows = {r["rule_id"]: r for r in section_model([_res("DR-01", "OBSERVATION"), _res("DR-02", "VERIFY")])["rows"]}
    assert rows["DR-01"]["label"].startswith("Draft rule, not enforced")
    assert rows["DR-02"]["label"] == rcd.LABEL_DRAFT


def test_verify_labelled_pending_on_findings_screen():
    row = section_model([_res("RR-01", "VERIFY")])["rows"][0]
    assert row["label"] == rcd.LABEL_PENDING and row["reason"] == "RR-01 reason"


def test_summary_line_on_findings_screen_has_zero_firm():
    summary = section_model([_res("RR-05", "PASS")])["summary"]
    assert summary.endswith("0 firm results.") and summary.startswith("Rate and credit checks:")


def test_report_markdown_carries_the_same_labels():
    md = render_markdown(_report())
    for row in section_model()["rows"]:
        assert f"| {row['rule_id']} | {row['status']} | {row['label']} |" in md


def test_dr_rules_never_shown_as_active_or_firm_on_findings_screen():
    results = [_res(rid, status, rule_status="ACTIVE") for rid in ("DR-01", "DR-02")
               for status in ("PASS", "VIOLATION", "OBSERVATION")]
    model = section_model(results)
    for row in model["rows"]:
        assert row["label"].startswith("Draft rule, not enforced"), row
        assert "active" not in row["label"].lower() and "firm" not in row["label"].lower()
    assert model["summary"].endswith("0 firm results.")
    assert "6 draft" in model["summary"]  # 2 rules x 3 statuses


def test_findings_section_all_rules_not_run_with_no_inputs():
    rows = section_model()["rows"]
    assert len(rows) == 11
    assert all(r["reason"].startswith("Not run:") for r in rows)
