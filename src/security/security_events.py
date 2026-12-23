"""Role-change history and security-event review (Stage 5).

* record_role_change writes an audit event (action ROLE_CHANGED) when a user's roles change.
* open_security_events lists recent security-relevant audit events that have no review yet.
* record_review adds a reviewer decision with a written reason (table security_event_reviews).

The caller owns the transaction. Nothing here edits or deletes an audit event.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from src.reporting.audit_history import categorise
from src.security.monitoring import FAILED_OUTCOMES

SECURITY_CATEGORIES = frozenset({"Login", "Administrative"})
DECISIONS = ("REVIEWED", "NEEDS_FOLLOW_UP")


def record_role_change(conn, *, actor: str, target: str, old_roles, new_roles) -> str:
    actor, target = (actor or "").strip(), (target or "").strip()
    if not actor or not target:
        raise ValueError("A role change needs the acting user and the target user.")
    old, new = sorted(set(map(str, old_roles or []))), sorted(set(map(str, new_roles or [])))
    if old == new:
        raise ValueError("No role change to record.")
    event_id = str(uuid.uuid4())
    details = json.dumps({"from": old, "to": new}, sort_keys=True)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO audit_events (event_id, actor_id, action, resource_type, resource_id, outcome, details, created_at) "
            "VALUES (%s, %s, 'ROLE_CHANGED', 'user', %s, 'SUCCESS', %s, now())",
            (event_id, actor, target, details),
        )
    return event_id


def role_changes(conn, limit: int = 200) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT event_id, actor_id, resource_id, details, created_at FROM audit_events "
            "WHERE action = 'ROLE_CHANGED' ORDER BY created_at DESC LIMIT %s", (limit,))
        return [{"event_id": e, "actor_id": a, "target": t, "details": d, "created_at": c}
                for e, a, t, d, c in cur.fetchall()]


def open_security_events(conn, limit: int = 500) -> list[dict[str, Any]]:
    """Recent security-relevant audit events (failed sign-ins, administrative changes) with no review yet."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT e.event_id, e.actor_id, e.action, e.outcome, e.resource_id, e.created_at FROM audit_events e "
            "WHERE NOT EXISTS (SELECT 1 FROM security_event_reviews r WHERE r.event_id = e.event_id) "
            "ORDER BY e.created_at DESC LIMIT %s", (limit,))
        rows = cur.fetchall()
    out = []
    for event_id, actor, action, outcome, resource, created in rows:
        category = categorise(action or "")
        failed = str(outcome or "").upper() in FAILED_OUTCOMES
        if category in SECURITY_CATEGORIES and (category == "Administrative" or failed):
            out.append({"event_id": event_id, "actor_id": actor, "action": action, "outcome": outcome,
                        "resource_id": resource, "created_at": created, "category": category})
    return out


def record_review(conn, *, event_id: str, reviewer: str, decision: str, reason: str) -> str:
    text = (reason or "").strip()
    if decision not in DECISIONS:
        raise ValueError("Decision must be REVIEWED or NEEDS_FOLLOW_UP.")
    if not text:
        raise ValueError("A written reason is required to review a security event.")
    if not (reviewer or "").strip():
        raise ValueError("The reviewer must be named.")
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM audit_events WHERE event_id = %s", (event_id,))
        if cur.fetchone() is None:
            raise ValueError("Security event not found.")
        review_id = str(uuid.uuid4())
        cur.execute(
            "INSERT INTO security_event_reviews (review_id, event_id, reviewer_id, decision, reason, reviewed_at) "
            "VALUES (%s, %s, %s, %s, %s, now())",
            (review_id, event_id, reviewer.strip(), decision, text))
    return review_id
