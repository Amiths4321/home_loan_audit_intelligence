"""Extraction accuracy on controlled, fictional PDFs (real PDF text layer, real regexes).

The loan agreement mirrors the production sample: borrower and co-borrower sit in a
Role / Name / Capacity table, so the label and the value are separate text lines.
"""

import io
import logging

import fitz
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, PageBreak
from reportlab.lib.styles import getSampleStyleSheet

logging.disable(logging.CRITICAL)
import app_v3_themed as app  # noqa: E402

STY = getSampleStyleSheet()["Normal"]


def make_pdf(pages):
    buf = io.BytesIO()
    story = []
    for i, items in enumerate(pages):
        for it in items:
            story.append(Table(it) if isinstance(it, list) else Paragraph(it, STY))
        if i < len(pages) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(buf, pagesize=A4).build(story)
    return buf.getvalue()


def text_of(pdf_bytes):
    with fitz.open(stream=pdf_bytes, filetype="pdf") as d:
        return "\f".join(p.get_text() for p in d)


def fields(pdf_bytes):
    return {r["Field"]: r for r in app.extract_core_loan_fields(text_of(pdf_bytes), "t")}


AGREEMENT = make_pdf([
    ["LOAN AGREEMENT", "between Heron Housing Finance Ltd. and the following applicants:"],
    [
        [["Role", "Name", "Capacity"],
         ["Borrower", "Aarav Mehta", "Primary borrower"],
         ["Co-borrower", "Nisha Mehta", "Joint borrower"]],
        "Principal / sanctioned loan amount INR 6,000,000",
        "Interest rate / ROI 8.50% per annum, floating",
        "Tenure 240 months", "EMI INR 52,069",
    ],
])
SANCTION = make_pdf([[
    "Borrower: Aarav Mehta | Co-borrower: Nisha Mehta",
    "Sanctioned loan amount: INR 6,000,000", "Rate of interest: 8.50% per annum",
    "Loan tenure: 240 months", "EMI: INR 52,069",
]])
SCHEDULE = make_pdf([[
    "Borrower: Aarav Mehta | Co-borrower: Nisha Mehta",
    [["Opening principal", "INR 6,000,000"], ["Annual interest rate", "8.50% p.a."],
     ["Tenure", "240 months"], ["Calculated EMI (rounded)", "INR 52,069"]],
]])


def test_agreement_table_borrower_and_coborrower_extracted():
    f = fields(AGREEMENT)
    assert f["Borrower name"]["Value"] == "Aarav Mehta"
    assert f["Co-borrower name"]["Value"] == "Nisha Mehta"
    assert int(f["Borrower name"]["Page"]) == 2  # the table is on the agreement's 2nd page
    assert "Aarav Mehta" in f["Borrower name"]["Evidence"]
    assert f["Borrower name"]["Confidence"] > 0


@pytest.mark.parametrize("pdf", [AGREEMENT, SANCTION, SCHEDULE], ids=["agreement", "sanction", "schedule"])
def test_all_documents_yield_the_expected_core_fields(pdf):
    f = fields(pdf)
    assert f["Borrower name"]["Value"] == "Aarav Mehta"
    assert f["Co-borrower name"]["Value"] == "Nisha Mehta"
    assert app._parse_money(f["Loan amount"]["Value"]) == 6_000_000
    assert app._parse_rate(f["Interest rate / ROI"]["Value"]) == 8.5
    assert app._parse_tenure_months(f["Loan tenure"]["Value"]) == 240
    assert app._parse_money(f["EMI"]["Value"]) == 52_069


def test_missing_field_is_reported_missing_not_guessed():
    pdf = make_pdf([["HOME LOAN NOTE", "Interest rate 8.50% per annum", "Tenure 240 months"]])
    f = fields(pdf)
    assert f["Borrower name"]["Value"].startswith("Not found")
    assert f["Borrower name"]["Confidence"] == 0.0
    assert "MISSING" in f["Borrower name"]["Review"]
    assert f["Loan amount"]["Confidence"] == 0.0
