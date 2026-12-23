"""Stage 4 persistence: assessments, alerts and overrides (live test database only)."""
import os
import uuid

import pytest

from src.risk.engine import RiskResult
from src.risk import store

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
live = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run risk tests against the demo database.")
    c = psycopg.connect(TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1))
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def _case(conn):
    case_id = f"RISK-{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute("INSERT INTO audit_cases (case_id, status) VALUES (%s, 'Draft')", (case_id,))
    return case_id


def _triggered(code="DOC-MISSING"):
    return RiskResult(code=code, name="x", severity="HIGH", configured=True, triggered=True,
                      explanation="Missing KYC", inputs={"required_types": ["KYC"], "present_types": []})


def _not_configured(code="AFF-RATIO"):
    return RiskResult(code=code, name="x", severity="HIGH", configured=False, triggered=False,
                      explanation="Limit not configured; not evaluated.")


@live
def test_triggered_alert_is_open_until_overridden(conn):
    case_id = _case(conn)
    ids = store.save_assessments(conn, case_id, [_triggered()])
    alerts = store.open_alerts(conn, case_id)
    assert [a["assessment_id"] for a in alerts] == ids

    store.record_override(conn, ids[0], "reviewer1", "KYC received by post, verified")
    assert store.open_alerts(conn, case_id) == []


@live
def test_unconfigured_indicator_is_stored_but_never_an_alert(conn):
    case_id = _case(conn)
    store.save_assessments(conn, case_id, [_not_configured()])
    assert store.open_alerts(conn, case_id) == []


@live
def test_override_needs_a_reason_and_an_existing_assessment(conn):
    case_id = _case(conn)
    (aid,) = store.save_assessments(conn, case_id, [_triggered()])
    with pytest.raises(ValueError):
        store.record_override(conn, aid, "reviewer1", "   ")
    with pytest.raises(ValueError):
        store.record_override(conn, str(uuid.uuid4()), "reviewer1", "reason")


@live
def test_database_refuses_an_edit_to_a_stored_assessment(conn):
    import psycopg

    case_id = _case(conn)
    (aid,) = store.save_assessments(conn, case_id, [_triggered()])
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.cursor() as cur:
            cur.execute("UPDATE risk_assessments SET triggered = false WHERE assessment_id = %s", (aid,))


@live
def test_database_refuses_a_triggered_result_that_is_not_configured(conn):
    import psycopg

    case_id = _case(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO risk_assessments (assessment_id, audit_case_id, indicator_code, indicator_version, "
                "severity, configured, triggered, explanation, inputs_json) "
                "VALUES (%s, %s, 'X', '1', 'HIGH', false, true, 'e', '{}')", (str(uuid.uuid4()), case_id))
