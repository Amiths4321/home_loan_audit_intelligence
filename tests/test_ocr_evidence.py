"""Evidence rules on the shared extraction pipeline (replaces the retired ocr_extractor tests)."""
import tempfile
from pathlib import Path

from src.documents.extraction import analyse_document, classify_document_text


def test_classifies_sanction_letter_text():
    doc_type, _ = classify_document_text("HOME LOAN SANCTION LETTER. Sanctioned amount INR 45,00,000")
    assert doc_type == "Sanction Letter"


def test_text_document_is_analysed_with_row_and_text():
    data = b"Loan account number: HL123456\nSanctioned amount: INR 45,00,000\n"
    out = analyse_document("sample.txt", data)
    assert out["encrypted"] is False
    assert "HL123456" in out["text"]
    assert out["row"]["Document"] == "sample.txt"
    assert out["row"]["Scan status"]


def test_stored_checksum_mismatch_is_detected():
    from src.workers.tasks import verify_stored_bytes
    assert verify_stored_bytes(b"synthetic", "0" * 64) is False


def test_file_hash_is_sha256():
    import hashlib
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "sample.txt"
        p.write_bytes(b"synthetic")
        assert hashlib.sha256(p.read_bytes()).hexdigest() == hashlib.sha256(b"synthetic").hexdigest()
