import sys
from pathlib import Path
from src.portfolio.branch_hierarchy import (
    enrich_loans_with_branch_data,
    get_unmapped_branches,
)

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header

apply_theme()

# --------------------------------------------------
# DATA LOADING
# --------------------------------------------------

REPORTS = ROOT / "reports"
SAMPLES = ROOT / "data" / "samples"

FINDINGS_FILE = REPORTS / "audit_findings.csv"
LOAN_FILE = SAMPLES / "loan_master.csv"


def load_csv(path):
    if path.exists():
        try:
            return pd.read_csv(path)
        except Exception:
            return pd.DataFrame()
    return pd.DataFrame()


def get_data():
    findings = st.session_state.get("audit_findings")

    loans = st.session_state.get("audit_loans")

    if not isinstance(findings, pd.DataFrame):
        findings = load_csv(FINDINGS_FILE)

    if not isinstance(loans, pd.DataFrame):
        loans = load_csv(LOAN_FILE)

    return loans.copy(), findings.copy()


loans, findings = get_data()

if not loans.empty and "branch_id" in loans.columns:
    try:
        loans = enrich_loans_with_branch_data(loans)
    except Exception as exc:
        st.error(f"Branch master validation failed: {exc}")
        st.stop()

# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def find_column(df, candidates):
    for name in candidates:
        if name in df.columns:
            return name
    return None


