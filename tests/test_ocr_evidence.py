from src.document_processing.ocr_extractor import (
    classify_document, extract_document_fields, extract_structured_evidence,
    process_document, sha256_file,
)

def test_empty_text_is_unable_to_check():
    result = extract_document_fields({"sha256": "abc"}, "")
    assert result["status"] == "UNABLE_TO_CHECK"
    assert result["overall_confidence"] == 0.0
    assert result["review_required"] is True

def test_classifies_sanction_letter():
    result = classify_document("HOME LOAN SANCTION LETTER. Sanctioned amount INR 45,00,000")
    assert result["document_type"] == "SANCTION_LETTER"
    assert result["status"] == "CLASSIFIED"

def test_extracts_fields_with_review_status():
    text = "Loan account number: HL123456\nSanctioned amount: INR 45,00,000\nProperty value: Rs. 60,00,000"
    fields = extract_structured_evidence(text)
    assert fields["loan_account_number"]["value"] == "HL123456"
    assert fields["sanctioned_amount"]["value"] == "45,00,000"
    assert fields["property_value"]["value"] == "60,00,000"
    assert fields["sanctioned_amount"]["status"] == "REQUIRES_HUMAN_VALIDATION"

def test_legacy_entry_point_keeps_hash_and_marks_review():
    result = extract_document_fields(
        {"sha256": "abc"},
        "Home loan sanction letter. Loan account number: HL123456",
    )
    assert result["doc_hash"] == "abc"
    assert result["document_type"] == "SANCTION_LETTER"
    assert result["human_validation_required"] is True

def test_hash_mismatch_is_unable_to_check(tmp_path):
    file_path = tmp_path / "sample.txt"
    file_path.write_text("synthetic", encoding="utf-8")
    result = process_document(file_path, {"sha256": "wrong"})
    assert result["status"] == "UNABLE_TO_CHECK"
    assert result["reason"] == "HASH_MISMATCH"

def test_file_hash_is_sha256(tmp_path):
    file_path = tmp_path / "sample.txt"
    file_path.write_bytes(b"synthetic")
    assert len(sha256_file(file_path)) == 64
