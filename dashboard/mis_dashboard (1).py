import sys
from pathlib import Path
import json
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
from src.security.rbac import Principal
from src.db.session import get_session_factory
from src.reporting.scoped_mis import (
    fetch_authorized_findings, authorized_filter_values
)
from src.reporting.mis import build_finding_mis
from src.reporting.exports import export_csv, export_json

st.set_page_config(page_title="HeronIDP | MIS Dashboard", page_icon="📊", layout="wide")
apply_theme()
page_header(
    "AUDIT MIS DASHBOARD",
    "Role-scoped portfolio intelligence",
    "Finding trends and operational summaries within your authorized organizational scope."
)

# Authentication integration contract: the bank-approved login/SSO layer must
# set this exact session-state value to a validated Principal object.
principal = st.session_state.get("heronidp_principal")
if not isinstance(principal, Principal):
    st.error("Access unavailable: authenticated user context is missing.")
    st.info(
        "Connect the approved authentication flow so it stores a validated "
        "src.security.rbac.Principal in st.session_state['heronidp_principal']. "
        "This page deliberately does not provide a role or organization selector."
    )
    st.stop()

factory = get_session_factory()
db = factory()
try:
    try:
        visible = authorized_filter_values(db, principal)
    except PermissionError:
        st.error("Your role is not authorized to view audit MIS.")
        st.stop()

    st.sidebar.subheader("MIS filters")
    branch_choice = st.sidebar.selectbox("Branch", ["All authorized branches"] + visible["branches"])
    region_choice = st.sidebar.selectbox("Region", ["All authorized regions"] + visible["regions"])
    zone_choice = st.sidebar.selectbox("Zone", ["All authorized zones"] + visible["zones"])

    status_options = ["All", "OPEN", "RESPONDED", "RETURNED", "CLOSED"]
    outcome_options = ["All", "PASS", "FAIL", "UNABLE_TO_CHECK"]
    severity_options = ["All", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
    status_choice = st.sidebar.selectbox("Finding status", status_options)
    outcome_choice = st.sidebar.selectbox("Audit outcome", outcome_options)
    severity_choice = st.sidebar.selectbox("Severity", severity_options)
    date_range = st.sidebar.date_input("Created date range", value=())

    date_from = date_to = None
    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        date_from, date_to = date_range

    rows = fetch_authorized_findings(
        db, principal,
        branch_id=None if branch_choice.startswith("All ") else branch_choice,
        region_id=None if region_choice.startswith("All ") else region_choice,
        zone_id=None if zone_choice.startswith("All ") else zone_choice,
        status=None if status_choice == "All" else status_choice,
        outcome=None if outcome_choice == "All" else outcome_choice,
        severity=None if severity_choice == "All" else severity_choice,
        created_from=date_from,
        created_to=date_to,
    )
finally:
    db.close()

report = build_finding_mis(rows)
summary = report["summary"]

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Total findings", summary["total_findings"])
c2.metric("Open", summary["open_findings"])
c3.metric("Closed", summary["closed_findings"])
c4.metric("Failed", summary["failed_findings"])
c5.metric("Unable to check", summary["unable_to_check"])

st.caption(
    f"Role: {principal.role.value} · Scope: {principal.org_level.value} / "
    f"{principal.org_unit_id} · Showing up to 5,000 authorized findings"
)

left, right = st.columns(2)
with left:
    st.subheader("Findings by outcome")
    outcome_df = pd.DataFrame(
        [{"Outcome": k, "Count": v} for k, v in report["by_outcome"].items()]
    )
    if not outcome_df.empty:
        st.bar_chart(outcome_df.set_index("Outcome"))
    else:
        st.info("No findings match the selected filters.")
with right:
    st.subheader("Findings by severity")
    severity_df = pd.DataFrame(
        [{"Severity": k, "Count": v} for k, v in report["by_severity"].items()]
    )
    if not severity_df.empty:
        st.bar_chart(severity_df.set_index("Severity"))
    else:
        st.info("No severity data to display.")

st.subheader("Branch performance")
branch_df = pd.DataFrame(report["by_branch"])
if not branch_df.empty:
    st.dataframe(branch_df, use_container_width=True, hide_index=True)
else:
    st.info("No branch findings match the selected filters.")

st.subheader("Finding register")
findings_df = pd.DataFrame(rows)
if not findings_df.empty:
    st.dataframe(findings_df, use_container_width=True, hide_index=True)
else:
    st.info("No findings match the selected filters.")

st.download_button(
    "Download filtered findings (CSV)",
    data=export_csv(report),
    file_name="heronidp_authorized_findings.csv",
    mime="text/csv",
)
st.download_button(
    "Download MIS report (JSON)",
    data=export_json(report),
    file_name="heronidp_authorized_mis.json",
    mime="application/json",
)

with st.expander("Reporting notes"):
    st.write(
        "This operational MIS reflects only the findings returned by the "
        "database scope query for the authenticated Principal. It is not a "
        "regulatory return or an independent declaration of NPA, fraud, or "
        "policy breach. UNABLE_TO_CHECK remains separate from PASS."
    )
