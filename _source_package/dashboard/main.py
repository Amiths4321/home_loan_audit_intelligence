import sys
from pathlib import Path
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

st.set_page_config(
    page_title="HeronIDP | Home Loan Audit Intelligence",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="collapsed",
)

from src.ui.theme import apply_theme

apply_theme()

# Top brand header
logo_path = ROOT / "assets" / "heronidp_logo.png"

left, right = st.columns([4, 2], vertical_alignment="center")

with left:
    logo_path = ROOT / "assets" / "heronidp_logo.png"
    if logo_path.exists():
        st.image(str(logo_path), width=185)
    else:
        st.markdown("## HeronIDP")

with right:
    st.markdown("""
    <div style="
        text-align:right;
        padding:12px 0;
        font-size:15px;
        font-weight:700;
        color:#12845C;">
        ● All systems operational
    </div>
    """, unsafe_allow_html=True)

st.markdown("""
<div style="
    height:3px;
    background:linear-gradient(90deg,#123B72,#1769E0,#35B9F2);
    border-radius:5px;
    margin:5px 0 18px 0;">
</div>
""", unsafe_allow_html=True)

st.divider()

# Horizontal navigation
pages = {
    "Home": [
        st.Page("command_centre.py", title="Home", icon="🏠", default=True),
    ],
    "Document Processing": [
        st.Page("documents.py", title="Document Processing", icon="📄"),
    ],
    "Ingest": [
        st.Page("ingest.py", title="Ingest", icon="📥"),
    ],
    "Process": [
        st.Page("loan_audit.py", title="Process", icon="⚙️"),
    ],
    "Reports & Search": [
        
        st.Page("reports.py", title="Reports & Search", icon="📊"),
        st.Page("review_findings.py", title="Auditor Review", icon="📝"),
    ],
    "AI Intelligence": [
        st.Page("ai_assistant.py", title="AI Audit Assistant", icon="🤖"),
    ],
    
    "Monitor": [
        st.Page("monitor.py", title="Monitor", icon="📡"),
    ],
    "Setup": [
        st.Page("setup.py", title="Setup", icon="⚙️"),
    ],
}

navigation = st.navigation(pages, position="top")
navigation.run()
