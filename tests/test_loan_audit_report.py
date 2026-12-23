"""Per-loan report and portfolio summary (Step 8). Synthetic loans only."""
from datetime import date
from decimal import Decimal

from src.regulatory.prepayment import LoanFacts, evaluate
from src.reporting.loan_audit_report import build_loan_report, portfolio_summary, render_markdown

RUN = "11111111-2222-3333-4444-555555555555"


def _facts(**over):
    base = dict(sanction_date=date(2026, 3, 1), renewal_date=None, lender_subtype="COMMERCIAL_BANK",
                borrower_individual=True, business_purpose=False, mse_borrower=None, mse_evidence_ref=None,
                rate_type="FLOATING", floating_at_prepayment=None, sanctioned_amount=Decimal("5000000"),
                prepayment_charge=Decimal("20000"), charge_disclosed_in_sanction_or_agreement=True,
                charge_waived_earlier_by_lender=False, prepayment_at_lender_instance=False,
                prepayment_date=date(2027, 6, 1), lock_in_months=0)
    base.update(over)
    return LoanFacts(**base)


def _report(loan="LN-SYN-0001", **over):
    results = evaluate(_facts(**over))
    return build_loan_report(loan_reference=loan, sanction_date=date(2026, 3, 1), rate_type="FLOATING",
                             results=results, run_id=RUN, rule_set="RBI/2025-26/64 (VERIFY)",
                             generated_at="2026-12-23T00:00:00+00:00")


def test_report_masks_the_loan_reference():
    rep = _report()
    assert rep["loan_reference"] == "*******0001"
    assert "LN-SYN" not in str(rep)


def test_report_has_required_fields_and_the_audit_run_id():
    rep = _report()
    assert rep["audit_run_id"] == RUN and rep["sanction_date"] == "2026-03-01"
    assert rep["rule_set"] and rep["generated_at"]
    row = rep["findings"][0]
    for key in ("finding_id", "check", "status", "evidence_ref", "rule_ref", "effective_date", "explanation"):
        assert key in row


def test_verify_findings_are_listed_for_human_review():
    rep = _report()
    assert rep["counts"]["VERIFY"] >= 1
    assert rep["human_review_items"]
    assert rep["counts"]["VIOLATION"] == 0


def test_effective_date_is_not_shown_while_unverified():
    rep = _report()
    assert all(row["effective_date"] is None for row in rep["findings"])


def test_markdown_states_it_is_not_a_legal_conclusion():
    text = render_markdown(_report())
    assert "Not a legal conclusion" in text
    assert "| Finding |" in text


def test_portfolio_summary_counts_by_status_and_rule_and_lists_review_items():
    reps = [_report("LN-SYN-0001"), _report("LN-SYN-0002", prepayment_charge=Decimal("0"))]
    summary = portfolio_summary(reps)
    assert summary["loans"] == 2
    assert sum(summary["counts_by_status"].values()) == sum(len(r["findings"]) for r in reps)
    assert summary["counts_by_status"]["VIOLATION"] == 0
    assert any(k.startswith("PP-05:") for k in summary["counts_by_rule"])
    assert summary["human_review_items"] and all(i["loan"].startswith("*") for i in summary["human_review_items"])


def test_report_never_turns_a_result_into_a_violation():
    rep = _report()
    assert all(row["status"] != "VIOLATION" for row in rep["findings"])
