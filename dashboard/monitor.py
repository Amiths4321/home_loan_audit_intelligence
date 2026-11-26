import sys
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
apply_theme()

page_header(
    "SYSTEM MONITOR",
    "Platform monitoring",
    "Monitor available audit outputs and document-processing activity."
)

files = {
    "Audit findings": ROOT / "reports" / "audit_findings.csv",
    "Validation exceptions": ROOT / "data/processed/validation_errors.csv",
    "Document manifest": ROOT / "data/processed/documents/document_manifest.csv",
    "Extracted fields": ROOT / "data/processed/documents/extracted_fields.csv",
}

for label, path in files.items():
    if path.exists():
        try:
            count = len(pd.read_csv(path))
            status = "Available"
        except Exception:
            count = 0
            status = "Unreadable or empty"
    else:
        count = 0
        status = "Not generated"

    st.write(f"**{label}** — {status} — {count} records")

st.caption("These indicators show local file availability, not live infrastructure health.")
