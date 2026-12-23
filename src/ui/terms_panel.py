"""Loan and property terms panel (Step 2). Shows extracted terms with their source positions.

Read-only. Nothing here decides compliance: values are shown as written, identifiers are masked,
and each row carries the status VERIFY until a reviewer confirms it against the source.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from src.documents.kfs import parse_kfs_text
from src.documents.property import extract_property_terms
from src.documents.terms import extract_terms
from src.security.masking import mask_text

LABELS = {
    "penal_charge_pct": "Penal charge (%)", "processing_fee_pct": "Processing fee (%)",
    "processing_fee_amount": "Processing fee (Rs)", "sanction_date": "Sanction date",
    "disbursement_date": "Disbursement date", "agreement_date": "Agreement date",
    "borrower": "Borrower", "lender": "Lender", "property_type": "Property type",
    "valuation_amount": "Valuation (Rs)", "valuation_date": "Valuation date",
    "property_address": "Property address", "title_deed_ref": "Title deed reference",
    "loan_amount": "Loan amount (KFS)", "interest_rate": "Interest rate (KFS, %)",
    "tenure_months": "Tenure (KFS, months)", "emi": "EMI (KFS)",
}


def rows_for_text(document: str, text: str) -> list[dict]:
    """One row per extracted term, with masked value, source offsets and status VERIFY."""
    rows = []
    for name, term in extract_terms(text).items():
        rows.append(_row(document, name, term.value, term.start, term.end))
    for name, term in extract_property_terms(text).items():
        rows.append(_row(document, name, term.value, term.start, term.end))
    for name, fig in parse_kfs_text(text).items():
        rows.append(_row(document, name, str(fig.value), fig.start, fig.end))
    return rows


def _mask_name(value: str) -> str:
    """Same display rule as the case header: first letter of each word, the rest hidden."""
    return " ".join(w[:1] + "•" * max(1, len(w) - 1) for w in value.split())


def _row(document, name, value, start, end) -> dict:
    shown = _mask_name(value) if name == "borrower" else mask_text(value).text
    return {
        "Document": document,
        "Field": LABELS.get(name, name),
        "Value": shown,
        "Source offset": f"{start}-{end}",
        "Status": "VERIFY",
    }


def render_terms_panel(documents: dict, extract_text) -> None:
    """documents: {file name: bytes}. extract_text(name, bytes) -> (text, note)."""
    st.markdown("#### Loan and property terms")
    st.caption("Extracted as written with source offsets. Every row is VERIFY until a reviewer checks it "
               "against the document. Identifiers are masked.")
    rows = []
    for name, content in (documents or {}).items():
        try:
            text, _note = extract_text(name, content)
        except Exception:  # noqa: BLE001
            st.warning(f"Could not read {name} for terms extraction.")
            continue
        rows.extend(rows_for_text(name, text or ""))
    if not rows:
        st.info("No loan or property terms were found in the scanned documents.")
        return
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
