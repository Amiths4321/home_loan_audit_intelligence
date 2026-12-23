"""Stage 2 screen: document completeness and extraction confidence (Streamlit).

Completeness compares the required document types with the types identified in the
scan. Confidence bands come from the extraction table. Saving writes to
document_extraction_confidence and only happens when the user presses the button.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from src.documents.confidence_store import load_confidence, save_confidence
from src.documents.intelligence import completeness, confidence_band


def _numeric_confidence(value) -> float | None:
    """Extraction confidence as 0..1, or None when it is not a number in range."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or not 0.0 <= number <= 1.0:  # NaN or out of range
        return None
    return number


def _items_from_extraction(extraction: pd.DataFrame) -> list[dict]:
    items = []
    for _, row in extraction.iterrows():
        conf = _numeric_confidence(row.get("Confidence"))
        page = row.get("Page")
        items.append({
            "document_id": str(row.get("Document", "")).strip(),
            "field_name": str(row.get("Field", "")).strip(),
            "value": row.get("Value"),
            "page": int(page) if str(page).isdigit() else None,
            "confidence": conf,
            "evidence": row.get("Evidence"),
        })
    # Same rule as the save: one row per (document, field); the last one wins.
    latest = {}
    for item in items:
        if item["document_id"] and item["field_name"]:
            latest[(item["document_id"], item["field_name"])] = item
    return list(latest.values())


def render_document_intelligence(*, scan_report, extraction, required, case_id, session_factory) -> None:
    st.subheader("Document completeness and confidence")

    identified = []
    if isinstance(scan_report, pd.DataFrame) and "Document type" in scan_report.columns:
        identified = [str(t) for t in scan_report["Document type"]]
    result = completeness(required or [], identified)
    cols = st.columns(3)
    cols[0].metric("Required documents present", f"{result.percent:.0f}%")
    cols[1].metric("Present", len(result.present))
    cols[2].metric("Missing", len(result.missing))
    if result.missing:
        st.warning("Missing required document types: " + ", ".join(result.missing))

    if not isinstance(extraction, pd.DataFrame) or extraction.empty:
        from src.ui.empty_state import show_not_scanned

        show_not_scanned()
        return
    items = _items_from_extraction(extraction)
    bands = [confidence_band(i["confidence"]) for i in items]
    counts = {b: bands.count(b) for b in ("HIGH", "MEDIUM", "LOW", "NONE")}
    cols = st.columns(4)
    cols[0].metric("High confidence", counts["HIGH"])
    cols[1].metric("Medium", counts["MEDIUM"])
    cols[2].metric("Low", counts["LOW"])
    cols[3].metric("No score", counts["NONE"])
    st.caption("Bands: High 0.85 or more, Medium 0.60 or more, Low below 0.60. "
               "Values without a numeric score are shown as No score.")

    shown = pd.DataFrame([{**i, "Band": b} for i, b in zip(items, bands)])
    st.dataframe(shown, width="stretch", hide_index=True)

    if not case_id:
        st.caption("Save is available once a case is open.")
        return
    if st.button("Save extraction confidence for this case", key=f"save_conf_{case_id}"):
        try:
            with session_factory() as db:
                n = save_confidence(db.connection().connection.dbapi_connection, case_id, items)
                db.commit()
            st.success(f"Saved {n} extraction confidence rows.")
        except Exception:  # noqa: BLE001
            st.error("Extraction confidence could not be saved.")


def render_duplicate_links(*, contents: dict, case_id, session_factory) -> None:
    """Offer to save exact-duplicate file pairs. Writes only when the button is pressed."""
    from src.documents import pdf_quality as pq
    from src.documents.duplicate_store import save_duplicate_links
    from src.documents.intelligence import duplicate_pairs

    hashes = {name: pq.sha256_bytes(data) for name, data in (contents or {}).items()}
    pairs = duplicate_pairs(hashes)
    if not pairs:
        return
    st.caption(f"{len(pairs)} duplicate file link(s) found. Saving records them for audit; it does not delete any file.")
    if not case_id:
        st.caption("Recording is available once a case is open.")
        return
    if st.button("Record duplicate file links", key=f"save_dup_links_{case_id}"):
        try:
            with session_factory() as db:
                added = save_duplicate_links(db.connection().connection.dbapi_connection, case_id, pairs)
                db.commit()
            st.success(f"Recorded {added} new duplicate link(s).")
        except Exception:  # noqa: BLE001
            st.error("Duplicate links could not be recorded.")
