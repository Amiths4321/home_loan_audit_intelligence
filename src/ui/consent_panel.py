"""Borrower consent panel (Document intelligence). Grants and withdrawals are recorded; the screen
shows only a short prefix of the borrower's hash, never the borrower identifier."""
from __future__ import annotations

import streamlit as st

from src.governance.governance import PURPOSES, ConsentStore, GovernanceError, borrower_hash


def render_consent_panel(conn) -> None:
    st.markdown("#### Borrower consent")
    st.caption("Consent is recorded with its source and the notice version shown. Processing needs current consent.")
    store = None
    if conn is not None:
        from src.db.governance_store import DbConsentStore
        store = DbConsentStore(conn)
    else:
        store = ConsentStore()
    with st.form("consent_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        borrower = c1.text_input("Borrower reference (synthetic)", value="BOR-SYN-0001", key="cons_borrower")
        purpose = c2.selectbox("Purpose", list(PURPOSES), key="cons_purpose")
        source = c1.text_input("Source of consent", value="branch form", key="cons_source")
        notice = c2.text_input("Notice version shown", value="NOTICE-v1", key="cons_notice")
        c3, c4 = st.columns(2)
        grant = c3.form_submit_button("Record grant")
        withdraw = c4.form_submit_button("Record withdrawal")
    try:
        if grant:
            store.grant(borrower, purpose, source, notice)
            st.success("Consent recorded.")
        if withdraw:
            store.withdraw(borrower, purpose, source)
            st.success("Withdrawal recorded.")
        status = store.status(borrower, purpose)
        st.write(f"Current status for {borrower_hash(borrower)[:8]}…: {status}")
    except GovernanceError as exc:
        st.error(str(exc))
    except Exception:  # noqa: BLE001
        st.error("Consent could not be recorded or read.")