def numeric_series(df, candidates):
    col = find_column(df, candidates)
    if col is None:
        return pd.Series(0, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").fillna(0)


def money(value):
    return f"₹{value / 10000000:.2f} Cr"


def safe_count(df, candidates):
    col = find_column(df, candidates)
    if col is None:
        return 0
    return int(df[col].nunique())


# --------------------------------------------------
# HEADER
# --------------------------------------------------

page_header(
    "HERONIDP COMMAND CENTRE",
    "Your home loan portfolio at a glance",
    "A unified view of portfolio exposure, audit exceptions, "
    "branch performance and loan risk indicators."
)

if loans.empty and findings.empty:
    st.warning(
        "No audit data is available yet. Upload a loan master file "
        "and run an audit from the Portfolio Dashboard."
    )

# --------------------------------------------------
# ALL INDIA FILTERS
# --------------------------------------------------

st.markdown("### National portfolio filters")

if not loans.empty:
    f1, f2, f3, f4 = st.columns(4)

    zones = sorted(
        loans.loc[loans["zone"] != "UNMAPPED", "zone"]
        .dropna().astype(str).unique()
    )
    with f1:
        selected_zone = st.selectbox("Zone", ["All India"] + zones)

    zone_df = loans.copy()
    if selected_zone != "All India":
        zone_df = zone_df[zone_df["zone"] == selected_zone]

    states = sorted(
        zone_df.loc[zone_df["state"] != "UNMAPPED", "state"]
        .dropna().astype(str).unique()
    )
    with f2:
        selected_state = st.selectbox("State / UT", ["All"] + states)

    state_df = zone_df.copy()
    if selected_state != "All":
        state_df = state_df[state_df["state"] == selected_state]

    regions = sorted(
        state_df.loc[state_df["region"] != "UNMAPPED", "region"]
        .dropna().astype(str).unique()
    )
    with f3:
        selected_region = st.selectbox("Region", ["All"] + regions)

    region_df = state_df.copy()
    if selected_region != "All":
        region_df = region_df[region_df["region"] == selected_region]

    branches = sorted(
        region_df["branch_id"].dropna().astype(str).unique()
    )
    with f4:
        selected_branch = st.selectbox("Branch", ["All"] + branches)

    filtered_loans = region_df.copy()
    if selected_branch != "All":
        filtered_loans = filtered_loans[
            filtered_loans["branch_id"].astype(str) == selected_branch
        ]

    status_col = find_column(filtered_loans, ["loan_status", "status"])
    if status_col:
        statuses = sorted(
            filtered_loans[status_col].dropna().astype(str).unique()
        )
        selected_statuses = st.multiselect(
            "Loan status",
            statuses,
            default=statuses,
        )
        filtered_loans = filtered_loans[
            filtered_loans[status_col].astype(str).isin(selected_statuses)
        ]
    else:
        selected_statuses = []

    loan_id_col = find_column(filtered_loans, ["loan_id", "account_id"])
    finding_loan_col = find_column(findings, ["loan_id", "account_id"])

    if loan_id_col and finding_loan_col:
        selected_ids = set(filtered_loans[loan_id_col].astype(str))
        filtered_findings = findings[
            findings[finding_loan_col].astype(str).isin(selected_ids)
        ]
    else:
        filtered_findings = findings.copy()

    unmapped = get_unmapped_branches(loans)
    if not unmapped.empty:
        with st.expander("Branches requiring master-data mapping"):
            st.warning(
                "Some loans have branch IDs that are not mapped. "
                "They are excluded from state and zone reporting."
            )
            st.dataframe(unmapped, use_container_width=True)

else:
    filtered_loans = loans.copy()
    filtered_findings = findings.copy()

# Filter findings to loans in the selected population.
loan_id_col = find_column(filtered_loans, ["loan_id", "account_id"])
finding_loan_col = find_column(findings, ["loan_id", "account_id"])

if loan_id_col and finding_loan_col:
    selected_ids = set(filtered_loans[loan_id_col].astype(str))
    filtered_findings = findings[
        findings[finding_loan_col].astype(str).isin(selected_ids)
    ]

# --------------------------------------------------
# PORTFOLIO CALCULATIONS
# --------------------------------------------------

sanctioned = numeric_series(
    filtered_loans,
    ["sanctioned_amount", "sanction_amount"]
)

disbursed = numeric_series(
    filtered_loans,
    ["disbursed_amount", "disbursement_amount"]
)

overdue = numeric_series(
    filtered_loans,
    ["overdue_amount", "overdue", "outstanding_overdue"]
)

dpd = numeric_series(
    filtered_loans,
    ["dpd", "days_past_due"]
)

total_loans = len(filtered_loans)
total_findings = len(filtered_findings)

severity_col = find_column(
    filtered_findings,
    ["severity", "risk_level"]
)

if severity_col:
    severity_values = (
        filtered_findings[severity_col].astype(str).str.upper()
    )
else:
    severity_values = pd.Series(dtype=str)

critical = int((severity_values == "CRITICAL").sum())
high = int((severity_values == "HIGH").sum())
medium = int((severity_values == "MEDIUM").sum())

critical_loans = 0
if finding_loan_col and severity_col:
    critical_loans = filtered_findings.loc[
        severity_values == "CRITICAL",
        finding_loan_col
    ].nunique()

# --------------------------------------------------
# KPI CARDS
# --------------------------------------------------

st.markdown("### Portfolio performance")

k1, k2, k3, k4 = st.columns(4)

k1.metric(
    "Total loans",
    f"{total_loans:,}",
)

k2.metric(
    "Sanctioned exposure",
    money(sanctioned.sum()),
)

k3.metric(
    "Disbursed exposure",
    money(disbursed.sum()),
)

k4.metric(
    "Total audit findings",
    f"{total_findings:,}",
)

st.write("")

k5, k6, k7, k8 = st.columns(4)

k5.metric("Critical findings", f"{critical:,}")
k6.metric("High findings", f"{high:,}")
k7.metric("Medium findings", f"{medium:,}")
k8.metric("Loans with critical findings", f"{critical_loans:,}")

st.divider()

# --------------------------------------------------
# RISK AND PORTFOLIO CHARTS
# --------------------------------------------------

st.markdown("### Audit intelligence")

chart1, chart2 = st.columns(2)

with chart1:
    st.markdown("#### Findings by severity")

    if severity_col and not filtered_findings.empty:
        severity_chart = (
            filtered_findings[severity_col]
            .fillna("Unknown")
            .astype(str)
            .str.upper()
            .value_counts()
            .rename_axis("Severity")
            .reset_index(name="Findings")
        )

        fig = px.pie(
            severity_chart,
            names="Severity",
            values="Findings",
            hole=0.58,
            color="Severity",
            color_discrete_map={
                "CRITICAL": "#D94848",
                "HIGH": "#EF8B38",
                "MEDIUM": "#E6B93D",
                "LOW": "#2596D8",
                "UNKNOWN": "#8A9AAF",
            },
        )

        fig.update_layout(
            margin=dict(t=15, b=15, l=10, r=10),
            legend_title_text="Risk level",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )

        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Severity data will appear after an audit is completed.")

with chart2:
    st.markdown("#### Loan portfolio status")

    if status_col and not filtered_loans.empty:
        status_chart = (
            filtered_loans[status_col]
            .fillna("Unknown")
            .astype(str)
            .value_counts()
            .rename_axis("Loan status")
            .reset_index(name="Loans")
        )

        fig = px.bar(
            status_chart,
            x="Loan status",
            y="Loans",
            color="Loan status",
            text="Loans",
        )

        fig.update_layout(
            showlegend=False,
            margin=dict(t=15, b=15, l=10, r=10),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
        )

        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Loan status information is not available.")

st.divider()

# --------------------------------------------------
# BRANCH PERFORMANCE
# --------------------------------------------------

st.markdown("### Branch performance")

branch_col = (
    "branch_name"
    if "branch_name" in filtered_loans.columns
    else "branch_id"
    if "branch_id" in filtered_loans.columns
    else None
)

if branch_col and not filtered_loans.empty:

    branch_summary = filtered_loans.copy()

    # Safely prepare numeric exposure columns
    for col in ["sanctioned_amount", "disbursed_amount", "overdue_amount"]:
        if col not in branch_summary.columns:
            branch_summary[col] = 0
        branch_summary[col] = pd.to_numeric(
            branch_summary[col], errors="coerce"
        ).fillna(0)

    branch_summary = (
        branch_summary.groupby(branch_col, dropna=False)
        .agg(
            Loans=("loan_id", "nunique"),
            Sanctioned_Amount=("sanctioned_amount", "sum"),
            Disbursed_Amount=("disbursed_amount", "sum"),
            Overdue_Amount=("overdue_amount", "sum"),
        )
        .reset_index()
        .sort_values("Sanctioned_Amount", ascending=False)
    )

    branch_summary = branch_summary.rename(
        columns={branch_col: "Branch"}
    )

    st.dataframe(
        branch_summary,
        use_container_width=True,
        hide_index=True,
    )

    branch_fig = px.bar(
        branch_summary,
        x="Branch",
        y="Sanctioned_Amount",
        title="Sanctioned exposure by branch",
        text_auto=".2s",
    )

    branch_fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis_title="Branch",
        yaxis_title="Sanctioned Amount",
    )

    st.plotly_chart(branch_fig, use_container_width=True)

