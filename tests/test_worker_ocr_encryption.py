from cryptography.fernet import Fernet

from src.security.data_encryption import decrypt_json
from src.workers import tasks


def test_worker_encrypts_extracted_fields(monkeypatch):
    monkeypatch.setenv("HERON_DATA_KEY", Fernet.generate_key().decode())
    details = [
        {
            "Document": "synthetic.pdf",
            "Field": "borrower_name",
            "Value": "Synthetic Borrower",
            "Confidence": 0.80,
            "Review": "REQUIRES_HUMAN_VALIDATION",
        }
    ]
    row = {
        "Document": "synthetic.pdf",
        "Scan status": "Needs review - OCR engine fallback/error reported; verify extracted text",
        "Document type": "Sanction Letter",
        "Keyword score": 0.80,
        "OCR status": "PDF text extracted (OCR not needed)",
    }
    monkeypatch.setattr(tasks, "analyse_document", lambda name, data: {"row": row, "details": details, "text": "", "encrypted": False})

    result = tasks._run_ocr_payload("synthetic.pdf", b"synthetic document")
    envelope = result["extracted_fields_encrypted"]

    assert envelope["algorithm"] == "fernet-v1"
    assert "Synthetic Borrower" not in repr(result)
    assert decrypt_json(envelope) == {"fields": details}
    assert result["review_required"] is True
    assert result["extracted_field_count"] == 1
    assert result["engine_hook"] == "src.documents.extraction.analyse_document"
