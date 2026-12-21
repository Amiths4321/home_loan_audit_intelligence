"""Line-aware borrower extraction: what must NOT be extracted, and what needs review."""

import logging

logging.disable(logging.CRITICAL)
import app_v3_themed as app  # noqa: E402


def names(text):
    rows = {r["Field"]: r for r in app.extract_core_loan_fields(text, "t")}
    return rows["Borrower name"], rows["Co-borrower name"]


def test_unfamiliar_capitalised_label_after_name_is_not_absorbed():
    b, _ = names("Borrower: Aarav Mehta\nZebra Quotient 5\nLoan amount: INR 6,000,000\n")
    assert b["Value"] == "Aarav Mehta"


def test_two_column_table_next_label_is_not_absorbed():
    text = "Applicant / primary borrower\nAarav Mehta\nZephyr Index\nValue\nCo-borrower\nNisha Mehta\nZephyr Index\n"
    b, c = names(text)
    assert (b["Value"], c["Value"]) == ("Aarav Mehta", "Nisha Mehta")


def test_same_line_neighbouring_column_is_not_absorbed():
    b, c = names("Borrower: Aarav Mehta    Zone Code 7\nCo-borrower: Nisha Mehta | Branch Pune\n")
    assert (b["Value"], c["Value"]) == ("Aarav Mehta", "Nisha Mehta")


def test_lender_signatory_and_witness_are_not_borrowers():
    text = ("Lender: Heron Housing Finance Ltd.\nAuthorised Signatory: Rahul Verma\n"
            "Witness: Priya Shah\nLoan amount: INR 6,000,000\n")
    b, c = names(text)
    assert b["Value"].startswith("Not found") and c["Value"].startswith("Not found")
    assert b["Confidence"] == 0.0


def test_signatory_row_in_role_table_is_not_a_borrower():
    text = "Role\nName\nCapacity\nAuthorised signatory\nRahul Verma\nSignatory\nWitness\nPriya Shah\nWitness\n"
    b, c = names(text)
    assert b["Value"].startswith("Not found") and c["Value"].startswith("Not found")


def test_legal_clause_mentioning_borrower_creates_no_extraction():
    text = ("The Borrower shall repay the loan in equal instalments.\n"
            "Borrower: Subject to clause 4 of this agreement\nBorrower: Subject To Clause Four\n")
    b, _ = names(text)
    assert b["Value"].startswith("Not found")


def test_missing_name_stays_missing_for_human_review():
    b, c = names("HOME LOAN NOTE\nInterest rate 8.50% per annum\nTenure 240 months\n")
    for row in (b, c):
        assert row["Value"].startswith("Not found")
        assert row["Confidence"] == 0.0 and "MISSING" in row["Review"]


def test_conflicting_candidates_require_human_review():
    b, _ = names("Borrower: Aarav Mehta\nSome text\nMore text\nBorrower: Rohan Sethi\n")
    assert b["Value"].startswith("Not found") and b["Confidence"] == 0.0
    assert "AMBIGUOUS" in b["Review"] and "Rohan Sethi" in b["Evidence"]


def test_role_and_capacity_contradiction_is_not_extracted():
    b, _ = names("Role\nName\nCapacity\nBorrower\nAarav Mehta\nJoint borrower\n")
    assert b["Value"].startswith("Not found")


def test_extracted_value_keeps_page_evidence_method_confidence_review():
    text = "Cover page\nIntro\nMore\n\fBorrower\nAarav Mehta\nPrimary borrower\nCo-borrower\nNisha Mehta\nJoint borrower\n"
    b, c = names(text)
    assert (b["Value"], c["Value"]) == ("Aarav Mehta", "Nisha Mehta")
    for row in (b, c):
        assert row["Page"] == 2
        assert "Aarav" in b["Evidence"] and row["Method"]
        assert row["Confidence"] > 0 and row["Review"]


def test_text_without_line_boundaries_is_flagged_for_human_review():
    b, _ = names("Borrower: Aarav Mehta Loan amount: INR 6,000,000 Interest rate 8.5% per annum")
    assert b["Value"] == "Aarav Mehta"
    assert "human review" in b["Review"] and b["Confidence"] < 0.9
