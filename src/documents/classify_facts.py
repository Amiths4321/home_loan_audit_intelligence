"""Explicit-statement detection of lender subtype and rate type (pure).

A value is suggested only when the document states it in words. Nothing is inferred from a name.
Each suggestion carries its character span so it can be checked against the source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Phrase -> subtype. Longest phrases first so "Small Finance Bank" wins over "Bank".
SUBTYPE_PHRASES = [
    ("Small Finance Bank", "SMALL_FINANCE_BANK"),
    ("Regional Rural Bank", "REGIONAL_RURAL_BANK"),
    ("Local Area Bank", "LOCAL_AREA_BANK"),
    ("All India Financial Institution", "AIFI"),
    ("NBFC-UL", "NBFC_UL"),
    ("NBFC-ML", "NBFC_ML"),
    ("Housing Finance Company", "HFC"),
]
RATE_PHRASES = [
    (r"(?i)\bhybrid\s+(?:rate|interest)\b|\bdual\s+rate\b|\bspecial\s+rate\b", "DUAL"),
    (r"(?i)\bfloating\s+(?:rate|interest)\b", "FLOATING"),
    (r"(?i)\bfixed\s+(?:rate|interest)\b", "FIXED"),
]


@dataclass(frozen=True)
class Suggestion:
    value: str
    start: int
    end: int
    phrase: str


def find_subtype(text: str) -> Optional[Suggestion]:
    for phrase, code in SUBTYPE_PHRASES:
        m = re.search(re.escape(phrase), text, re.IGNORECASE)
        if m:
            return Suggestion(code, m.start(), m.end(), m.group(0))
    return None


def find_rate_type(text: str) -> Optional[Suggestion]:
    found = []
    for pattern, code in RATE_PHRASES:
        for m in re.finditer(pattern, text):
            found.append(Suggestion(code, m.start(), m.end(), m.group(0)))
    codes = {f.value for f in found}
    if len(codes) != 1:
        return None   # none stated, or conflicting statements: a person must decide
    return min(found, key=lambda s: s.start)
