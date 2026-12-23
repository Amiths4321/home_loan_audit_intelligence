"""Loan terms extraction: penal charges, fees, dates and parties (Step 2). Pure logic.

Each value is returned with its character span in the source text, so a finding can point to it.
Values are extracted as written; nothing is inferred. Missing terms are absent from the result.
Party names are personal data: callers must mask them before display (see src/security/masking.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

_MONEY = r"(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]+)?)"
_DATE = r"(\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{4}-\d{2}-\d{2})"

PATTERNS = {
    "penal_charge_pct": re.compile(r"(?i)penal\s+(?:interest|charges?)[^\n.]{0,80}?([0-9]+(?:\.[0-9]+)?)\s*%"),
    "processing_fee_pct": re.compile(r"(?i)processing\s+fees?[^\n.]{0,60}?([0-9]+(?:\.[0-9]+)?)\s*%"),
    "processing_fee_amount": re.compile(r"(?i)processing\s+fees?[^\n.]{0,60}?" + _MONEY),
    "sanction_date": re.compile(r"(?i)sanction(?:ed)?\s+date\s*[:\-]?\s*" + _DATE),
    "disbursement_date": re.compile(r"(?i)disbursement\s+date\s*[:\-]?\s*" + _DATE),
    "agreement_date": re.compile(r"(?i)agreement\s+date\s*[:\-]?\s*" + _DATE),
    "borrower": re.compile(r"(?i)\bborrower(?:\s+name)?\s*[:\-]\s*([A-Z][A-Za-z .&'-]{2,80}?)(?=\s*(?:\n|$|,|;))"),
    "lender": re.compile(r"(?i)\blender(?:\s+name)?\s*[:\-]\s*([A-Z][A-Za-z .&'-]{2,80}?)(?=\s*(?:\n|$|,|;))"),
}


@dataclass(frozen=True)
class Term:
    name: str
    value: str          # as written in the source
    start: int
    end: int


def _money_value(raw: str) -> Optional[Decimal]:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def extract_terms(text: str) -> dict[str, Term]:
    """First match of each term, with its span. Absent terms are not in the result."""
    found: dict[str, Term] = {}
    for name, pattern in PATTERNS.items():
        m = pattern.search(text)
        if not m:
            continue
        found[name] = Term(name, m.group(1).strip(), m.start(1), m.end(1))
    return found


def parse_date(value: str) -> Optional[date]:
    """Accepts DD-MM-YYYY, DD/MM/YYYY or YYYY-MM-DD. Returns None for anything else (never guesses)."""
    v = value.strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            from datetime import datetime
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None


def penal_charge_percent(term: Optional[Term]) -> Optional[Decimal]:
    if term is None:
        return None
    try:
        return Decimal(term.value)
    except InvalidOperation:
        return None