else:
    st.info(
        "Branch information is not available in the current loan data."
    )

st.divider()

# --------------------------------------------------
# DELINQUENCY OVERVIEW
# --------------------------------------------------

st.markdown("### Repayment and delinquency overview")

d1, d2, d3 = st.columns(3)

overdue_loans = int((overdue > 0).sum())
dpd_30 = int((dpd >= 30).sum())
dpd_90 = int((dpd >= 90).sum())

d1.metric("Loans with overdue amount", overdue_loans)
d2.metric("Loans with DPD ≥ 30", dpd_30)
d3.metric("Loans with DPD ≥ 90", dpd_90)

if total_loans:
    st.metric("Total overdue amount", money(overdue.sum()))

st.caption(
    "DPD indicators are monitoring metrics, not automatic NPA classifications. "
    "Classification requires the applicable approved IRACP rules and account-level assessment."
)

st.divider()

# --------------------------------------------------
# RECENT AUDIT EXCEPTIONS
# --------------------------------------------------

st.markdown("### Recent audit exceptions")

if not filtered_findings.empty:
    preferred = [
        "loan_id",
        "rule_id",
        "category",
        "severity",
        "description",
        "finding",
    ]

    available = [
        col for col in preferred if col in filtered_findings.columns
    ]

    if available:
        display_df = filtered_findings[available].copy()
        st.dataframe(
            display_df.head(15),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.dataframe(
            filtered_findings.head(15),
            use_container_width=True,
            hide_index=True,
        )

    st.download_button(
        "Download filtered audit findings",
        filtered_findings.to_csv(index=False).encode("utf-8"),
        "command_centre_findings.csv",
        "text/csv",
    )
else:
    st.success("No audit exceptions are available for this selection.")

# --------------------------------------------------
# PORTFOLIO DATA
# --------------------------------------------------

with st.expander("View underlying loan portfolio data"):
    if not filtered_loans.empty:
        st.dataframe(
            filtered_loans,
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No loan data available.")

# --------------------------------------------------
# FOOTER
# --------------------------------------------------

st.divider()

st.caption(
    "HERONIDP | BANK-WIDE AUDIT PROCESS INTELLIGENCE | "
    "Internal prototype dashboard. Metrics depend on uploaded data "
    "and completed audit runs."
)
