"""Read-only audit-event queries and exports for the audit dashboard.

Works on the PostgreSQL ``audit_events`` table (event_id, actor_id, action,
resource_type, resource_id, outcome, correlation_id, details, created_at).
Every function only SELECTs; there is no update or delete path here. Exports are
spreadsheet-safe (formula injection neutralised) and cap their size.
"""
from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

# category -> case-insensitive substrings of the stored action text
CATEGORIES: dict[str, tuple[str, ...]] = {
    "Login": ("login", "logout", "authentication", "sign in", "sign-in", "session"),
    "Case creation": ("case created", "case_created"),
    "Document upload": ("upload", "document added", "document version", "version added"),
    "Findings": ("finding", "draft saved", "report version", "response"),
    "Approval / rejection": ("approved", "sent back", "reject", "signed off", "approval", "review"),
    "Administrative": ("admin", "role", "user ", "authorization_denied", "authorisation", "config", "unlock", "reopen"),
}
MAX_ROWS = 50_000
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Filters:
    actor: str | None = None
    case_id: str | None = None
    categories: tuple[str, ...] = ()
    outcome: str | None = None
    date_from: date | None = None
    date_to: date | None = None          # inclusive calendar day (UTC)
    text: str | None = None


def categorise(action: str) -> str:
    a = (action or "").lower()
    for name, needles in CATEGORIES.items():
        if any(n in a for n in needles):
            return name
    return "Other"


def _like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def build_query(f: Filters, *, limit: int = 1000, offset: int = 0) -> tuple[str, list]:
    """Parameterised SELECT (no value is ever interpolated into the SQL text)."""
    where, params = ["1=1"], []
    if f.actor:
        where.append("actor_id = %s"); params.append(f.actor)
    if f.case_id:
        where.append("resource_id = %s"); params.append(str(f.case_id))
    if f.outcome:
        where.append("lower(outcome) = lower(%s)"); params.append(f.outcome)
    if f.date_from:
        where.append("created_at >= %s"); params.append(datetime.combine(f.date_from, time.min, timezone.utc))
    if f.date_to:
        where.append("created_at < %s"); params.append(datetime.combine(f.date_to + timedelta(days=1), time.min, timezone.utc))
    if f.text:
        where.append("(action ILIKE %s ESCAPE '\\' OR details::text ILIKE %s ESCAPE '\\')")
        params += [_like(f.text), _like(f.text)]
    unknown = [c for c in f.categories if c not in CATEGORIES and c != "Other"]
    if unknown:
        raise ValueError(f"unknown categories: {unknown}")
    cat_clauses = []
    for c in f.categories:
        if c == "Other":
            continue
        cat_clauses.append("(" + " OR ".join("lower(action) LIKE %s" for _ in CATEGORIES[c]) + ")")
        params += [f"%{n}%" for n in CATEGORIES[c]]
    if cat_clauses:
        where.append("(" + " OR ".join(cat_clauses) + ")")
    limit = max(1, min(int(limit), MAX_ROWS)); offset = max(0, int(offset))
    sql = (
        "SELECT event_id, actor_id, action, resource_type, resource_id, outcome, correlation_id, "
        "details, created_at FROM audit_events WHERE " + " AND ".join(where) +
        " ORDER BY created_at DESC, event_id DESC LIMIT %s OFFSET %s"
    )
    return sql, params + [limit, offset]


def fetch_events(conn, f: Filters | None = None, *, limit: int = 1000, offset: int = 0) -> list[dict]:
    """``conn`` is a psycopg connection (or heron_pg wrapper using %s placeholders)."""
    sql, params = build_query(f or Filters(), limit=limit, offset=offset)
    cur = conn.execute(sql, params)
    cols = ["event_id", "actor_id", "action", "resource_type", "resource_id", "outcome",
            "correlation_id", "details", "created_at"]
    rows = []
    for r in cur.fetchall():
        d = dict(zip(cols, r))
        if isinstance(d["details"], str):
            try:
                d["details"] = json.loads(d["details"])
            except ValueError:
                pass
        if isinstance(d["created_at"], datetime) and d["created_at"].tzinfo:
            d["created_at"] = d["created_at"].astimezone(timezone.utc)  # session time zone must not leak into exports
        d["category"] = categorise(d["action"])
        rows.append(d)
    return rows


def summarise(events: list[dict]) -> dict:
    """Counts for dashboard tiles: by category, by user, by outcome, failed logins."""
    by_cat: dict[str, int] = {}; by_user: dict[str, int] = {}; by_out: dict[str, int] = {}
    failed_logins = 0
    for e in events:
        by_cat[e["category"]] = by_cat.get(e["category"], 0) + 1
        by_user[e["actor_id"]] = by_user.get(e["actor_id"], 0) + 1
        o = (e["outcome"] or "").lower()
        by_out[o] = by_out.get(o, 0) + 1
        if e["category"] == "Login" and o not in {"success", "ok"}:
            failed_logins += 1
    return {"total": len(events), "by_category": by_cat, "by_user": by_user,
            "by_outcome": by_out, "failed_logins": failed_logins}


def _safe_cell(v) -> str:
    s = "" if v is None else (json.dumps(v, default=str, sort_keys=True) if isinstance(v, (dict, list)) else str(v))
    return "'" + s if s.startswith(_FORMULA) else s


def to_csv(events: list[dict]) -> bytes:
    if len(events) > MAX_ROWS:
        raise ValueError(f"export is limited to {MAX_ROWS} rows; narrow the filters")
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    cols = ["created_at", "actor_id", "category", "action", "resource_type", "resource_id",
            "outcome", "correlation_id", "event_id", "details"]
    w.writerow(cols)
    for e in events:
        w.writerow([_safe_cell(e.get(c)) for c in cols])
    return out.getvalue().encode("utf-8")
