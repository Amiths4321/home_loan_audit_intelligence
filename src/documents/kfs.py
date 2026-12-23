"""Key Facts Statement (KFS) field extraction and comparison (Step 2). Pure logic.

* parse_kfs_text: finds loan amount, interest rate, tenure and EMI in text, with the character span of
  each value so a finding can point to the exact place in the source.
* compare_figures: compares KFS figures with the sanction letter and agreement. A mismatch is reported
  as VERIFY (human review), never as a violation, because the KFS rule itself is not yet verified.
* kfs_before_sanction: checks the KFS date against the sanction date (para of the KFS circular: VERIFY
  until the circular is read).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

_MONEY = r"(?:Rs\.?|INR|₹)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)"
PATTERNS = {
    "loan_amount": re.compile(r"(?i)loan\s+amount\s*[:\-]?\s*" + _MONEY),
    "interest_rate": re.compile(r"(?i)interest\s+rate\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)\s*%"),
    "tenure_months": re.compile(r"(?i)tenure\s*[:\-]?\s*([0-9]+)\s*months?"),
    "emi": re.compile(r"(?i)\bemi\s*[:\-]?\s*" + _MONEY),
}
TOLERANCE = {"loan_amount": Decimal("1"), "emi": Decimal("1"), "interest_rate": Decimal("0.01"),
             "tenure_months": Decimal("0")}


@dataclass(frozen=True)
class Figure:
    name: str
    value: Decimal
    start: int          # character offset in the source text (inclusive)
    end: int            # character offset (exclusive)


def _dec(raw: str) -> Optional[Decimal]:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def parse_kfs_text(text: str) -> dict[str, Figure]:
    """First match of each figure, with its character span. Missing figures are absent from the dict."""
    found: dict[str, Figure] = {}
    for name, pattern in PATTERNS.items():
        m = pattern.search(text)
        if not m:
            continue
        value = _dec(m.group(1))
        if value is None:
            continue
        found[name] = Figure(name, value, m.start(1), m.end(1))
    return found


@dataclass(frozen=True)
class Comparison:
    name: str
    status: str            # PASS or VERIFY
    kfs_value: Optional[Decimal]
    other_value: Optional[Decimal]
    other_source: str
    reason: str            # MATCH, MISMATCH, MISSING_KFS, MISSING_OTHER
    kfs_span: Optional[tuple] = None


def compare_figures(kfs: dict[str, Figure], other: dict[str, Decimal], other_source: str) -> list[Comparison]:
    out = []
    for name in PATTERNS:
        k = kfs.get(name)
        o = other.get(name)
        if k is None:
            out.append(Comparison(name, "VERIFY", None, o, other_source, "MISSING_KFS"))
            continue
        if o is None:
            out.append(Comparison(name, "VERIFY", k.value, None, other_source, "MISSING_OTHER",
                                  (k.start, k.end)))
            continue
        same = abs(k.value - o) <= TOLERANCE[name]
        out.append(Comparison(name, "PASS" if same else "VERIFY", k.value, o, other_source,
                              "MATCH" if same else "MISMATCH", (k.start, k.end)))
    return out


def kfs_before_sanction(kfs_date: Optional[date], sanction_date: Optional[date]) -> Comparison:
    if kfs_date is None or sanction_date is None:
        return Comparison("kfs_before_sanction", "VERIFY", None, None, "dates", "MISSING_DATE")
    if kfs_date <= sanction_date:
        return Comparison("kfs_before_sanction", "PASS", None, None, "dates", "MATCH")
    return Comparison("kfs_before_sanction", "VERIFY", None, None, "dates", "MISMATCH")
