import sys
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
from src.reporting.report_generator import generate_report

apply_theme()

page_header(
    "REPORT REVIEW",
    "Questions, answers and evidence",
    "Select a completed audit job to review its findings and supporting evidence."
)

reports_dir = ROOT / "reports"
findings_path = reports_dir / "audit_findings.csv"
pdf_path = reports_dir / "home_loan_audit_summary.pdf"
manifest_path = ROOT / "data/processed/documents/document_manifest.csv"

st.container(border=True)
with st.container(border=True):
    st.markdown("**Audit Processing Job**")
    job_options = ["Current local audit batch"] if findings_path.exists() else []
    selected_job = st.selectbox(
        "Select an audit processing job",
        options=job_options,
        index=0 if job_options else None,
        placeholder="Select an Audit Processing job",
        label_visibility="collapsed",
    )

    st.caption("Required: Select an audit job before using this module.")

    st.markdown("**Job report**")

    report_options = []
    if findings_path.exists():
        report_options.append("Audit Findings Report")
    if pdf_path.exists():
        report_options.append("PDF Audit Summary")
    if manifest_path.exists():
        report_options.append("Document Processing Manifest")

    selected_report = st.selectbox(
        "Select a job report",
        options=report_options,
        index=0 if report_options else None,
        placeholder="No completed reports available",
        label_visibility="collapsed",
    )

    st.caption("Reports become available after completing an audit or document-processing run.")

if not selected_job or not selected_report:
    with st.container(border=True):
        st.markdown(
            "<div style='text-align:center;padding:42px 10px;'>"
            "<h2 style='font-family:Arial;color:#172B45;'>No reports available</h2>"
            "<p style='color:#64748B;'>Complete a batch audit or document-processing job before opening this page.</p>"
            "</div>",
            unsafe_allow_html=True,
        )

        if st.button("Open Portfolio Dashboard", type="primary"):
            st.switch_page("app.py")
    st.stop()

st.divider()

if selected_report == "Audit Findings Report":
    df = pd.read_csv(findings_path)
    st.subheader("Audit findings and evidence references")
    st.dataframe(df, use_container_width=True)

    st.download_button(
        "Download findings CSV",
        df.to_csv(index=False).encode("utf-8"),
        "audit_findings.csv",
        "text/csv",
    )

elif selected_report == "Document Processing Manifest":
    df = pd.read_csv(manifest_path)
    st.subheader("Document processing results")
    st.dataframe(df, use_container_width=True)

elif selected_report == "PDF Audit Summary":
    if st.button("Refresh PDF report"):
        try:
            generate_report()
            st.success("PDF report refreshed.")
        except Exception as exc:
            st.error(str(exc))

    if pdf_path.exists():
        st.download_button(
            "Download PDF report",
            pdf_path.read_bytes(),
            "home_loan_audit_summary.pdf",
            "application/pdf",
        )
