"""Audit-run record and agent workflow (Step 3). Synthetic data; logs go to a temp folder."""
import json
from datetime import date
from decimal import Decimal

import pytest

from src.agents.audit_run import AuditRun, Draft, draft_summary, review_results
from src.regulatory.prepayment import LoanFacts, evaluate


@pytest.fixture
def run(tmp_path):
    r = AuditRun(loan_reference="LN-SYN-0001", log_dir=tmp_path)
    yield r
    r.finish()


def _lines(run):
    return [json.loads(l) for l in run.path.read_text(encoding="utf-8").splitlines()]


def test_run_has_unique_id_and_starts_with_masked_loan_reference(run):
    events = _lines(run)
    assert events[0]["event"] == "RUN_STARTED"
    assert events[0]["loan"] != "LN-SYN-0001"


def test_successful_step_is_logged_with_hash_not_raw_input(run):
    secret_input = {"pan": "ABCDE1234F"}
    rec = run.run_step("applicability", lambda: ["ok"], secret_input)
    assert rec["status"] == "OK" and rec["attempts"] == 1
    assert rec["model_id"] and rec["started_at"] and rec["finished_at"]
    raw = run.path.read_text(encoding="utf-8")
    assert "ABCDE1234F" not in raw
    assert len(rec["input_sha256"]) == 64


def test_failed_step_is_retried_once_then_recorded_and_next_step_still_runs(run):
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        raise RuntimeError("tool unavailable")

    failed = run.run_step("lender_scope", flaky, {})
    assert failed["status"] == "FAILED" and failed["attempts"] == 2 and calls["n"] == 2
    assert "tool unavailable" in failed["error"]
    ok = run.run_step("prepayment_rules", lambda: [1, 2], {})
    assert ok["status"] == "OK"


def test_retry_succeeds_on_second_attempt(run):
    state = {"n": 0}

    def once_bad():
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("transient")
        return "done"

    rec = run.run_step("disclosure", once_bad, {})
    assert rec["status"] == "OK" and rec["attempts"] == 2


def test_failed_steps_are_listed_at_finish_never_dropped(run):
    run.run_step("disclosure", lambda: (_ for _ in ()).throw(ValueError("x")), {})
    run.finish()
    last = _lines(run)[-1]
    assert last["event"] == "RUN_FINISHED" and last["failed_steps"] == ["disclosure"]


def test_reviewer_cannot_change_a_result_it_only_flags():
    facts = LoanFacts(sanction_date=date(2026, 3, 1), renewal_date=None, lender_subtype="COMMERCIAL_BANK",
                      borrower_individual=True, business_purpose=False, mse_borrower=None, mse_evidence_ref=None,
                      rate_type="FLOATING", floating_at_prepayment=None, sanctioned_amount=Decimal("5000000"),
                      prepayment_charge=Decimal("20000"), charge_disclosed_in_sanction_or_agreement=True,
                      charge_waived_earlier_by_lender=False, prepayment_at_lender_instance=False,
                      prepayment_date=date(2027, 6, 1), lock_in_months=0)
    results = evaluate(facts)
    before = [(r.rule_id, r.status) for r in results]
    review_results(results)
    assert [(r.rule_id, r.status) for r in results] == before
    assert all(r.status != "VIOLATION" for r in results)


def test_draft_cannot_be_exported_until_a_named_human_approves():
    d = Draft(text="Summary", cites=("PP-05",))
    with pytest.raises(PermissionError):
        d.export()
    d.approve("reviewer1")
    assert d.export() == "Summary" and d.approved_by == "reviewer1"


def test_approval_needs_a_named_approver():
    with pytest.raises(ValueError):
        Draft(text="x", cites=()).approve("  ")


def test_draft_cites_rule_ids_from_results():
    facts = LoanFacts(sanction_date=date(2024, 1, 1), renewal_date=None, lender_subtype="COMMERCIAL_BANK",
                      borrower_individual=True, business_purpose=False, mse_borrower=None, mse_evidence_ref=None,
                      rate_type="FLOATING", floating_at_prepayment=None, sanctioned_amount=None,
                      prepayment_charge=Decimal("0"), charge_disclosed_in_sanction_or_agreement=None,
                      charge_waived_earlier_by_lender=None, prepayment_at_lender_instance=None)
    d = draft_summary(evaluate(facts))
    assert "PP-01" in d.cites and d.status == "DRAFT"
