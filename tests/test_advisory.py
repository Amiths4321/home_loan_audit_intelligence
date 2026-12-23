"""Advisory analytics (Step 4). Synthetic data only."""
import pytest

from src.advisory.advisory import (
    AdvisoryError, emi_anomalies, emi_jumps, fairness_report, fee_anomalies, risk_score, robust_outliers,
)


def test_penal_charge_outlier_is_flagged_as_advisory():
    flags = fee_anomalies([500, 520, 480, 510, 495, 9000])
    assert [f.index for f in flags] == [5]
    assert all(f.status == "ADVISORY" for f in flags)


def test_no_outlier_when_values_are_similar_or_too_few():
    assert robust_outliers([500, 510, 505, 498]) == []
    assert robust_outliers([1, 1000]) == []


def test_zero_spread_gives_no_flags():
    assert robust_outliers([7, 7, 7, 7, 7]) == []


def test_sudden_emi_jump_is_flagged_over_20_percent():
    emis = [24500, 24500, 24500, 31000, 31000]
    assert emi_jumps(emis) == [3]
    flags = emi_anomalies(emis)
    assert flags[0].kind == "EMI_JUMP" and flags[0].status == "ADVISORY"


def test_small_emi_change_is_not_flagged():
    assert emi_jumps([24500, 25000, 25400]) == []


def test_emi_jump_threshold_is_adjustable():
    assert emi_jumps([100, 115], pct=10) == [1]
    assert emi_jumps([100, 115], pct=20) == []


def test_risk_score_is_advisory_and_reports_model_version_and_training_description():
    s = risk_score(foir_pct=50, ltv_pct=60, open_flags=2)
    assert s.status == "ADVISORY"
    assert s.model_version == "advisory-stats-1.0"
    assert "synthetic" in s.trained_on
    assert 0 <= s.value <= 100
    assert "Does not change any rule result" in s.note


def test_risk_score_increases_with_inputs_and_is_capped():
    low = risk_score(10, 10, 0).value
    high = risk_score(90, 90, 8).value
    assert high > low
    assert risk_score(500, 500, 500).value == 100.0


def test_negative_inputs_are_refused():
    with pytest.raises(AdvisoryError):
        risk_score(-1, 10, 0)
    with pytest.raises(AdvisoryError):
        risk_score(10, 10, -1)


def test_risk_score_is_a_separate_type_not_a_rule_status():
    s = risk_score(10, 10, 0)
    assert not hasattr(s, "enforceable")
    assert s.value is not None


def test_fairness_report_counts_flag_rates_per_permitted_group():
    records = [{"lender_subtype": "COMMERCIAL_BANK", "flag": True}, {"lender_subtype": "COMMERCIAL_BANK", "flag": False},
               {"lender_subtype": "NBFC_UL", "flag": False}, {"lender_subtype": "NBFC_UL", "flag": False}]
    rows = {r.group: r for r in fairness_report(records, "lender_subtype", "flag")}
    assert rows["COMMERCIAL_BANK"].rate == 0.5 and rows["NBFC_UL"].rate == 0.0


def test_fairness_refuses_protected_characteristics():
    for attr in ("gender", "religion", "caste", "age"):
        with pytest.raises(AdvisoryError):
            fairness_report([], attr, "flag")


def test_fairness_limits_to_permitted_groups_only():
    records = [{"loan_purpose": "HOME", "flag": True}, {"loan_purpose": "OTHER", "flag": True}]
    rows = fairness_report(records, "loan_purpose", "flag", permitted_groups=["HOME"])
    assert [r.group for r in rows] == ["HOME"]
