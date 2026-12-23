"""KFS parsing, span tracking and comparison (Step 2). Synthetic text only."""
from datetime import date
from decimal import Decimal

from src.documents.kfs import compare_figures, kfs_before_sanction, parse_kfs_text

KFS_TEXT = ("Key Facts Statement\nLoan amount: Rs 5,000,000\nInterest rate: 8.75 %\n"
            "Tenure: 240 months\nEMI: Rs 43,390\n")


def test_parse_finds_each_figure_with_its_source_span():
    figs = parse_kfs_text(KFS_TEXT)
    assert figs["loan_amount"].value == Decimal("5000000")
    assert KFS_TEXT[figs["loan_amount"].start:figs["loan_amount"].end] == "5,000,000"
    assert figs["interest_rate"].value == Decimal("8.75")
    assert figs["tenure_months"].value == Decimal("240")
    assert figs["emi"].value == Decimal("43390")


def test_missing_figure_is_absent_not_invented():
    figs = parse_kfs_text("Loan amount: Rs 1,000,000")
    assert "interest_rate" not in figs and "emi" not in figs


def test_matching_figures_pass():
    figs = parse_kfs_text(KFS_TEXT)
    other = {"loan_amount": Decimal("5000000"), "interest_rate": Decimal("8.75"),
             "tenure_months": Decimal("240"), "emi": Decimal("43390")}
    results = compare_figures(figs, other, "sanction_letter")
    assert all(r.status == "PASS" and r.reason == "MATCH" for r in results)


def test_mismatch_is_verify_never_violation():
    figs = parse_kfs_text(KFS_TEXT)
    other = {"loan_amount": Decimal("5000000"), "interest_rate": Decimal("9.25"),
             "tenure_months": Decimal("240"), "emi": Decimal("43390")}
    rate = next(r for r in compare_figures(figs, other, "loan_agreement") if r.name == "interest_rate")
    assert rate.status == "VERIFY" and rate.reason == "MISMATCH"
    assert all(r.status in ("PASS", "VERIFY") for r in compare_figures(figs, other, "loan_agreement"))


def test_emi_within_one_rupee_matches():
    figs = parse_kfs_text(KFS_TEXT)
    other = {"emi": Decimal("43390.5")}
    emi = next(r for r in compare_figures(figs, other, "agreement") if r.name == "emi")
    assert emi.status == "PASS"


def test_missing_kfs_figure_is_verify():
    figs = parse_kfs_text("Loan amount: Rs 5,000,000")
    other = {"interest_rate": Decimal("8.75")}
    rate = next(r for r in compare_figures(figs, other, "sanction_letter") if r.name == "interest_rate")
    assert rate.status == "VERIFY" and rate.reason == "MISSING_KFS"


def test_missing_other_document_figure_is_verify():
    figs = parse_kfs_text(KFS_TEXT)
    amount = next(r for r in compare_figures(figs, {}, "sanction_letter") if r.name == "loan_amount")
    assert amount.status == "VERIFY" and amount.reason == "MISSING_OTHER"
    assert amount.kfs_span is not None


def test_kfs_before_sanction_passes_on_or_before_and_verifies_otherwise():
    assert kfs_before_sanction(date(2026, 3, 1), date(2026, 3, 1)).status == "PASS"
    assert kfs_before_sanction(date(2026, 3, 2), date(2026, 3, 1)).status == "VERIFY"


def test_kfs_date_missing_is_verify():
    assert kfs_before_sanction(None, date(2026, 3, 1)).reason == "MISSING_DATE"
