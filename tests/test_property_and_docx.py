"""Property terms and DOCX handling (Step 2). Synthetic data only."""
from datetime import date
from decimal import Decimal
from io import BytesIO

from src.documents.extraction import extract_document_text
from src.documents.property import extract_property_terms, valuation_amount, valuation_date

PROPERTY_TEXT = ("Property type: Residential Apartment\n"
                 "Valuation amount: Rs 7,200,000\n"
                 "Valuation date: 10-03-2026\n"
                 "Address: Flat 4B, Test Tower, Synthetic Road, Sample City\n"
                 "Title deed no: TD-2026-0042\n")


def test_property_terms_extracted_with_spans():
    terms = extract_property_terms(PROPERTY_TEXT)
    assert terms["property_type"].value == "Residential Apartment"
    assert terms["title_deed_ref"].value == "TD-2026-0042"
    assert PROPERTY_TEXT[terms["valuation_amount"].start:terms["valuation_amount"].end] == "7,200,000"


def test_valuation_amount_and_date_parse():
    terms = extract_property_terms(PROPERTY_TEXT)
    assert valuation_amount(terms["valuation_amount"]) == Decimal("7200000")
    assert valuation_date(terms["valuation_date"]) == date(2026, 3, 10)


def test_missing_property_terms_are_absent():
    terms = extract_property_terms("Loan amount: Rs 5,000,000")
    assert "valuation_amount" not in terms and "property_address" not in terms
    assert valuation_amount(None) is None and valuation_date(None) is None


def test_address_is_captured_as_written_for_masking_by_caller():
    terms = extract_property_terms(PROPERTY_TEXT)
    assert "Synthetic Road" in terms["property_address"].value


def test_docx_text_is_extracted_including_tables():
    from docx import Document
    doc = Document()
    doc.add_paragraph("Property type: Residential Apartment")
    doc.add_paragraph("Valuation amount: Rs 7,200,000")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Title deed no"
    table.rows[0].cells[1].text = "TD-2026-0042"
    buf = BytesIO()
    doc.save(buf)
    text, note = extract_document_text("valuation.docx", buf.getvalue())
    assert "Valuation amount: Rs 7,200,000" in text
    assert "TD-2026-0042" in text
    assert "DOCX text extracted" in note
    terms = extract_property_terms(text)
    assert valuation_amount(terms["valuation_amount"]) == Decimal("7200000")
