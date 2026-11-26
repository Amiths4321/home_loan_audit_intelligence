import sys
from pathlib import Path
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
apply_theme()

page_header(
    "PLATFORM SETUP",
    "Audit configuration",
    "Review prototype rule thresholds and configuration status."
)

st.subheader("Current prototype checks")
st.write("FOIR threshold: 60% (illustrative)")
st.write("LTV threshold: 80% (illustrative)")
st.write("DPD alert threshold: 90 days (illustrative alert)")

st.warning(
    "These values are demonstration settings, not universal RBI limits. "
    "Replace them with approved, effective-dated bank rules before operational use."
)

st.subheader("Environment")
st.write("Application mode: Local prototype")
st.write("Database: SQLite review store")
st.write("Document extraction: PyMuPDF with optional Tesseract OCR")
