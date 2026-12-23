"""Stage 5: role-change history and security-event review (live test database only)."""
import os
import uuid

import pytest

from src.security import security_events as se

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
live = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run security-event tests against the demo database.")
    c = psycopg.connect(TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1))
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def _failed_login(conn, actor):
    event_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO audit_events (event_id, actor_id, action, resource_type, outcome, details, created_at) "
            "VALUES (%s, %s, 'login', 'session', 'FAILURE', '{}', now())", (event_id, actor))
    return event_id


@live
def test_role_change_is_recorded_and_listed(conn):
    actor = f"admin-{uuid.uuid4().hex[:6]}"
    se.record_role_change(conn, actor=actor, target="demo_maker", old_roles=["maker"],
                          new_roles=["maker", "checker"])
    row = [r for r in se.role_changes(conn) if r["actor_id"] == actor][0]
    assert row["target"] == "demo_maker"
    assert row["details"]["to"] == ["checker", "maker"]


@live
def test_no_change_is_not_recorded(conn):
    with pytest.raises(ValueError):
        se.record_role_change(conn, actor="a", target="b", old_roles=["maker"], new_roles=["maker"])


@live
def test_failed_login_is_open_until_reviewed(conn):
    event_id = _failed_login(conn, f"user-{uuid.uuid4().hex[:6]}")
    assert any(e["event_id"] == event_id for e in se.open_security_events(conn))
    se.record_review(conn, event_id=event_id, reviewer="auditor1", decision="REVIEWED",
                     reason="Known user mistyped password")
    assert not any(e["event_id"] == event_id for e in se.open_security_events(conn))


@live
def test_review_needs_a_reason_a_known_event_and_a_valid_decision(conn):
    event_id = _failed_login(conn, "someone")
    with pytest.raises(ValueError):
        se.record_review(conn, event_id=event_id, reviewer="a", decision="REVIEWED", reason="  ")
    with pytest.raises(ValueError):
        se.record_review(conn, event_id=str(uuid.uuid4()), reviewer="a", decision="REVIEWED", reason="x")
    with pytest.raises(ValueError):
        se.record_review(conn, event_id=event_id, reviewer="a", decision="CLOSED", reason="x")


@live
def test_database_refuses_editing_a_review(conn):
    import psycopg

    event_id = _failed_login(conn, "someone-else")
    review_id = se.record_review(conn, event_id=event_id, reviewer="a", decision="NEEDS_FOLLOW_UP",
                                 reason="Check with branch")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.cursor() as cur:
            cur.execute("UPDATE security_event_reviews SET decision = 'REVIEWED' WHERE review_id = %s", (review_id,))
