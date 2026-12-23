"""Duplicate-file links per case (table case_duplicate_links, migration c3d4e5f6a7b8).

The caller owns the transaction. Re-saving the same pair for a case is a no-op. Nothing
here deletes a file or a link.
"""
from __future__ import annotations

from typing import Iterable

from src.documents.intelligence import DuplicatePair


def save_duplicate_links(conn, case_id: str, pairs: Iterable[DuplicatePair]) -> int:
    """Insert new pairs for the case; return how many rows were actually added."""
    if not (case_id or "").strip():
        raise ValueError("A case is required to record duplicate links.")
    added = 0
    with conn.cursor() as cur:
        for p in pairs:
            cur.execute(
                "INSERT INTO case_duplicate_links (case_id, document_id, duplicate_of_document_id, sha256) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (case_id.strip(), p.document_id, p.duplicate_of_document_id, p.sha256),
            )
            added += cur.rowcount
    return added


def load_duplicate_links(conn, case_id: str) -> list[DuplicatePair]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT document_id, duplicate_of_document_id, sha256 FROM case_duplicate_links "
            "WHERE case_id = %s ORDER BY duplicate_of_document_id, document_id",
            (case_id,),
        )
        return [DuplicatePair(d, o, s) for d, o, s in cur.fetchall()]
