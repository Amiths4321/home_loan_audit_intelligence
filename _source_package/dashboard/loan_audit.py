
import sys
from pathlib import Path
from src.ui.theme import apply_theme, page_header

apply_theme()
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.audit_engine.rule_engine import (
    calculate_foir,
    calculate_ltv,
    run_batch_audit,
)

st.set_page_config(
    page_header(
        "Loan Examination",
        "Individual loan audit",
        "Inspect borrower, financial, property and approval checks.",
    ),
    page_icon="🏦",
    layout="wide",
)

st.title("🏦 Individual Loan Audit")
st.caption("Detailed pre-disbursement and post-disbursement review")

# Load sample data
sample_file = ROOT / "data" / "samples" / "loan_master.csv"

@st.cache_data
def load_data():
    return pd.read_csv(sample_file)

df = load_data()

# Loan selector
loan_ids = df["loan_id"].astype(str).tolist()

selected_loan = st.selectbox(
    "Select Loan Account",
    loan_ids
)

row = df[df["loan_id"] == selected_loan].iloc[0]

# Run audit
all_findings = run_batch_audit(df)

loan_findings = all_findings[
    all_findings["loan_id"] == selected_loan
] if not all_findings.empty else pd.DataFrame()

st.divider()

# Loan details
st.subheader("1. Loan Account Details")

c1, c2, c3 = st.columns(3)

c1.metric("Loan ID", row["loan_id"])
c2.metric("Branch", row["branch_id"])
c3.metric("Loan Status", row["loan_status"])

c1, c2 = st.columns(2)

c1.metric(
    "Sanctioned Amount",
    f"₹{row['sanctioned_amount']:,.0f}"
)

c2.metric(
    "Disbursed Amount",
    f"₹{row['disbursed_amount']:,.0f}"
)

st.divider()

# Financial calculations
st.subheader("2. Financial Assessment")

foir = calculate_foir(row)
ltv = calculate_ltv(row)

c1, c2, c3 = st.columns(3)

c1.metric(
    "Monthly Income",
    f"₹{row['monthly_income']:,.0f}"
)

c2.metric(
    "FOIR",
    f"{foir:.2f}%" if foir is not None else "Unavailable"
)

c3.metric(
    "LTV",
    f"{ltv:.2f}%" if ltv is not None else "Unavailable"
)

st.divider()

# Pre and post checks
st.subheader("3. Audit Results")

if not loan_findings.empty:

    pre = loan_findings[
        loan_findings["rule_id"].str.startswith("PRE-")
    ]

    post = loan_findings[
        loan_findings["rule_id"].str.startswith("POST-")
    ]

    tab1, tab2 = st.tabs([
        "Pre-disbursement",
        "Post-disbursement"
    ])

    with tab1:
        st.write("Pre-disbursement exceptions")

        if pre.empty:
            st.success("No pre-disbursement findings.")
        else:
            st.dataframe(
                pre,
                use_container_width=True,
                hide_index=True
            )

    with tab2:
        st.write("Post-disbursement exceptions")

        if post.empty:
            st.success("No post-disbursement findings.")
        else:
            st.dataframe(
                post,
                use_container_width=True,
                hide_index=True
            )

else:
    st.success("No findings generated for this loan.")

st.divider()

# Applicant and property verification
st.subheader("4. Verification Status")

verification = pd.DataFrame([
    ["KYC", row["kyc_status"]],
    ["Legal Verification", row["legal_status"]],
    ["Property Valuation", row["valuation_status"]],
    ["Sanction Approval", row["sanction_approval"]],
    ["Disbursement Approval", row["disbursement_approval"]],
], columns=["Verification", "Status"])

st.dataframe(
    verification,
    use_container_width=True,
    hide_index=True
)

st.divider()

# Findings summary
st.subheader("5. Audit Summary")

if not loan_findings.empty:

    st.write("Total findings:", len(loan_findings))

    st.dataframe(
        loan_findings[
            ["rule_id", "category", "severity", "observation"]
        ],
        use_container_width=True,
        hide_index=True
    )

    st.download_button(
        "Download Loan Audit Findings",
        loan_findings.to_csv(index=False).encode("utf-8"),
        file_name=f"{selected_loan}_audit_findings.csv",
        mime="text/csv"
    )

else:
    st.success("This loan has no generated exceptions.")

st.caption("Demonstration system using synthetic loan records.")
