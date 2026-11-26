import sys
from pathlib import Path
from src.ui.theme import apply_theme, page_header

apply_theme()
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.findings.review_store import (
    initialize_db,
    sync_findings,
    get_reviews,
    update_review,
    get_history,
)

st.set_page_config(
    page_header(
        "Audit Review",
        "Findings and decisions",
        "Review automated exceptions and record auditor decisions.",
    ),
    page_icon="📝",
    layout="wide",
)

st.title("📝 Auditor Finding Review")
st.caption("Review automated exceptions and record auditor decisions")

initialize_db()

findings_path = ROOT / "reports" / "audit_findings.csv"

if findings_path.exists():
    findings_df = pd.read_csv(findings_path)
    if not findings_df.empty:
        sync_findings(findings_df)

reviews = get_reviews()

if reviews.empty:
    st.info(
        "No findings are available. Run the batch audit first and "
        "save its output to reports/audit_findings.csv."
    )
    st.stop()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Total findings", len(reviews))
c2.metric("Open", int((reviews["status"] == "OPEN").sum()))
c3.metric("Accepted", int((reviews["status"] == "ACCEPTED").sum()))
c4.metric(
    "Needs evidence",
    int((reviews["status"] == "NEEDS_MORE_EVIDENCE").sum()),
)

st.subheader("Finding queue")

status_filter = st.multiselect(
    "Filter by review status",
    options=[
        "OPEN",
        "ACCEPTED",
        "REJECTED",
        "NEEDS_MORE_EVIDENCE",
    ],
    default=["OPEN", "NEEDS_MORE_EVIDENCE"],
)

severity_filter = st.multiselect(
    "Filter by severity",
    options=sorted(reviews["severity"].dropna().unique().tolist()),
    default=sorted(reviews["severity"].dropna().unique().tolist()),
)

filtered = reviews[
    reviews["status"].isin(status_filter)
    & reviews["severity"].isin(severity_filter)
]

st.dataframe(
    filtered[
        [
            "finding_key", "loan_id", "rule_id",
            "severity", "description", "status",
            "reviewer", "updated_at",
        ]
    ],
    use_container_width=True,
)

st.divider()
st.subheader("Review a finding")

finding_keys = filtered["finding_key"].tolist()

if not finding_keys:
    st.info("No findings match the selected filters.")
    st.stop()

selected_key = st.selectbox(
    "Select finding",
    finding_keys,
)

selected = reviews[
    reviews["finding_key"] == selected_key
].iloc[0]

st.markdown(f"**Loan ID:** {selected['loan_id']}")
st.markdown(f"**Rule:** {selected['rule_id']}")
st.markdown(f"**Severity:** {selected['severity']}")
st.markdown(f"**Automated exception:** {selected['description']}")
st.markdown(f"**Current status:** {selected['status']}")

with st.form("finding_review_form"):
    reviewer = st.text_input(
        "Reviewer identifier",
        placeholder="Enter your assigned reviewer ID",
    )

    new_status = st.selectbox(
        "Review decision",
        [
            "OPEN",
            "ACCEPTED",
            "REJECTED",
            "NEEDS_MORE_EVIDENCE",
        ],
    )

    comments = st.text_area(
        "Review comments",
        placeholder="Record evidence reviewed, rationale and follow-up required.",
    )

    submitted = st.form_submit_button("Save review decision")

    if submitted:
        try:
            update_review(
                selected_key,
                new_status,
                reviewer,
                comments,
            )
            st.success("Review decision saved.")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))

st.subheader("Review history")
history = get_history(selected_key)

if history.empty:
    st.info("No review history recorded.")
else:
    st.dataframe(history, use_container_width=True)

st.divider()
st.subheader("Export review register")

all_reviews = get_reviews()

st.download_button(
    "Download review register (CSV)",
    data=all_reviews.to_csv(index=False).encode("utf-8"),
    file_name="auditor_review_register.csv",
    mime="text/csv",
)
