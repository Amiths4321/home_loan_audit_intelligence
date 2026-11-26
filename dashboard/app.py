import sys
from pathlib import Path
from io import BytesIO

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
from src.ingestion.batch_validator import validate_loan_batch
from src.audit_engine.rule_engine import run_batch_audit

apply_theme()

# Keycloak OIDC login gate
if not st.user.is_logged_in:
    st.title("HeronIDP | Secure Staff Login")
    st.write("Sign in using your bank staff identity provider.")
    st.button(
        "Sign in with Keycloak",
        on_click=st.login,
        type="primary",
    )
    st.stop()

# Display identity claims supplied in the OIDC ID token.
# API permissions must still be enforced by FastAPI.
user = st.user

username = (
    user.get("preferred_username")
    or user.get("email")
    or user.get("name")
    or "Authenticated user"
)

role_claim = user.get("heronidp_role") or user.get("role")
org_level_claim = user.get("org_level")
org_unit_claim = user.get("org_unit_id")

st.sidebar.subheader("Authenticated staff")
st.sidebar.write(f"User: {username}")

if role_claim:
    st.sidebar.write(f"Role: {role_claim}")

if org_level_claim:
    st.sidebar.write(f"Organisation level: {org_level_claim}")

if org_unit_claim:
    st.sidebar.write(f"Organisation unit: {org_unit_claim}")

st.sidebar.button("Sign out", on_click=st.logout)

page_header(
    "YOUR AUDIT COMMAND CENTRE",
    "Smarter lending. Better auditing.",
    "Bank-wide audit process intelligence, with the current workbench focused on loan and document audits."
)

uploaded_file = st.file_uploader(
    "Upload loan master data",
    type=["csv", "xlsx", "xls"]
)

if uploaded_file is None:
    st.info("Upload a loan master file to begin.")
    st.stop()

try:
    if uploaded_file.name.lower().endswith(".csv"):
        source_df = pd.read_csv(uploaded_file)
    else:
        source_df = pd.read_excel(uploaded_file)
except Exception as exc:
    st.error(f"File reading failed: {exc}")
    st.stop()

st.subheader("📊 Portfolio performance")
st.subheader("⚡ Audit intelligence")
st.subheader("🔍 Loan exceptions")
st.metric("Uploaded loans", len(source_df))

valid_df, errors_df, summary = validate_loan_batch(source_df)

c1, c2, c3 = st.columns(3)
c1.metric("Valid loans", summary["valid_rows"])
c2.metric("Invalid loans", summary["invalid_rows"])
c3.metric("Validation errors", summary["total_errors"])

if summary["missing_columns"]:
    st.error("Missing columns: " + ", ".join(summary["missing_columns"]))
    st.stop()

if not errors_df.empty:
    st.warning("Invalid records require correction.")
    st.dataframe(errors_df, use_container_width=True)

    st.download_button(
        "Download validation errors",
        errors_df.to_csv(index=False).encode("utf-8"),
        "validation_errors.csv",
        "text/csv"
    )
else:
    st.success("All uploaded records passed structural validation.")

if valid_df.empty:
    st.error("No valid records available for audit.")
    st.stop()

if st.button("Run automated audit", type="primary"):
    try:
        findings = run_batch_audit(valid_df.copy())

        Path("reports").mkdir(exist_ok=True)
        findings.to_csv("reports/audit_findings.csv", index=False)

        st.session_state["audit_findings"] = findings
        st.session_state["audit_loans"] = valid_df.copy()

        st.success("Audit completed successfully.")
    except Exception as exc:
        st.error(f"Audit failed: {exc}")
        st.stop()

if "audit_findings" not in st.session_state:
    st.info("Click Run automated audit to view findings.")
    st.stop()

findings = st.session_state["audit_findings"].copy()

st.divider()
st.subheader("Audit performance")

critical = 0
high = 0
medium = 0

if not findings.empty and "severity" in findings.columns:
    severity = findings["severity"].astype(str).str.upper()
    critical = int((severity == "CRITICAL").sum())
    high = int((severity == "HIGH").sum())
    medium = int((severity == "MEDIUM").sum())

a, b, c, d = st.columns(4)
a.metric("Loans audited", len(st.session_state["audit_loans"]))
b.metric("Total findings", len(findings))
c.metric("Critical findings", critical)
d.metric("High findings", high)

if findings.empty:
    st.success("No findings generated.")
else:
    if "severity" in findings.columns:
        severity_chart = (
            findings["severity"].fillna("Unknown")
            .value_counts()
            .rename_axis("Severity")
            .reset_index(name="Count")
        )

        st.plotly_chart(
            px.pie(
                severity_chart,
                names="Severity",
                values="Count",
                title="Findings by severity",
                hole=0.45
            ),
            use_container_width=True
        )

    if "category" in findings.columns:
        category_chart = (
            findings["category"].fillna("Unknown")
            .value_counts()
            .rename_axis("Category")
            .reset_index(name="Count")
        )

        st.plotly_chart(
            px.bar(
                category_chart,
                x="Category",
                y="Count",
                title="Findings by category"
            ),
            use_container_width=True
        )

    st.subheader("Detailed audit findings")
    st.dataframe(findings, use_container_width=True)

    st.download_button(
        "Download audit findings CSV",
        findings.to_csv(index=False).encode("utf-8"),
        "audit_findings.csv",
        "text/csv"
    )

    excel_buffer = BytesIO()

    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        st.session_state["audit_loans"].to_excel(
            writer, sheet_name="Audited Loans", index=False
        )
        findings.to_excel(
            writer, sheet_name="Audit Findings", index=False
        )
        errors_df.to_excel(
            writer, sheet_name="Validation Errors", index=False
        )

    st.download_button(
        "Download Excel audit workbook",
        excel_buffer.getvalue(),
        "home_loan_audit_report.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

st.caption(
    "Prototype only. Audit thresholds require approval against applicable "
    "bank policies. Automated exceptions require auditor review."
)
