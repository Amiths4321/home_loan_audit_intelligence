"""Save and load extraction confidence (table document_extraction_confidence).

The caller owns the transaction: nothing here commits. Bands come from
src.documents.intelligence.confidence_band so the rule lives in one place.
"""
from __future__ import annotations

from typing import Any, Iterable

from src.documents.intelligence import confidence_band


def _row(case_id: str, item: dict[str, Any]) -> tuple:
    confidence = item.get("confidence")
    band = confidence_band(None if confidence is None else float(confidence))
    value = item.get("value")
    page = item.get("page")
    evidence = item.get("evidence")
    return (
        case_id,
        str(item["document_id"]).strip(),
        str(item["field_name"]).strip(),
        None if value is None else str(value),
        None if page is None else int(page),
        None if confidence is None else round(float(confidence), 3),
        band,
        None if evidence is None or str(evidence).strip() == "" else str(evidence).strip(),
    )


def save_confidence(conn, case_id: str, items: Iterable[dict[str, Any]]) -> int:
    """Upsert one row per (document, field). Returns the number of rows written.

    Each item: document_id, field_name, value, page, confidence (0..1 or None).
    """
    # One row per (document, field): a repeated key in one statement is an error, so the
    # last item for a key wins.
    latest: dict[tuple[str, str], tuple] = {}
    for item in items:
        row = _row(case_id, item)
        latest[(row[1], row[2])] = row
    rows = list(latest.values())
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO document_extraction_confidence "
            "(case_id, document_id, field_name, extracted_value, page, confidence, band, evidence_excerpt, recorded_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now()) "
            "ON CONFLICT (case_id, document_id, field_name) DO UPDATE SET "
            "extracted_value = EXCLUDED.extracted_value, page = EXCLUDED.page, "
            "confidence = EXCLUDED.confidence, band = EXCLUDED.band, evidence_excerpt = EXCLUDED.evidence_excerpt, "
            "recorded_at = now()",
            rows,
        )
    return len(rows)


def load_confidence(conn, case_id: str) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT document_id, field_name, extracted_value, page, confidence, band, evidence_excerpt, recorded_at "
            "FROM document_extraction_confidence WHERE case_id = %s ORDER BY document_id, field_name",
            (case_id,),
        )
        return [
            {"document_id": d, "field_name": f, "value": v, "page": p,
             "confidence": None if c is None else float(c), "band": b, "evidence": e, "recorded_at": r}
            for d, f, v, p, c, b, e, r in cur.fetchall()
        ]
