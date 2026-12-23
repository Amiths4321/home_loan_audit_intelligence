"""Drafts with human sign-off (Step 5). Synthetic loans; approvals go to a temp log."""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from src.drafting.drafts import ApprovalLog, DraftError, build_draft, export
from src.regulatory.prepayment import LoanFacts, evaluate


@pytest.fixture
def log(tmp_path):
    return ApprovalLog(tmp_path / "approvals.jsonl")


def _results(**over):
    base = dict(sanction_date=date(2026, 3, 1), renewal_date=None, lender_subtype="COMMERCIAL_BANK",
                borrower_individual=True, business_purpose=False, mse_borrower=None, mse_evidence_ref=None,
                rate_type="FLOATING", floating_at_prepayment=None, sanctioned_amount=Decimal("5000000"),
                prepayment_charge=Decimal("20000"), charge_disclosed_in_sanction_or_agreement=True,
                charge_waived_earlier_by_lender=False, prepayment_at_lender_instance=False,
                prepayment_date=date(2027, 6, 1), lock_in_months=0)
    base.update(over)
    return evaluate(LoanFacts(**base))


def test_new_draft_is_draft_and_cannot_be_exported(log):
    d = build_draft("FINDING_SUMMARY", "LN-SYN-0001", _results())
    assert d.status == "DRAFT"
    with pytest.raises(PermissionError):
        export(d, log)


def test_draft_cites_rule_ids_and_evidence_references():
    d = build_draft("FINDING_SUMMARY", "LN-SYN-0001", _results(), evidence_refs={"PP-05": "doc1 p2"})
    assert "PP-05" in d.cites and "doc1 p2" in d.evidence_refs


def test_named_approver_with_role_can_approve_then_export_works(log):
    d = build_draft("REVIEWER_NOTE", "LN-SYN-0001", _results())
    log.approve(d, "reviewer1", ["REVIEWER"], "Checked against the sanction letter and agreement")
    assert export(d, log) == d.text


def test_approval_needs_a_named_approver_a_role_and_a_rationale(log):
    d = build_draft("REVIEWER_NOTE", "LN-SYN-0001", _results())
    with pytest.raises(DraftError):
        log.approve(d, "  ", ["REVIEWER"], "Checked against the sources")
    with pytest.raises(DraftError):
        log.approve(d, "maker1", ["BRANCH_MAKER"], "Checked against the sources")
    with pytest.raises(DraftError):
        log.approve(d, "reviewer1", ["REVIEWER"], "ok")


def test_editing_text_after_approval_blocks_export(log):
    d = build_draft("FINDING_SUMMARY", "LN-SYN-0001", _results())
    log.approve(d, "reviewer1", ["REVIEWER"], "Checked against the sources")
    edited = replace(d, text=d.text + "\nExtra sentence added later.")
    with pytest.raises(PermissionError):
        export(edited, log)


def test_borrower_notice_describes_violations_only_as_under_review():
    results = _results(prepayment_charge=Decimal("20000"))
    d = build_draft("BORROWER_NOTICE", "LN-SYN-0001", results)
    assert "under review" in d.text
    assert "VIOLATION" not in d.text


def test_borrower_notice_masks_the_loan_reference_and_carries_disclaimer():
    d = build_draft("BORROWER_NOTICE", "LN-SYN-0001", _results())
    assert "LN-SYN" not in d.text and "0001" in d.text
    assert "Not a legal conclusion" in d.text


def test_a_number_not_present_in_the_sources_is_refused():
    from dataclasses import replace as _replace
    from src.drafting import drafts as dr
    results = _results()
    d = build_draft("FINDING_SUMMARY", "LN-SYN-0001", results)
    invented = _replace(d, text=d.text + "\nAmount found: 1234567")
    with pytest.raises(DraftError):
        dr._check_no_invented_numbers(invented, results, {})
    dr._check_no_invented_numbers(d, results, {})   # the untouched draft passes


def test_unknown_kind_and_empty_results_are_refused():
    with pytest.raises(DraftError):
        build_draft("MARKETING_EMAIL", "LN-SYN-0001", _results())
    with pytest.raises(DraftError):
        build_draft("FINDING_SUMMARY", "LN-SYN-0001", [])


def test_approval_is_bound_to_the_exact_text_hash(log):
    d1 = build_draft("FINDING_SUMMARY", "LN-SYN-0001", _results())
    d2 = build_draft("FINDING_SUMMARY", "LN-SYN-0002", _results())
    log.approve(d1, "reviewer1", ["REVIEWER"], "Checked against the sources")
    assert log.is_approved(d1) is True
    assert log.is_approved(d2) is False
