"""Tests for the rule-based risk engine. Synthetic inputs only; no database."""
import pytest

from src.risk import engine as r


def _by_code(results):
    return {x.code: x for x in results}


def test_unconfigured_thresholds_are_not_evaluated_and_never_trigger():
    res = _by_code(r.evaluate_all({"declared_income": 100000, "documented_income": 10000,
                                   "obligation_ratio_pct": 90}, {}))
    assert res["INC-DISC"].configured is False and res["INC-DISC"].triggered is False
    assert res["AFF-RATIO"].configured is False and res["AFF-RATIO"].triggered is False
    assert "not configured" in res["INC-DISC"].explanation


def test_income_discrepancy_triggers_only_above_configured_limit():
    cfg = {"income_discrepancy_pct": 10.0}
    within = r.income_discrepancy({"declared_income": 100000, "documented_income": 95000}, cfg)
    beyond = r.income_discrepancy({"declared_income": 100000, "documented_income": 80000}, cfg)
    assert within.configured and not within.triggered
    assert beyond.configured and beyond.triggered
    assert beyond.inputs["threshold_pct"] == 10.0


def test_income_discrepancy_missing_input_is_not_evaluated():
    res = r.income_discrepancy({"declared_income": 100000, "documented_income": None},
                               {"income_discrepancy_pct": 10})
    assert res.triggered is False
    assert "missing" in res.explanation


def test_affordability_uses_configured_limit():
    cfg = {"max_obligation_ratio_pct": 50}
    assert r.affordability_ratio({"obligation_ratio_pct": 40}, cfg).triggered is False
    assert r.affordability_ratio({"obligation_ratio_pct": 60}, cfg).triggered is True


def test_missing_documents_needs_configured_list():
    unconfigured = r.missing_documents({"present_types": ["KYC"]}, {})
    assert unconfigured.configured is False
    res = r.missing_documents({"required_types": ["KYC", "SALARY_SLIP"], "present_types": ["KYC"]}, {})
    assert res.configured and res.triggered
    assert res.evidence == ("absent: SALARY_SLIP",)


def test_value_mismatch_is_case_and_space_insensitive():
    same = r.value_mismatch({"field": "Tenure", "value_a": " 240 months ", "value_b": "240 Months"}, {})
    diff = r.value_mismatch({"field": "Tenure", "value_a": "240", "value_b": "180"}, {})
    assert same.triggered is False
    assert diff.triggered is True


def test_value_mismatch_without_both_values_is_not_evaluated():
    res = r.value_mismatch({"field": "EMI", "value_a": "1000", "value_b": None}, {})
    assert res.triggered is False


def test_every_result_has_explanation_and_human_review_flag():
    for res in r.evaluate_all({}, {}):
        assert res.explanation
        assert res.human_review_required is True


def test_override_requires_reason_and_keeps_original_result():
    original = r.value_mismatch({"field": "EMI", "value_a": "1", "value_b": "2"}, {})
    with pytest.raises(ValueError):
        r.apply_override(original, r.Override(original.code, "reviewer1", "   "))
    kept = r.apply_override(original, r.Override(original.code, "reviewer1", " Confirmed with employer letter "))
    assert kept["result"] is original
    assert kept["result"].triggered is True
    assert kept["override"] == {"actor": "reviewer1", "reason": "Confirmed with employer letter"}


def test_override_rejects_mismatched_indicator_and_missing_reviewer():
    original = r.value_mismatch({"field": "EMI", "value_a": "1", "value_b": "2"}, {})
    with pytest.raises(ValueError):
        r.apply_override(original, r.Override("INC-DISC", "reviewer1", "reason"))
    with pytest.raises(ValueError):
        r.apply_override(original, r.Override(original.code, "", "reason"))
