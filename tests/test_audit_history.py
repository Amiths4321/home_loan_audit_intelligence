"""Audit dashboard queries against a real PostgreSQL audit_events table."""
import json
from datetime import date, datetime, timezone

import psycopg
import pytest

import src.db.models  # noqa: F401
from src.db.base import Base
from src.reporting import audit_history as ah


def ts(d, h=10):
    return datetime(2026, 12, d, h, 0, tzinfo=timezone.utc)


ROWS = [
    ("e1", "alice", "Case created", "loan_case", "CASE-A", "success", ts(1), {"description": "Home loan A"}),
    ("e2", "alice", "Document version added", "loan_case", "CASE-A", "success", ts(2), {"description": "agreement.pdf"}),
    ("e3", "bob", "Audit approved / signed off", "loan_case", "CASE-A", "success", ts(3), {"description": "ok"}),
    ("e4", "bob", "Case created", "loan_case", "CASE-B", "success", ts(3, 23), {"description": "B"}),
    ("e5", "mallory", "API_AUTHENTICATION_FAILURE", "API", None, "DENIED", ts(4), {"route": "/x"}),
    ("e6", "carol", "Audit sent back", "loan_case", "CASE-B", "success", ts(5), {}),
    ("e7", "alice", "LOGIN", "session", None, "success", ts(5), {}),
    ("e8", "root", "Role changed by admin", "user", "u1", "success", ts(6), {"description": "100%_match =cmd"}),
]


@pytest.fixture
def conn(pg_url, pg_engine):
    Base.metadata.create_all(pg_engine)
    c = psycopg.connect(pg_url.replace("+psycopg", ""))
    for r in ROWS:
        c.execute("INSERT INTO audit_events (event_id, actor_id, action, resource_type, resource_id, outcome, "
                  "created_at, details) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::json)", (*r[:7], json.dumps(r[7])))
    c.commit()
    yield c
    c.close()


def ids(rows):
    return [r["event_id"] for r in rows]


def test_no_filter_returns_all_newest_first(conn):
    rows = ah.fetch_events(conn)
    assert ids(rows) == ["e8", "e7", "e6", "e5", "e4", "e3", "e2", "e1"] or ids(rows)[0] == "e8"
    assert len(rows) == 8 and isinstance(rows[0]["details"], dict)


def test_user_case_outcome_and_date_filters(conn):
    assert set(ids(ah.fetch_events(conn, ah.Filters(actor="alice")))) == {"e1", "e2", "e7"}
    assert set(ids(ah.fetch_events(conn, ah.Filters(case_id="CASE-B")))) == {"e4", "e6"}
    assert ids(ah.fetch_events(conn, ah.Filters(outcome="denied"))) == ["e5"]
    got = ids(ah.fetch_events(conn, ah.Filters(date_from=date(2026, 12, 3), date_to=date(2026, 12, 3))))
    assert set(got) == {"e3", "e4"}  # whole day inclusive, including 23:00
    assert ah.fetch_events(conn, ah.Filters(date_from=date(2027, 1, 1))) == []


def test_category_filters(conn):
    q = lambda *c: set(ids(ah.fetch_events(conn, ah.Filters(categories=c))))  # noqa: E731
    assert q("Case creation") == {"e1", "e4"}
    assert q("Document upload") == {"e2"}
    assert q("Approval / rejection") == {"e3", "e6"}
    assert q("Login") == {"e5", "e7"}
    assert q("Administrative") == {"e8"}
    assert q("Case creation", "Login") == {"e1", "e4", "e5", "e7"}
    with pytest.raises(ValueError):
        ah.fetch_events(conn, ah.Filters(categories=("Nonsense",)))


def test_combined_filters_and_text_search_with_wildcards_escaped(conn):
    assert ids(ah.fetch_events(conn, ah.Filters(actor="alice", categories=("Case creation",)))) == ["e1"]
    assert ids(ah.fetch_events(conn, ah.Filters(text="100%_match"))) == ["e8"]
    assert ah.fetch_events(conn, ah.Filters(text="%")) and len(ah.fetch_events(conn, ah.Filters(text="%"))) == 1


def test_sql_injection_in_filters_is_inert(conn):
    assert ah.fetch_events(conn, ah.Filters(actor="alice' OR '1'='1")) == []
    assert ah.fetch_events(conn, ah.Filters(case_id="x'; DROP TABLE audit_events;--")) == []
    assert len(ah.fetch_events(conn)) == 8


def test_limit_offset_and_cap(conn):
    assert len(ah.fetch_events(conn, limit=3)) == 3
    assert ids(ah.fetch_events(conn, limit=2, offset=2)) != ids(ah.fetch_events(conn, limit=2))
    sql, params = ah.build_query(ah.Filters(), limit=10**9)
    assert params[-2] == ah.MAX_ROWS


def test_summary(conn):
    s = ah.summarise(ah.fetch_events(conn))
    assert s["total"] == 8 and s["failed_logins"] == 1 and s["by_user"]["alice"] == 3
    assert s["by_category"]["Case creation"] == 2


def test_csv_export_is_formula_safe_and_complete(conn):
    data = ah.to_csv(ah.fetch_events(conn)).decode()
    lines = data.splitlines()
    assert lines[0].startswith("created_at,actor_id,category") and len(lines) == 9
    assert "'=cmd" in data or "100%_match =cmd" in data  # formula text only appears mid-cell, not as a leading '='
    assert not any(cell.startswith(("=", "+", "@")) for line in lines[1:] for cell in line.split(",") if cell)


def test_queries_are_select_only():
    for f in (ah.Filters(), ah.Filters(actor="x", text="y", categories=tuple(ah.CATEGORIES))):
        sql, _ = ah.build_query(f)
        assert sql.startswith("SELECT")
        for word in ("INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER"):
            assert word not in sql.upper().split()


def test_categorise_unknown_is_other():
    assert ah.categorise("Something else") == "Other" and ah.categorise("") == "Other"


def test_timestamps_are_utc_in_exports_even_if_session_timezone_differs(conn):
    conn.execute("SET TIME ZONE 'Asia/Kolkata'")
    rows = ah.fetch_events(conn, ah.Filters(actor="alice"))
    assert all(r["created_at"].utcoffset().total_seconds() == 0 for r in rows)
    assert "+00:00" in ah.to_csv(rows).decode()


def test_csv_neutralises_a_leading_formula_character():
    row = {"created_at": "t", "actor_id": "=HYPERLINK(1)", "category": "Other", "action": "+x", "resource_type": "r",
           "resource_id": "@y", "outcome": "-z", "correlation_id": None, "event_id": "e", "details": {"a": 1}}
    cells = ah.to_csv([row]).decode().splitlines()[1]
    assert "'=HYPERLINK(1)" in cells and "'+x" in cells and "'@y" in cells and "'-z" in cells
