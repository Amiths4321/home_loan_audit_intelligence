import sys
from pathlib import Path
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ui.theme import apply_theme, page_header
from src.documents.document_pipeline import (
    extract_pdf, classify_document, extract_fields
)

apply_theme()

page_header(
    "Document Processing",
    "Documents and evidence",
    "Extract, classify and review supporting loan documents."
)

uploaded = st.file_uploader(
    "Upload PDF documents",
    type=["pdf"],
    accept_multiple_files=True
)

if uploaded:
    output_dir = ROOT / "data" / "processed" / "documents"
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest = []
    extracted = []

    for file in uploaded:
        safe_name = Path(file.name).name
        temporary_file = output_dir / safe_name
        temporary_file.write_bytes(file.getvalue())

        result = extract_pdf(temporary_file)
        doc_type = classify_document(result["text"], safe_name)

        manifest.append({
            "file_name": safe_name,
            "document_type": doc_type,
            "status": result["status"],
            "ocr_used": result["ocr_used"],
            "pages": len(result["pages"]),
            "error": result["error"],
        })

        for page in result["pages"]:
            for field, value in extract_fields(page["text"]).items():
                extracted.append({
                    "file_name": safe_name,
                    "document_type": doc_type,
                    "page_number": page["page_number"],
                    "field": field,
                    "extracted_value": value,
                    "verification_status": "PENDING_REVIEW",
                })

        if result["text"]:
            (output_dir / f"{Path(safe_name).stem}.txt").write_text(
                result["text"], encoding="utf-8"
            )

    manifest_df = pd.DataFrame(manifest)
    fields_df = pd.DataFrame(extracted)

    manifest_df.to_csv(output_dir / "document_manifest.csv", index=False)
    fields_df.to_csv(output_dir / "extracted_fields.csv", index=False)

    st.subheader("Document processing results")
    st.dataframe(manifest_df, use_container_width=True)

    st.subheader("Extracted fields")
    if fields_df.empty:
        st.warning("No fields extracted. OCR or manual review may be required.")
    else:
        st.dataframe(fields_df, use_container_width=True)

        st.download_button(
            "Download extracted fields",
            fields_df.to_csv(index=False).encode("utf-8"),
            "extracted_fields.csv",
            "text/csv"
        )
else:
    st.info("Upload one or more test PDF documents.")

st.caption("Extracted document values are unverified and require review.")
