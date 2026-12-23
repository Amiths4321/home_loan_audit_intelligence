"""Regression tests: borrower/co-borrower extraction, INFO vs actionable severities.

Uses the synthetic clean pack (docs/Set_01_Pradeep_Clean_Case.zip) read in memory,
and small synthetic inputs for the severity rules. Nothing is written to disk.
"""
import importlib
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.documents import extraction as X  # noqa: E402

PACK = ROOT / "docs" / "Set_01_Pradeep_Clean_Case.zip"


def _sanction_text():
    fitz = pytest.importorskip("fitz")
    with zipfile.ZipFile(PACK) as zf:
        name = next(n for n in zf.namelist() if n.endswith("01_Home_Loan_Sanction_Letter.pdf"))
        doc = fitz.open(stream=zf.read(name), filetype="pdf")
        return "".join(p.get_text() for p in doc)


def test_sanction_letter_joint_borrowers_are_split_into_two_fields():
    rows = {r["Field"]: r for r in X.extract_core_loan_fields(_sanction_text(), source_label="Sanction Letter")}
    borrower, co = rows["Borrower name"], rows["Co-borrower name"]
    assert borrower["Value"] != "Not found - review"
    assert co["Value"] != "Not found - review"
    assert borrower["Value"] != co["Value"]
    assert len(borrower["Value"].split()) >= 2 and len(co["Value"].split()) >= 2
    assert "&" not in borrower["Value"] and "&" not in co["Value"]
    assert borrower["Evidence"] and co["Evidence"]


def test_sanction_letter_core_fields_are_all_found():
    rows = X.extract_core_loan_fields(_sanction_text(), source_label="Sanction Letter")
    not_found = [r["Field"] for r in rows if r["Value"] == "Not found - review"]
    assert not_found == []


def test_line_aware_pass_does_not_discard_a_valid_name_without_line_breaks():
    # Flattened text (no line boundaries) keeps the broad result instead of erasing it.
    flat = "Borrowers Ravi Kumar Rao & Meena Devi Rao Sanctioned Limit Rs. 50,00,000 Interest Rate 9.5% p.a."
    rows = {r["Field"]: r for r in X.extract_core_loan_fields(flat, source_label="Test")}
    assert rows["Borrower name"]["Value"] == "Ravi Kumar Rao"


def test_name_extraction_rejects_placeholder_and_single_word():
    rows = {r["Field"]: r for r in X.extract_core_loan_fields("Borrower: Ravi", source_label="Test")}
    assert rows["Borrower name"]["Value"] == "Not found - review"


# ---- severity rules (synthetic inputs) ---------------------------------------

@pytest.fixture(scope="module")
def app():
    import os
    os.environ.setdefault("HERONIDP_DEV_MODE", "1")
    return importlib.import_module("app_v3_themed")


def _ext(rows):
    return pd.DataFrame(rows, columns=["Document", "Field", "Value", "Page", "Confidence", "Evidence", "Method", "Review"])


def _scan(docs):
    return pd.DataFrame([{"Document": d, "Document type": t, "Scan status": "Scanned"} for d, t in docs])


def _row(doc, field, value, page=1):
    return {"Document": doc, "Field": field, "Value": value, "Page": page, "Confidence": 0.9,
            "Evidence": f"{field}: {value}", "Method": "test", "Review": "Extracted"}


def test_single_source_loan_amount_is_informational(app):
    scan = _scan([("sanction.pdf", "Sanction Letter")])
    ext = _ext([_row("sanction.pdf", "Loan amount", "Rs. 50,00,000")])
    f = app.compute_cross_document_findings(ext, scan)
    row = f[f["Field"] == "Loan amount"].iloc[0]
    assert row["Result"] == "Insufficient evidence"
    assert row["Severity"] == "Info"


def test_genuine_contradiction_stays_actionable(app):
    scan = _scan([("sanction.pdf", "Sanction Letter"), ("agreement.pdf", "Legal / Agreement")])
    ext = _ext([
        _row("sanction.pdf", "Loan amount", "Rs. 50,00,000"),
        _row("agreement.pdf", "Loan amount", "Rs. 40,00,000"),
    ])
    f = app.compute_cross_document_findings(ext, scan)
    row = f[f["Field"] == "Loan amount"].iloc[0]
    assert row["Result"] == "Potential mismatch"
    assert row["Severity"] == "Warning"


def test_field_missing_from_an_expected_document_stays_review(app):
    scan = _scan([("sanction.pdf", "Sanction Letter"), ("agreement.pdf", "Legal / Agreement")])
    ext = _ext([
        _row("sanction.pdf", "Loan amount", "Rs. 50,00,000"),
        _row("agreement.pdf", "Loan amount", "Not found - review"),
    ])
    f = app.compute_cross_document_findings(ext, scan)
    missing = f[(f["Field"] == "Loan amount") & (f["Result"] == "Field not extracted in document")]
    assert len(missing) >= 1
    assert (missing["Severity"] == "Review").all()


def test_agreeing_documents_are_consistent_and_informational(app):
    scan = _scan([("sanction.pdf", "Sanction Letter"), ("agreement.pdf", "Legal / Agreement")])
    ext = _ext([
        _row("sanction.pdf", "Loan amount", "Rs. 50,00,000"),
        _row("agreement.pdf", "Loan amount", "Rs. 50,00,000"),
    ])
    f = app.compute_cross_document_findings(ext, scan)
    row = f[f["Field"] == "Loan amount"].iloc[0]
    assert row["Result"] == "Consistent in available evidence"
    assert row["Severity"] == "Info"
