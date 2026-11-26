import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
from src.llm.audit_explainer import explain_finding

st.set_page_config(
    page_title="HeronIDP | AI Audit Assistant",
    layout="wide",
)

apply_theme()

page_header(
    "AI INTELLIGENCE",
    "AI Audit Assistant",
    "Generate evidence-aware explanations for automated home loan audit exceptions."
)

st.warning(
    "AI-generated explanations are advisory only. Do not submit borrower "
    "names, account numbers, PAN, Aadhaar, addresses or other personal "
    "information to an unapproved external model endpoint."
)

findings_path = ROOT / "reports" / "audit_findings.csv"

if not findings_path.exists():
    st.info("Run a batch audit first to generate audit_findings.csv.")
    st.stop()

try:
    findings = pd.read_csv(findings_path).fillna("")
except Exception as exc:
    st.error(f"Unable to read audit findings: {exc}")
    st.stop()

if findings.empty:
    st.info("There are no audit exceptions to explain.")
    st.stop()

# Build readable finding labels.
def finding_label(index):
    row = findings.iloc[index]
    return (
        f"{row.get('rule_id', 'Rule')} | "
        f"{row.get('severity', 'Unclassified')} | "
        f"{row.get('loan_id', 'Loan')}"
    )


selected_index = st.selectbox(
    "Select an automated audit exception",
    options=list(range(len(findings))),
    format_func=finding_label,
)

selected = findings.iloc[selected_index]

st.subheader("Selected exception")

c1, c2, c3 = st.columns(3)
c1.metric("Rule ID", str(selected.get("rule_id", "N/A")))
c2.metric("Severity", str(selected.get("severity", "N/A")))
c3.metric("Category", str(selected.get("category", "N/A")))

st.markdown("**Automated exception description**")
st.write(
    str(selected.get("description", selected.get("finding", "No description available")))
)

st.divider()

st.subheader("Generate AI explanation")

st.caption(
    "Only the selected rule, severity, category and exception description "
    "will be sent to the configured model. Loan identifiers are excluded."
)

if st.button("✨ Explain this audit exception", type="primary"):
    # Explicitly exclude loan identifiers and customer information.
    safe_finding = {
        "rule_id": selected.get("rule_id", ""),
        "severity": selected.get("severity", ""),
        "category": selected.get("category", ""),
        "description": selected.get(
            "description", selected.get("finding", "")
        ),
    }

    with st.spinner("Generating explanation using Qwen..."):
        result = explain_finding(safe_finding)

    if result["success"]:
        st.session_state["ai_explanation"] = result["explanation"]
        st.session_state["ai_model"] = result.get("model", "Configured model")
        st.session_state["ai_rule"] = str(selected.get("rule_id", ""))
    else:
        st.error(result["error"])

if st.session_state.get("ai_explanation"):
    st.divider()
    st.subheader("AI-generated audit explanation")
    st.caption(
        f"Model: {st.session_state.get('ai_model')} | "
        f"Rule: {st.session_state.get('ai_rule')}"
    )

    st.markdown(st.session_state["ai_explanation"])

    st.download_button(
        "Download AI explanation",
        data=st.session_state["ai_explanation"].encode("utf-8"),
        file_name="ai_audit_explanation.txt",
        mime="text/plain",
    )

    st.info(
        "Auditor review is required. This explanation is not a confirmed "
        "audit finding or a regulatory interpretation."
    )
