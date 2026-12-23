"""Stage 2 document intelligence rules: confidence bands, completeness, duplicates."""
import pytest

from src.documents.intelligence import completeness, confidence_band, duplicate_pairs

HASH_A = "a" * 64
HASH_B = "b" * 64


def test_confidence_bands_at_and_around_thresholds():
    assert confidence_band(0.85) == "HIGH"
    assert confidence_band(0.9) == "HIGH"
    assert confidence_band(0.84) == "MEDIUM"
    assert confidence_band(0.60) == "MEDIUM"
    assert confidence_band(0.59) == "LOW"
    assert confidence_band(0.0) == "LOW"
    assert confidence_band(None) == "NONE"


def test_confidence_outside_zero_to_one_is_refused():
    with pytest.raises(ValueError):
        confidence_band(1.2)
    with pytest.raises(ValueError):
        confidence_band(-0.1)


def test_confidence_thresholds_can_be_changed():
    assert confidence_band(0.7, high=0.9, medium=0.5) == "MEDIUM"


def test_completeness_reports_missing_types():
    result = completeness(["KYC", "Income / Salary Proof", "Sanction Letter"],
                          ["kyc ", "Sanction Letter", "Sanction Letter"])
    assert result.present == ("KYC", "Sanction Letter")
    assert result.missing == ("Income / Salary Proof",)
    assert result.percent == 66.7


def test_completeness_with_no_requirements_is_complete():
    result = completeness([], ["anything"])
    assert result.percent == 100.0
    assert result.missing == ()


def test_duplicate_requirements_count_once():
    result = completeness(["KYC", "kyc"], [])
    assert result.missing == ("KYC",)
    assert result.percent == 0.0


def test_exact_duplicates_pair_to_the_first_sorted_document():
    pairs = duplicate_pairs({"doc-3": HASH_A, "doc-1": HASH_A, "doc-2": HASH_B})
    assert [(p.document_id, p.duplicate_of_document_id) for p in pairs] == [("doc-3", "doc-1")]
    assert pairs[0].sha256 == HASH_A


def test_three_identical_files_give_two_pairs_to_one_original():
    pairs = duplicate_pairs({"d1": HASH_A, "d2": HASH_A, "d3": HASH_A})
    assert [(p.document_id, p.duplicate_of_document_id) for p in pairs] == [("d2", "d1"), ("d3", "d1")]


def test_unique_files_and_malformed_hashes_give_no_pairs():
    assert duplicate_pairs({"d1": HASH_A, "d2": HASH_B}) == []
    assert duplicate_pairs({"d1": "short", "d2": "short"}) == []
