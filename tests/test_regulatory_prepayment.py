"""RBI pre-payment rules driven by the registry. Synthetic scenarios only."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.regulatory.prepayment import FactsError, LoanFacts, evaluate
from src.regulatory.registry import load_registry

REG_PATH = Path(__file__).resolve().parents[1] / "config" / "regulatory_rules.json"


def _facts(**over):
    base = dict(sanction_date=date(2026, 3, 1), renewal_date=None, lender_subtype="COMMERCIAL_BANK",
                borrower_individual=True, business_purpose=False, mse_borrower=None, mse_evidence_ref=None,
                rate_type="FLOATING", floating_at_prepayment=None, sanctioned_amount=Decimal("5000000"),
                prepayment_charge=Decimal("0"), charge_disclosed_in_sanction_or_agreement=True,
                charge_waived_earlier_by_lender=False, prepayment_at_lender_instance=False,
                prepayment_date=date(2027, 6, 1), lock_in_months=0, charge_added_after_sanction=None,
                sanctioned_charge_pct=None, charged_pct=None)
    base.update(over)
    return LoanFacts(**base)


def _get(results, rule_id):
    return next(r for r in results if r.rule_id == rule_id)


def _activated_registry(tmp_path, rule_ids, verified="2026-06-01"):
    """Fixture copy of the registry with the named rules ACTIVE, approved and verified (test only)."""
    data = json.loads(REG_PATH.read_text(encoding="utf-8"))
    for r in data["rules"]:
        if r["rule_id"] in rule_ids:
            r.update(status="ACTIVE", approved_by="reviewer1", approved_on="2026-06-02",
                     last_verification_date=verified)
    path = tmp_path / "reg.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_registry(path)


# ---- boundary dates -------------------------------------------------------

def test_31_december_2025_sanction_is_outside_the_2026_directions():
    results = evaluate(_facts(sanction_date=date(2025, 12, 31), prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-01").status == "NOT_APPLICABLE"
    assert all(r.rule_id != "PP-05" for r in results)


def test_1_january_2026_sanction_is_inside_the_2026_directions():
    assert _get(evaluate(_facts(sanction_date=date(2026, 1, 1))), "PP-01").status == "PASS"


def test_loan_sanctioned_before_2026_but_renewed_on_1_january_2026_is_in_scope():
    results = evaluate(_facts(sanction_date=date(2024, 6, 1), renewal_date=date(2026, 1, 1)))
    assert _get(results, "PP-01").status == "PASS"


def test_renewal_before_the_effective_date_keeps_the_loan_out_of_scope():
    results = evaluate(_facts(sanction_date=date(2024, 6, 1), renewal_date=date(2025, 12, 31),
                              prepayment_charge=Decimal("20000"), charge_added_after_sanction=False))
    assert _get(results, "PP-01").status == "NOT_APPLICABLE"


# ---- individual, floating, non-business (para 5(i)) -----------------------

def test_eligible_floating_loan_without_charge_passes():
    assert _get(evaluate(_facts()), "PP-05").status == "PASS"


def test_charge_on_eligible_loan_is_verify_while_source_is_unresolved():
    results = evaluate(_facts(prepayment_charge=Decimal("20000")))
    pp05 = _get(results, "PP-05")
    assert pp05.status == "VERIFY" and pp05.clause == "para 5(i)"
    assert any("not verified" in u or "approval" in u for u in pp05.unresolved)
    assert all(r.status != "VIOLATION" for r in results)


def test_business_purpose_loan_is_not_caught_by_the_individual_rule():
    assert _get(evaluate(_facts(business_purpose=True, prepayment_charge=Decimal("20000"))), "PP-05").status == "NOT_APPLICABLE"


def test_non_individual_borrower_is_not_caught_by_the_individual_rule():
    results = evaluate(_facts(borrower_individual=False, prepayment_charge=Decimal("20000"), mse_borrower=False))
    assert _get(results, "PP-05").status == "NOT_APPLICABLE"


# ---- lock-in (PP-09) -------------------------------------------------------

def test_charge_during_lock_in_on_eligible_loan_is_verify():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), lock_in_months=12,
                              prepayment_date=date(2026, 6, 1), sanction_date=date(2026, 3, 1)))
    assert _get(results, "PP-09").status == "VERIFY"


def test_lock_in_that_has_ended_passes():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), lock_in_months=12,
                              prepayment_date=date(2028, 6, 1), sanction_date=date(2026, 3, 1)))
    assert _get(results, "PP-09").status == "PASS"


def test_lock_in_recorded_without_prepayment_date_is_insufficient_not_pass():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), lock_in_months=12, prepayment_date=None))
    pp09 = _get(results, "PP-09")
    assert pp09.status == "VERIFY" and pp09.reason_code == "INSUFFICIENT_EVIDENCE"
    assert "prepayment_date" in pp09.missing_inputs


def test_lock_in_months_missing_is_insufficient():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), lock_in_months=None))
    assert _get(results, "PP-09").reason_code == "INSUFFICIENT_EVIDENCE"


# ---- hybrid loans (para 5(iv)) ---------------------------------------------

def test_hybrid_loan_in_fixed_phase_is_not_caught_by_the_floating_rule():
    results = evaluate(_facts(rate_type="DUAL", floating_at_prepayment=False, prepayment_charge=Decimal("20000"),
                              sanctioned_charge_pct=Decimal("2"), charged_pct=Decimal("2")))
    assert _get(results, "PP-05").status == "NOT_APPLICABLE"
    assert _get(results, "PP-11").status == "PASS"


def test_hybrid_loan_in_floating_phase_is_caught_by_the_floating_rule():
    results = evaluate(_facts(rate_type="DUAL", floating_at_prepayment=True, prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-05").status == "VERIFY"


def test_hybrid_loan_without_phase_at_prepayment_is_insufficient_not_violation():
    results = evaluate(_facts(rate_type="DUAL", floating_at_prepayment=None, prepayment_charge=Decimal("20000")))
    pp05 = _get(results, "PP-05")
    assert pp05.reason_code == "INSUFFICIENT_EVIDENCE"
    assert all(r.status != "VIOLATION" for r in results)


# ---- PP-11 policy consistency (fixed rate) ---------------------------------

def test_pp11_above_sanctioned_percentage_is_observation_not_violation():
    results = evaluate(_facts(rate_type="FIXED", prepayment_charge=Decimal("20000"),
                              sanctioned_charge_pct=Decimal("2"), charged_pct=Decimal("3")))
    pp11 = _get(results, "PP-11")
    assert pp11.status == "OBSERVATION"
    assert pp11.kind == "POLICY_CONSISTENCY"
    assert "not an RBI finding" in pp11.explanation
    assert pp11.enforceable is False


def test_pp11_never_reports_violation_even_when_rule_is_activated(tmp_path):
    reg = _activated_registry(tmp_path, {"PP-11"})
    results = evaluate(_facts(rate_type="FIXED", prepayment_charge=Decimal("20000"),
                              sanctioned_charge_pct=Decimal("2"), charged_pct=Decimal("3")), registry=reg)
    assert _get(results, "PP-11").status == "OBSERVATION"


def test_fixed_rate_charge_without_percentages_is_insufficient():
    results = evaluate(_facts(rate_type="FIXED", prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-11").reason_code == "INSUFFICIENT_EVIDENCE"


# ---- subtype (PP-02): explicit, required, supported ------------------------

def test_missing_lender_subtype_is_insufficient_not_assumed():
    results = evaluate(_facts(lender_subtype=None))
    pp02 = _get(results, "PP-02")
    assert pp02.status == "VERIFY" and pp02.reason_code == "INSUFFICIENT_EVIDENCE"


@pytest.mark.parametrize("bad", ["NBFC", "BANK", "FOREIGN_BANK_BRANCH", "commercial bank", ""])
def test_ambiguous_or_unsupported_subtype_is_rejected(bad):
    with pytest.raises(FactsError):
        _facts(lender_subtype=bad)


def test_hfc_subtype_is_verify_scope_not_enforceable():
    results = evaluate(_facts(lender_subtype="HFC", prepayment_charge=Decimal("20000")))
    pp02 = _get(results, "PP-02")
    assert pp02.status == "VERIFY" and pp02.reason_code == "UNVERIFIED_SCOPE"
    assert len(results) == 2 and all(r.status != "VIOLATION" for r in results)


def test_small_finance_bank_business_loan_under_50_lakh_is_verify_not_violation():
    results = evaluate(_facts(lender_subtype="SMALL_FINANCE_BANK", borrower_individual=True, business_purpose=True,
                              sanctioned_amount=Decimal("4000000"), prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-06").status == "VERIFY"


def test_commercial_bank_business_loan_with_charge_is_verify_under_no_charge_rule():
    results = evaluate(_facts(lender_subtype="COMMERCIAL_BANK", borrower_individual=True, business_purpose=True,
                              prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-06").clause == "para 5(ii)(a)"


# ---- MSE evidence (PP-06) --------------------------------------------------

def test_non_individual_business_loan_without_mse_status_is_insufficient():
    results = evaluate(_facts(borrower_individual=False, business_purpose=True, mse_borrower=None,
                              prepayment_charge=Decimal("20000")))
    pp06 = _get(results, "PP-06")
    assert pp06.reason_code == "INSUFFICIENT_EVIDENCE" and "mse_borrower" in pp06.missing_inputs


def test_mse_status_without_documented_evidence_is_insufficient():
    results = evaluate(_facts(borrower_individual=False, business_purpose=True, mse_borrower=True,
                              mse_evidence_ref=None, prepayment_charge=Decimal("20000")))
    pp06 = _get(results, "PP-06")
    assert pp06.reason_code == "INSUFFICIENT_EVIDENCE" and "mse_evidence_ref" in pp06.missing_inputs


def test_mse_status_with_evidence_reference_is_assessed():
    results = evaluate(_facts(borrower_individual=False, business_purpose=True, mse_borrower=True,
                              mse_evidence_ref="MSE-CERT-SYN-001", lender_subtype="COMMERCIAL_BANK",
                              prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-06").status == "VERIFY"


def test_non_individual_non_mse_business_loan_is_not_applicable_to_para_5ii():
    results = evaluate(_facts(borrower_individual=False, business_purpose=True, mse_borrower=False,
                              mse_evidence_ref=None, prepayment_charge=Decimal("20000")))
    assert _get(results, "PP-06").status == "NOT_APPLICABLE"


# ---- disclosure, waiver, lender-initiated, pre-2026 ------------------------

def test_undisclosed_charge_is_verify():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), charge_disclosed_in_sanction_or_agreement=False))
    assert _get(results, "PP-07").status == "VERIFY"


def test_charge_for_a_fee_waived_earlier_is_verify():
    results = evaluate(_facts(prepayment_charge=Decimal("20000"), charge_waived_earlier_by_lender=True))
    assert _get(results, "PP-08").status == "VERIFY"


def test_lender_initiated_prepayment_with_charge_is_verify():
    results = evaluate(_facts(prepayment_at_lender_instance=True, prepayment_charge=Decimal("1000")))
    assert _get(results, "PP-04").status == "VERIFY"


def test_pre_2026_loan_with_charge_added_after_sanction_is_verify_because_pp10_has_no_verified_date():
    results = evaluate(_facts(sanction_date=date(2024, 1, 1), prepayment_charge=Decimal("20000"),
                              charge_added_after_sanction=True))
    pp10 = _get(results, "PP-10")
    assert pp10.status == "VERIFY" and any("effective date" in u for u in pp10.unresolved)


def test_pp10_cannot_be_activated_without_a_verified_effective_date(tmp_path):
    from src.regulatory.registry import RegistryError
    with pytest.raises(RegistryError):
        _activated_registry(tmp_path, {"PP-10"})


def test_pre_2026_loan_with_charge_in_contract_is_not_a_retrospective_breach():
    results = evaluate(_facts(sanction_date=date(2024, 1, 1), prepayment_charge=Decimal("20000"),
                              charge_added_after_sanction=False))
    assert _get(results, "PP-10").status == "VERIFY"


# ---- missing and invalid input ---------------------------------------------

def test_missing_purpose_is_insufficient_evidence_not_violation():
    results = evaluate(_facts(business_purpose=None, prepayment_charge=Decimal("20000")))
    pp05 = _get(results, "PP-05")
    assert pp05.status == "VERIFY" and pp05.reason_code == "INSUFFICIENT_EVIDENCE"
    assert all(r.status != "VIOLATION" for r in results)


def test_missing_sanction_date_gives_insufficient_evidence():
    results = evaluate(_facts(sanction_date=None))
    assert [r.reason_code for r in results] == ["INSUFFICIENT_EVIDENCE"]


def test_negative_charge_is_refused():
    with pytest.raises(FactsError):
        _facts(prepayment_charge=Decimal("-1"))


def test_unknown_rate_type_is_refused():
    with pytest.raises(FactsError):
        _facts(rate_type="VARIABLE")


def test_prepayment_before_sanction_is_refused():
    with pytest.raises(FactsError):
        _facts(sanction_date=date(2026, 3, 1), prepayment_date=date(2026, 2, 1))


def test_percentage_outside_0_to_100_is_refused():
    with pytest.raises(FactsError):
        _facts(sanctioned_charge_pct=Decimal("150"))


# ---- VERIFY cannot produce a confirmed violation; activation can ----------

def test_verify_rules_never_produce_a_violation_for_any_scenario():
    scenarios = [
        _facts(prepayment_charge=Decimal("20000")),
        _facts(rate_type="DUAL", floating_at_prepayment=True, prepayment_charge=Decimal("20000")),
        _facts(prepayment_charge=Decimal("20000"), charge_disclosed_in_sanction_or_agreement=False),
        _facts(prepayment_at_lender_instance=True, prepayment_charge=Decimal("1000")),
        _facts(sanction_date=date(2024, 1, 1), prepayment_charge=Decimal("20000"), charge_added_after_sanction=True),
    ]
    for facts in scenarios:
        for r in evaluate(facts):
            assert r.status != "VIOLATION", (r.rule_id, r.explanation)
            assert r.enforceable is False


def test_activated_and_approved_rule_may_report_violation(tmp_path):
    reg = _activated_registry(tmp_path, {"PP-05"})
    assert _get(evaluate(_facts(prepayment_charge=Decimal("20000")), registry=reg), "PP-05").status == "VIOLATION"


def test_registry_loads_with_every_rule_verify_and_no_fabricated_dates():
    reg = load_registry(REG_PATH)
    for rule in reg.all():
        assert rule.status == ("DRAFT" if rule.rule_id in {"DR-01", "DR-02"} else "VERIFY")
        assert rule.last_verification_date is None
        assert rule.official_source_url.startswith("https://rbi.org.in/")
    assert reg.get("PP-10").effective_date is None
    assert reg.get("PP-11").kind == "POLICY_CONSISTENCY"
