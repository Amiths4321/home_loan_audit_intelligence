"""Stored risk assessments, alerts and overrides (Stage 4).

Tables: risk_assessments and risk_overrides (migration f1a2b3c4d5e6). Both are
append-only at the database: every evaluation is a new row, and an override is a new
row that points at the assessment. Nothing is edited, so history is kept.

An alert is a triggered assessment with no override yet. The caller owns the
transaction.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Iterable

from src.risk.engine import RiskResult

INDICATOR_VERSION = "1.0"


def save_assessments(conn, case_id: str, results: Iterable[RiskResult]) -> list[str]:
    ids = []
    with conn.cursor() as cur:
        for r in results:
            assessment_id = str(uuid.uuid4())
            cur.execute(
                "INSERT INTO risk_assessments (assessment_id, audit_case_id, indicator_code, indicator_version, "
                "severity, configured, triggered, explanation, inputs_json, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())",
                (assessment_id, case_id, r.code, INDICATOR_VERSION, r.severity, r.configured, r.triggered,
                 r.explanation, json.dumps(dict(r.inputs), default=str, sort_keys=True)),
            )
            ids.append(assessment_id)
    return ids


def record_override(conn, assessment_id: str, actor: str, reason: str) -> str:
    """Add an override with a written reason. Raises ValueError for a blank reason or unknown assessment."""
    text = (reason or "").strip()
    if not text:
        raise ValueError("A written reason is required for an override.")
    if not (actor or "").strip():
        raise ValueError("An override must name the reviewer.")
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM risk_assessments WHERE assessment_id = %s", (assessment_id,))
        if cur.fetchone() is None:
            raise ValueError("Assessment not found.")
        override_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO risk_overrides (override_id, assessment_id, actor_id, reason, created_at) "
            "VALUES (%s, %s, %s, %s, now())",
            (override_id, assessment_id, actor.strip(), text),
        )
    return override_id


def open_alerts(conn, case_id: str) -> list[dict[str, Any]]:
    """Triggered assessments for the case that no override has answered yet."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT a.assessment_id, a.indicator_code, a.severity, a.explanation, a.created_at "
            "FROM risk_assessments a WHERE a.audit_case_id = %s AND a.triggered "
            "AND NOT EXISTS (SELECT 1 FROM risk_overrides o WHERE o.assessment_id = a.assessment_id) "
            "ORDER BY a.created_at, a.assessment_id",
            (case_id,),
        )
        return [{"assessment_id": i, "indicator_code": c, "severity": s, "explanation": e, "created_at": t}
                for i, c, s, e, t in cur.fetchall()]
