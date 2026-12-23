"""Stage 1 KPI loaders against a live test database (read-only, never the demo database)."""
import os
import uuid
from datetime import timezone

import pytest

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


@pytest.fixture
def session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run loader tests against the demo database.")
    engine = create_engine(TEST_URL)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
        engine.dispose()


def _seed(session):
    from sqlalchemy import text

    case_id = f"KPI-{uuid.uuid4().hex[:8]}"
    event_id = str(uuid.uuid4())
    session.execute(text(
        "INSERT INTO audit_cases (case_id, status, created_at, loan_reference) "
        "VALUES (:c, 'Draft', '2026-12-01T10:00:00+00:00', 'LN-KPI')"), {"c": case_id})
    session.execute(text(
        "INSERT INTO audit_events (event_id, actor_id, action, resource_type, resource_id, outcome, details, created_at) "
        "VALUES (:e, 'kpi-user', 'kpi-test', 'case', :c, 'success', '{}', now())"), {"e": event_id, "c": case_id})
    session.commit()
    return case_id, event_id


def test_case_loader_returns_seeded_case_with_parsed_open_time(session):
    from src.analytics.loader import load_case_rows

    case_id, _ = _seed(session)
    rows = {r["case_id"]: r for r in load_case_rows(session)}
    assert case_id in rows
    assert rows[case_id]["status"] == "Draft"
    assert rows[case_id]["opened_at"].tzinfo is not None
    assert rows[case_id]["opened_at"].astimezone(timezone.utc).year == 2026


def test_event_loader_returns_seeded_event(session):
    from src.analytics.loader import load_audit_event_rows

    _, event_id = _seed(session)
    session.rollback()
    events = load_audit_event_rows(session)
    assert any(e["actor_id"] == "kpi-user" and e["action"] == "kpi-test" for e in events)


def test_finding_loader_runs_read_only(session):
    from src.analytics.loader import load_finding_rows

    assert isinstance(load_finding_rows(session), list)


def test_loader_session_cannot_write(session):
    import sqlalchemy.exc

    from src.analytics.loader import load_case_rows
    from sqlalchemy import text

    load_case_rows(session)  # sets the read-only transaction
    with pytest.raises(sqlalchemy.exc.DBAPIError):
        session.execute(text("INSERT INTO audit_cases (case_id, status) VALUES (:c, 'x')"),
                        {"c": f"RO-{uuid.uuid4().hex[:6]}"})
    session.rollback()
