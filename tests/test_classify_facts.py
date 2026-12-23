"""Explicit lender subtype and rate type detection. Synthetic text only."""
from src.documents.classify_facts import find_rate_type, find_subtype


def test_named_subtype_is_suggested_with_span():
    text = "This loan is issued by Synthetic Small Finance Bank Limited."
    s = find_subtype(text)
    assert s.value == "SMALL_FINANCE_BANK" and text[s.start:s.end].lower() == "small finance bank"


def test_bank_name_alone_does_not_suggest_a_subtype():
    assert find_subtype("Lender: Synthetic Bank Limited") is None


def test_stated_floating_rate_is_suggested():
    assert find_rate_type("Interest rate: floating rate linked to benchmark").value == "FLOATING"


def test_conflicting_rate_statements_are_not_suggested():
    assert find_rate_type("fixed rate for 3 years, then floating rate") is None


def test_no_rate_statement_gives_no_suggestion():
    assert find_rate_type("Loan amount: Rs 5,000,000") is None
