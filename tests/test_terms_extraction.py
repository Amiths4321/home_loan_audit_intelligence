"""Loan terms extraction: penal charges, fees, dates, parties (Step 2). Synthetic text only."""
from datetime import date

from src.documents.terms import extract_terms, parse_date, penal_charge_percent

TEXT = ("Borrower: Asha Test Person\nLender: Synthetic Bank Limited\n"
        "Sanction date: 15-03-2026\nDisbursement date: 2026-04-01\n"
        "Processing fee: 0.5 %\nPenal charges: 2.00% per annum on overdue instalments\n")


def test_parties_are_extracted_with_spans():
    terms = extract_terms(TEXT)
    assert terms["borrower"].value == "Asha Test Person"
    assert terms["lender"].value == "Synthetic Bank Limited"
    assert TEXT[terms["borrower"].start:terms["borrower"].end] == "Asha Test Person"


def test_dates_are_extracted_and_parsed_without_guessing():
    terms = extract_terms(TEXT)
    assert parse_date(terms["sanction_date"].value) == date(2026, 3, 15)
    assert parse_date(terms["disbursement_date"].value) == date(2026, 4, 1)
    assert parse_date("31/02/2026") is None
    assert parse_date("March 2026") is None


def test_penal_charge_percentage_is_extracted():
    terms = extract_terms(TEXT)
    assert penal_charge_percent(terms.get("penal_charge_pct")) is not None
    assert str(penal_charge_percent(terms["penal_charge_pct"])) == "2.00"


def test_processing_fee_percentage_is_extracted():
    assert extract_terms(TEXT)["processing_fee_pct"].value == "0.5"


def test_processing_fee_amount_is_extracted_when_written_in_rupees():
    terms = extract_terms("Processing fee: Rs 25,000 plus GST")
    assert terms["processing_fee_amount"].value == "25,000"


def test_missing_terms_are_absent_not_invented():
    terms = extract_terms("Loan amount: Rs 5,000,000")
    for name in ("penal_charge_pct", "sanction_date", "borrower", "lender", "processing_fee_pct"):
        assert name not in terms


def test_penal_charge_without_percentage_is_not_extracted():
    assert "penal_charge_pct" not in extract_terms("Penal charges as per board policy.")


def test_unparseable_penal_value_returns_none():
    assert penal_charge_percent(None) is None
