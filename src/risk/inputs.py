"""Inputs for the data-mismatch indicator, built from the extraction table.

For each comparison field, take the first two documents that report a usable value for
it and compare them. A field found in only one document is passed with value_b=None, so
the indicator reports "not available in both" rather than guessing.
"""
from __future__ import annotations

from typing import Iterable

import pandas as pd

COMPARISON_FIELDS = (
    "Borrower name", "Co-borrower name", "Loan amount", "Interest rate / ROI", "Loan tenure", "EMI",
)


def _usable(value) -> bool:
    text = "" if value is None else str(value).strip()
    return bool(text) and not text.lower().startswith("not found")


def mismatch_inputs(extraction: pd.DataFrame, fields: Iterable[str] = COMPARISON_FIELDS) -> list[dict]:
    if not isinstance(extraction, pd.DataFrame) or not {"Document", "Field", "Value"} <= set(extraction.columns):
        return []
    out = []
    for field in fields:
        rows = extraction[extraction["Field"] == field]
        first_value_by_doc: dict[str, str] = {}
        for _, row in rows.iterrows():
            doc = str(row["Document"]).strip()
            if doc and _usable(row["Value"]) and doc not in first_value_by_doc:
                first_value_by_doc[doc] = str(row["Value"]).strip()
        docs = list(first_value_by_doc)
        if not docs:
            continue
        a = first_value_by_doc[docs[0]]
        b = first_value_by_doc[docs[1]] if len(docs) > 1 else None
        out.append({"field": field, "value_a": a, "value_b": b, "sources": docs[:2]})
    return out
