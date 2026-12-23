"""Tests: primary salary extraction and comparison, required-document checklist, table EMI.

Synthetic inputs only. Nothing is written to disk.
"""
import importlib
import io
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.documents import extraction as X  # noqa: E402


# ---- primary salary extraction ------------------------------------------------

def test_primary_net_monthly_salary_is_extracted_and_co_borrower_is_not():
    text = ("Primary Net Monthly Salary Rs. 1,52,000 (Gross: Rs. 2,10,000) "
            "Co-Borrower Net Monthly Salary Rs. 60,000")
    rows = X.extract_salary_rows(text, "test")
    assert len(rows) == 1
    assert rows[0]["Field"] == "Primary monthly salary"
    assert rows[0]["Value"].replace(" ", "") == "Rs.1,52,000"


def test_statement_primary_credit_pattern_is_extracted():
    text = "Net Salary Credits Rs. 1,52,000/month (Pri) & Rs. 60,000/month (Co) = Rs. 2,12,000"
    rows = X.extract_salary_rows(text, "test")
    assert rows and rows[0]["Value"].replace(" ", "") == "Rs.1,52,000"


def test_no_labelled_salary_means_no_row():
    assert X.extract_salary_rows("Monthly income is mentioned here without a figure.", "test") == []


# ---- amortisation table (xlsx) -------------------------------------------------

def _schedule_xlsx(emi="73765"):
    rows = [["SYNTHETIC TRAINING SCHEDULE", None, None, None],
            [None, None, None, None],
            ["Installment", "Due Date", "Opening Balance", "EMI"],
            [1, "2026-10-05", "100000", emi],
            [2, "2026-11-05", "98000", emi],
            [3, "2026-12-05", "96000", emi]]
    frame = pd.DataFrame(rows)
    buf = io.BytesIO()
    frame.to_excel(buf, header=False, index=False)
    return buf.getvalue()


def test_emi_is_read_from_amortisation_table_past_the_banner():
    rows = X.extract_schedule_table_rows(_schedule_xlsx(), "schedule.xlsx")
    emi = [r for r in rows if r["Field"] == "EMI"]
    assert len(emi) == 1
    assert "73765" in emi[0]["Value"].replace(",", "")


def test_tenure_is_not_derived_from_schedule_row_count():
    rows = X.extract_schedule_table_rows(_schedule_xlsx(), "schedule.xlsx")
    assert not any(r["Field"] == "Loan tenure" for r in rows)


# ---- findings (through the application's own functions) -----------------------

@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("HERONIDP_DEV_MODE", "1")
    return importlib.import_module("app_v3_themed")


def _ext(rows):
    return pd.DataFrame(rows, columns=["Document", "Field", "Value", "Page", "Confidence", "Evidence", "Method", "Review"])


def _row(doc, field, value):
    return {"Document": doc, "Field": field, "Value": value, "Page": 1, "Confidence": 0.9,
            "Evidence": f"{field}: {value}", "Method": "test", "Review": "Extracted"}


def _scan(docs):
    return pd.DataFrame([{"Document": d, "Document type": t, "Scan status": "Scanned"} for d, t in docs])


def _salary_case(app, salary_a, salary_b):
    scan = _scan([("slip.pdf", "Income / Salary Proof"), ("statement.pdf", "Bank Statement")])
    ext = _ext([_row("slip.pdf", "Primary monthly salary", salary_a),
                _row("statement.pdf", "Primary monthly salary", salary_b)])
    return app.compute_cross_document_findings(ext, scan)


def test_salary_mismatch_beyond_tolerance_is_a_warning(app):
    f = _salary_case(app, "Rs. 1,52,000", "Rs. 1,24,000")
    row = f[f["Field"] == "Primary monthly salary"].iloc[0]
    assert row["Result"] == "Potential mismatch"
    assert row["Severity"] == "Warning"


def test_salary_agreement_within_tolerance_is_info(app):
    f = _salary_case(app, "Rs. 1,52,000", "Rs. 1,52,000")
    row = f[f["Field"] == "Primary monthly salary"].iloc[0]
    assert row["Result"] == "Consistent in available evidence"
    assert row["Severity"] == "Info"


def test_required_document_missing_is_a_warning(app):
    scan = _scan([("app.pdf", "Loan Application")])
    f = app.compute_cross_document_findings(_ext([_row("app.pdf", "EMI", "Rs. 73,765")]), scan)
    missing = f[(f["Result"] == "Required document missing") & (f["Field"] == "KYC / Identity")]
    assert len(missing) == 1
    assert missing.iloc[0]["Severity"] == "Warning"


def test_unclassified_document_makes_required_type_review_not_missing(app):
    scan = _scan([("app.pdf", "Loan Application"), ("scan.pdf", "Unknown / review")])
    f = app.compute_cross_document_findings(_ext([_row("app.pdf", "EMI", "Rs. 73,765")]), scan)
    row = f[(f["Field"] == "Income / Salary Proof")].iloc[0]
    assert row["Result"] == "Required document not identified"
    assert row["Severity"] == "Review"


def test_required_document_present_produces_no_required_finding(app):
    types = ["KYC / Identity", "Loan Application", "Income / Salary Proof", "Bank Statement",
             "Sanction Letter", "Property / Collateral"]
    scan = _scan([(f"d{i}.pdf", t) for i, t in enumerate(types)])
    f = app.compute_cross_document_findings(_ext([_row("d1.pdf", "EMI", "Rs. 73,765")]), scan)
    assert not f["Result"].str.startswith("Required").any()
