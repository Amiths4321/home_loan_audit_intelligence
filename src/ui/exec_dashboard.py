"""Executive overview screen (Stage 1). Read-only.

Shows metrics computed by ``src.analytics.kpis`` from data in the current
database. Metrics without the data they need are shown as "Not available" with
the reason. Nothing on this screen writes to the database.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from src.analytics import kpis


def _metric_card(metric: kpis.Metric) -> None:
    if metric.available:
        st.metric(metric.label, metric.value)
    else:
        st.metric(metric.label, "Not available")
    st.caption(f"Source: {metric.source}")
    if not metric.available and metric.unavailable_reason:
        st.caption(f"Reason: {metric.unavailable_reason}")


def render_security_monitor(load_events, failed_login_threshold=None) -> None:
    """Read-only security monitoring panel built from audit events (Stage 5)."""
    from src.security import monitoring

    st.subheader("Identity and security monitoring")
    st.caption("Read-only. Built from recorded audit events. Alerts need a configured threshold.")
    try:
        events = load_events()
    except Exception:  # noqa: BLE001
        st.error("Security events could not be loaded from the database.")
        return
    s = monitoring.summary(events, failed_login_threshold=failed_login_threshold)
    cols = st.columns(4)
    cols[0].metric("Audit events (recent)", s["total_events"])
    cols[1].metric("Login events", s["login_events"])
    cols[2].metric("Failed logins", s["failed_logins"])
    cols[3].metric("Denied access", s["denied_access"])
    cols = st.columns(2)
    cols[0].metric("Privileged / administrative", s["privileged_activity"])
    cols[1].metric("Exports and downloads", s["exports"])
    for alert in s["alerts"]:
        if not alert.configured:
            st.info(f"{alert.label}: not configured. {alert.detail}.")
        elif alert.triggered:
            st.warning(f"{alert.label}: triggered. {alert.detail}.")
        else:
            st.success(f"{alert.label}: not triggered. {alert.detail}.")
    with st.expander("Known limitations of this view"):
        for item in s["limitations"]:
            st.write(f"- {item}")


def render_executive_overview(load_cases, load_findings) -> None:
    """Render the executive overview.

    ``load_cases`` and ``load_findings`` are callables that return the record lists;
    passing them in keeps this view independent of how the session is obtained.
    """
    st.subheader("Executive overview")
    st.caption(
        "Read-only. Figures are calculated from the current database. "
        "Metrics without source data are marked Not available."
    )
    try:
        cases = load_cases()
        findings = load_findings()
    except Exception:  # noqa: BLE001 - show a clear message instead of a stack trace
        st.error("Executive figures could not be loaded from the database.")
        return

    now = datetime.now(timezone.utc)
    summary = kpis.operational_summary(cases, findings, now)
    metrics = summary["metrics"]

    row1 = st.columns(4)
    for col, key in zip(row1, ["total_cases", "pending_cases", "completed_cases", "severe_findings"]):
        with col:
            _metric_card(metrics[key])
    row2 = st.columns(4)
    for col, key in zip(row2, ["pending_approvals", "sla_breaches", "case_turnaround_days", "review_turnaround_days"]):
        with col:
            _metric_card(metrics[key])

    left, right = st.columns(2)
    with left:
        st.markdown("**Findings by severity**")
        dist = summary["severity_distribution"]
        if dist:
            st.bar_chart(pd.Series(dist, name="Findings"))
        else:
            st.info("No findings recorded yet.")
    with right:
        st.markdown("**Cases by month opened**")
        monthly = summary["monthly_cases"]
        if monthly:
            st.bar_chart(pd.Series(monthly, name="Cases"))
        else:
            st.info("No dated cases recorded yet.")

    st.markdown("**Cases by branch**")
    by_branch = summary["cases_by_branch"]
    if by_branch:
        st.dataframe(pd.DataFrame(sorted(by_branch.items()), columns=["Branch", "Cases"]),
                     hide_index=True, width="stretch")
    else:
        st.info("No branch information is recorded on cases yet.")

    with st.expander("How each figure is calculated"):
        rows = [
            {"Metric": m.label, "Source": m.source, "Calculation": m.calculation,
             "Status": "Available" if m.available else "Not available"}
            for m in metrics.values()
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
