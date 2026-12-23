"""Read-only loaders that feed the executive KPI functions.

Every function here issues SELECT statements inside a read-only transaction.
Text date columns are parsed defensively; an unparseable value becomes None,
which the KPI layer reports as unavailable rather than guessing.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from src.db.models import AuditCase, AuditEvent, AuditFinding


def _parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _read_only(session: Session) -> None:
    session.execute(text("SET TRANSACTION READ ONLY"))


def load_case_rows(session: Session) -> list[dict[str, Any]]:
    _read_only(session)
    rows = session.execute(
        select(AuditCase.case_id, AuditCase.status, AuditCase.created_at, AuditCase.due_date,
               AuditCase.loan_reference)
    ).all()
    out = []
    for case_id, status, created_at, due_date, loan_reference in rows:
        opened = _parse_dt(created_at)
        due = _parse_dt(due_date)
        record = {
            "case_id": case_id,
            "status": status or "",
            "branch_code": None,
            "loan_reference": loan_reference or "",
            "opened_at": opened,
        }
        if due is not None:
            record["due_at"] = due
        out.append(record)
    return out


def load_audit_event_rows(session: Session, limit: int = 5000) -> list[dict[str, Any]]:
    """Most recent audit events (read-only), capped to keep the query bounded."""
    _read_only(session)
    rows = session.execute(
        select(AuditEvent.actor_id, AuditEvent.action, AuditEvent.outcome,
               AuditEvent.resource_id, AuditEvent.created_at)
        .order_by(AuditEvent.created_at.desc()).limit(limit)
    ).all()
    return [
        {"actor_id": actor, "action": action, "outcome": outcome, "resource_id": res,
         "created_at": created}
        for actor, action, outcome, res, created in rows
    ]


def load_finding_rows(session: Session) -> list[dict[str, Any]]:
    _read_only(session)
    rows = session.execute(
        select(AuditFinding.finding_id, AuditFinding.severity, AuditFinding.review_status,
               AuditFinding.status, AuditFinding.created_at, AuditFinding.reviewed_at)
    ).all()
    return [
        {
            "finding_id": fid,
            "severity": sev or "",
            "review_status": rs or "",
            "status": st or "",
            "created_at": _parse_dt(created),
            "reviewed_at": _parse_dt(reviewed),
        }
        for fid, sev, rs, st, created, reviewed in rows
    ]
