"""One wording for the two empty states that appear across sections.

Use show_no_case() when no case is open, and show_not_scanned() when a case is open but its
documents have not been scanned yet. Every section uses these, so the next step is the same
everywhere.
"""
from __future__ import annotations

import streamlit as st

NO_CASE = "No case is open. Scan documents in Document intelligence to start one, or resume a case from Loan portfolio."
NOT_SCANNED = "This section fills in after the case documents are scanned in Document intelligence."


def show_no_case() -> None:
    st.info(NO_CASE)


def show_not_scanned() -> None:
    st.info(NOT_SCANNED)
