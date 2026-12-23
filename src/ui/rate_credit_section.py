"""Rate and credit section for the findings screen. Labels come only from rate_and_credit_display."""
from __future__ import annotations

from src.regulatory import rate_and_credit_display as rcd


def section_model(results=None) -> dict:
    """Same rows and summary the report shows for the same results (no second source of labels)."""
    results = rcd.not_run_results() if results is None else list(results)
    return {"rows": rcd.rows(results), "summary": rcd.summary_line(results)}


def render_rate_credit_section(results=None) -> None:
    import streamlit as st

    model = section_model(results)
    st.markdown("#### Rate and credit checks")
    st.caption("Pending or draft results are not findings. No rule is active, so nothing here is a firm result.")
    st.table(
        [{"Rule": r["rule_id"], "Status": r["status"], "Label": r["label"], "Reason": r["reason"]}
         for r in model["rows"]]
    )
    st.caption(model["summary"])
