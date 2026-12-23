"""Constraint and append-only tests for the enterprise tables (migration f1a2b3c4d5e6).

Runs only when ENTERPRISE_TEST_DATABASE_URL is set to an isolated test database.
It refuses to run against heronidp_migrated or any URL that names the application database.
"""
import os
import uuid

import psycopg
import pytest

URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")

if URL and "heronidp_migrated" in URL:
    raise RuntimeError("Refusing to run schema tests against the application database.")


def _conn():
    dsn = URL.replace("postgresql+psycopg://", "postgresql://", 1)
    return psycopg.connect(dsn, autocommit=True)


@pytest.fixture()
def case_id():
    cid = f"TEST-{uuid.uuid4().hex[:8]}"
    with _conn() as c:
        c.execute("INSERT INTO audit_cases (case_id, status) VALUES (%s, 'Draft')", (cid,))
    # No cleanup: the append-only tables correctly refuse deletes of rows that reference
    # this case. The test database is disposable and is dropped with its container.
    yield cid


def _task(cid):
    tid = str(uuid.uuid4())
    with _conn() as c:
        c.execute("INSERT INTO workflow_tasks (task_id, audit_case_id, stage, owner_id) "
                  "VALUES (%s, %s, 'AUDIT_REVIEW', 'maker_a')", (tid, cid))
    return tid


def test_task_owner_must_not_be_blank(case_id):
    with _conn() as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO workflow_tasks (task_id, audit_case_id, stage, owner_id) "
                  "VALUES (%s, %s, 'AUDIT_REVIEW', '   ')", (str(uuid.uuid4()), case_id))


def test_return_transition_requires_reason(case_id):
    tid = _task(case_id)
    with _conn() as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason) "
                  "VALUES (%s, %s, 'OPEN', 'RETURNED', 'checker_b', '  ')", (str(uuid.uuid4()), tid))


def test_transition_is_append_only(case_id):
    tid = _task(case_id)
    tr = str(uuid.uuid4())
    with _conn() as c:
        c.execute("INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason) "
                  "VALUES (%s, %s, 'OPEN', 'DONE', 'checker_b', '')", (tr, tid))
    with _conn() as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE workflow_transitions SET actor_id = 'someone' WHERE transition_id = %s", (tr,))
    with _conn() as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM workflow_transitions WHERE transition_id = %s", (tr,))


def test_triggered_risk_needs_configured_threshold(case_id):
    with _conn() as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO risk_assessments (assessment_id, audit_case_id, indicator_code, indicator_version, "
                  "severity, configured, triggered, explanation) "
                  "VALUES (%s, %s, 'INC-DISC', '1', 'HIGH', false, true, 'x')", (str(uuid.uuid4()), case_id))


def test_override_requires_reason_and_is_append_only(case_id):
    aid = str(uuid.uuid4())
    with _conn() as c:
        c.execute("INSERT INTO risk_assessments (assessment_id, audit_case_id, indicator_code, indicator_version, "
                  "severity, configured, triggered, explanation) "
                  "VALUES (%s, %s, 'DOC-MISSING', '1', 'HIGH', true, false, 'ok')", (aid, case_id))
    with _conn() as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO risk_overrides (override_id, assessment_id, actor_id, reason) "
                  "VALUES (%s, %s, 'reviewer1', ' ')", (str(uuid.uuid4()), aid))
    oid = str(uuid.uuid4())
    with _conn() as c:
        c.execute("INSERT INTO risk_overrides (override_id, assessment_id, actor_id, reason) "
                  "VALUES (%s, %s, 'reviewer1', 'Confirmed with employer letter')", (oid, aid))
    with _conn() as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM risk_overrides WHERE override_id = %s", (oid,))


def test_duplicate_link_rejects_self_reference():
    with _conn() as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO document_duplicate_links (link_id, document_id, duplicate_of_document_id, sha256) "
                  "VALUES (%s, 'D1', 'D1', %s)", (str(uuid.uuid4()), "a" * 64))
