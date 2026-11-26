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
    "DATA INGESTION",
    "Batch data ingestion",
    "Upload loan master, transaction and supporting portfolio files."
)

uploaded = st.file_uploader(
    "Upload loan or transaction data",
    type=["csv", "xlsx", "xls"]
)

if uploaded:
    try:
        if uploaded.name.lower().endswith(".csv"):
            df = pd.read_csv(uploaded)
        else:
            df = pd.read_excel(uploaded)

        st.success("File uploaded and read successfully.")
        st.metric("Records received", len(df))
        st.dataframe(df.head(50), use_container_width=True)
    except Exception as exc:
        st.error(f"Unable to read file: {exc}")

st.info("Continue to Home to run the batch validation and audit.")
