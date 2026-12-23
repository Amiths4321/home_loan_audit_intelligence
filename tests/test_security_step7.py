"""Step 7 security: upload validation, approver access, encryption of extracted fields. Synthetic data."""
import os

import pytest
from cryptography.fernet import Fernet

from src.security.upload_validation import (
    UploadRefused, can_approve_regulatory_rule, validate_upload,
)

PDF = b"%PDF-1.4 synthetic"
PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic"
ZIP = b"PK\x03\x04" + b"synthetic"


def test_pdf_with_pdf_signature_is_accepted():
    check = validate_upload("sanction.pdf", PDF)
    assert check.extension == ".pdf" and check.size == len(PDF)


def test_extension_that_does_not_match_contents_is_refused():
    with pytest.raises(UploadRefused):
        validate_upload("fake.pdf", b"MZ\x90\x00 executable bytes")


def test_disallowed_extension_is_refused():
    with pytest.raises(UploadRefused):
        validate_upload("script.exe", b"MZ\x90\x00")


def test_path_traversal_in_file_name_is_refused():
    for bad in ("../secret.pdf", "dir/x.pdf", "dir\\x.pdf", "..pdf"):
        with pytest.raises(UploadRefused):
            validate_upload(bad, PDF)


def test_oversize_file_is_refused():
    with pytest.raises(UploadRefused):
        validate_upload("big.pdf", PDF + b"x" * 100, max_bytes=50)


def test_empty_file_is_refused():
    with pytest.raises(UploadRefused):
        validate_upload("empty.pdf", b"")


def test_docx_and_xlsx_are_zip_containers_and_accepted():
    assert validate_upload("loan.docx", ZIP).extension == ".docx"
    assert validate_upload("schedule.xlsx", ZIP).extension == ".xlsx"


def test_png_signature_is_checked():
    assert validate_upload("scan.png", PNG).extension == ".png"
    with pytest.raises(UploadRefused):
        validate_upload("scan.png", PDF)


def test_only_regulatory_approver_role_can_approve_rules():
    assert can_approve_regulatory_rule(["REGULATORY_APPROVER"]) is True
    assert can_approve_regulatory_rule(["admin"]) is False
    assert can_approve_regulatory_rule(["auditor", "maker"]) is False
    assert can_approve_regulatory_rule([]) is False


def test_extracted_fields_round_trip_through_encryption_and_hide_plaintext(monkeypatch):
    monkeypatch.setenv("HERON_DATA_KEY", Fernet.generate_key().decode())
    from src.security import data_encryption as de
    env = de.encrypt_json({"borrower": "Asha Test Person", "pan": "ABCDE1234F", "rate": "8.75"})
    flat = " ".join(env.values())
    assert "ABCDE1234F" not in flat and "Asha" not in flat
    assert de.decrypt_json(env) == {"borrower": "Asha Test Person", "pan": "ABCDE1234F", "rate": "8.75"}
