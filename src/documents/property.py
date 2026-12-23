"""Property document terms: valuation, type, address and title reference (Step 2). Pure logic.

Values are extracted as written, with character spans. Nothing is inferred. The address is
personal-location data and must be masked before display by the caller.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional

from src.documents.terms import parse_date

PATTERNS = {
    "valuation_amount": re.compile(r"(?i)(?:market\s+)?valuation(?:\s+amount)?\s*[:\-]?\s*(?:Rs\.?|INR|₹)\s*([0-9][0-9,]*(?:\.[0-9]+)?)"),
    "valuation_date": re.compile(r"(?i)valuation\s+date\s*[:\-]?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{4}-\d{2}-\d{2})"),
    "property_type": re.compile(r"(?i)property\s+type\s*[:\-]\s*([A-Za-z][A-Za-z /-]{2,40}?)(?=\s*(?:\n|$|,|;))"),
    "property_address": re.compile(r"(?i)(?:property\s+)?address\s*[:\-]\s*([^\n]{5,200})"),
    "title_deed_ref": re.compile(r"(?i)(?:title\s+deed|sale\s+deed|deed)\s*(?:no\.?|number|ref(?:erence)?)?\s*[:\-#]?\s*([A-Za-z0-9/-]{4,40})"),
}


@dataclass(frozen=True)
class PropertyTerm:
    name: str
    value: str
    start: int
    end: int


def extract_property_terms(text: str) -> dict[str, PropertyTerm]:
    found: dict[str, PropertyTerm] = {}
    for name, pattern in PATTERNS.items():
        m = pattern.search(text)
        if m:
            found[name] = PropertyTerm(name, m.group(1).strip(), m.start(1), m.end(1))
    return found


def valuation_amount(term: Optional[PropertyTerm]) -> Optional[Decimal]:
    if term is None:
        return None
    try:
        return Decimal(term.value.replace(",", ""))
    except InvalidOperation:
        return None


def valuation_date(term: Optional[PropertyTerm]):
    return parse_date(term.value) if term else None
