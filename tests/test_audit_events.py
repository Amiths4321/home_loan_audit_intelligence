"""audit_events read/write agreement on the real PostgreSQL schema."""

import logging
from datetime import timezone

import pandas as pd
import psycopg
import pytest

logging.disable(logging.CRITICAL)
import app_v3_themed as app  # noqa: E402
import heron_pg  # noqa: E402
from src.db.base import Base  # noqa: E402
import src.db.models  # noqa: F401, E402

COLUMNS = ["event_id", "actor_id", "action", "resource_type", "resource_id",
           "outcome", "correlation_id", "details", "created_at"]


@pytest.fixture
def conn(pg_url, pg_engine):
    Base.metadata.create_all(pg_engine)
    c = heron_pg.connect(pg_url.replace("+psycopg", ""))
    heron_pg.apply_schema(c)
    yield c
    c.close()


def test_schema_columns_are_the_documented_ones(conn):
    cols = [r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name='audit_events' ORDER BY ordinal_position")]
    assert cols == COLUMNS


def test_write_filter_order_and_utc(conn):
    app._workflow_event(conn, "CASE-A", "alice", "Case created", "first")
    app._workflow_event(conn, "CASE-B", "bob", "Case created", "other case")
    app._workflow_event(conn, "CASE-A", "carol", "Submitted", "second")
    conn.commit()
    df = pd.read_sql_query(
        "SELECT created_at, actor_id, action, details->>'description' AS d "
        "FROM audit_events WHERE resource_type='loan_case' AND resource_id=%s "
        "ORDER BY created_at, event_id", conn, params=("CASE-A",))
    assert list(df["actor_id"]) == ["alice", "carol"]          # filtered + ordered
    assert list(df["d"]) == ["first", "second"]
    assert all(ts.tzinfo is not None and ts.utcoffset().total_seconds() == 0
               for ts in df["created_at"].dt.to_pydatetime())  # stored as UTC


def test_history_is_immutable(conn):
    app._workflow_event(conn, "CASE-A", "alice", "Case created", "x")
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE audit_events SET action='tampered'")
    conn.rollback()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM audit_events")
    conn.rollback()
