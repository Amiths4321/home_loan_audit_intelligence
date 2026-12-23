"""Data-mismatch inputs built from the extraction table (pure)."""
import pandas as pd

from src.risk.engine import value_mismatch
from src.risk.inputs import mismatch_inputs


def _frame(rows):
    return pd.DataFrame(rows, columns=["Document", "Field", "Value"])


def test_same_value_in_two_documents_agrees():
    inputs = mismatch_inputs(_frame([("sanction.pdf", "Loan tenure", "240 months"),
                                     ("repayment.xlsx", "Loan tenure", "240 months")]), ["Loan tenure"])
    result = value_mismatch(inputs[0], {})
    assert result.triggered is False and "agrees" in result.explanation


def test_different_values_trigger_the_indicator():
    inputs = mismatch_inputs(_frame([("sanction.pdf", "Loan tenure", "240 months"),
                                     ("repayment.xlsx", "Loan tenure", "180 months")]), ["Loan tenure"])
    result = value_mismatch(inputs[0], {})
    assert result.triggered is True
    assert result.evidence == ("sanction.pdf", "repayment.xlsx")


def test_field_in_one_document_is_not_compared():
    inputs = mismatch_inputs(_frame([("sanction.pdf", "EMI", "12000")]), ["EMI"])
    result = value_mismatch(inputs[0], {})
    assert result.triggered is False and "not available in both" in result.explanation


def test_not_found_and_blank_values_are_ignored():
    inputs = mismatch_inputs(_frame([("a.pdf", "EMI", "Not found"), ("b.pdf", "EMI", "  "),
                                     ("c.pdf", "EMI", "12000")]), ["EMI"])
    assert inputs[0]["value_a"] == "12000" and inputs[0]["value_b"] is None


def test_missing_field_or_columns_gives_no_inputs():
    assert mismatch_inputs(_frame([("a.pdf", "Other", "x")]), ["EMI"]) == []
    assert mismatch_inputs(pd.DataFrame({"x": [1]}), ["EMI"]) == []
    assert mismatch_inputs(None, ["EMI"]) == []


def test_thresholds_load_from_the_config_file_and_skip_notes():
    from src.ui.sections import _load_risk_thresholds

    cfg = _load_risk_thresholds()
    assert cfg["max_obligation_ratio_pct"] == 50
    assert cfg["income_discrepancy_pct"] == 70
    assert not any(k.startswith("_") for k in cfg)
