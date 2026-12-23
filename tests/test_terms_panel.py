"""Terms panel rows (Step 2). Synthetic text only."""
from src.ui.terms_panel import rows_for_text

TEXT = ("Borrower: Asha Test Person\nLender: Synthetic Bank Limited\n"
        "Sanction date: 15-03-2026\nPenal charges: 2.00% per annum\n"
        "Loan amount: Rs 5,000,000\nInterest rate: 8.75 %\n"
        "Property type: Residential Apartment\nValuation amount: Rs 7,200,000\n"
        "Address: Flat 4B, Synthetic Road, Sample City, mobile 98765 43210\n")


def _by_field(rows):
    return {r["Field"]: r for r in rows}


def test_every_row_is_verify_and_carries_a_source_offset():
    rows = rows_for_text("loan.pdf", TEXT)
    assert rows and all(r["Status"] == "VERIFY" for r in rows)
    assert all("-" in r["Source offset"] for r in rows)


def test_borrower_name_is_masked_like_the_case_header():
    rows = _by_field(rows_for_text("loan.pdf", TEXT))
    assert "Asha" not in rows["Borrower"]["Value"]
    assert rows["Borrower"]["Value"].startswith("A")


def test_identifiers_inside_addresses_are_masked():
    rows = _by_field(rows_for_text("loan.pdf", TEXT))
    assert "98765 43210" not in rows["Property address"]["Value"]


def test_amounts_and_dates_are_shown_as_written():
    rows = _by_field(rows_for_text("loan.pdf", TEXT))
    assert rows["Loan amount (KFS)"]["Value"] == "5000000"
    assert rows["Sanction date"]["Value"] == "15-03-2026"
    assert rows["Valuation (Rs)"]["Value"] == "7,200,000"


def test_no_terms_gives_no_rows():
    assert rows_for_text("blank.pdf", "nothing relevant here") == []
