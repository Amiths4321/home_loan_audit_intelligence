"""Workflow task rules (pure) and service behaviour (live test database only)."""
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from src.workflow import tasks as rules

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


# ---- pure rules -------------------------------------------------------------

def test_closed_tasks_are_never_overdue():
    assert rules.sla_state("DONE", NOW - timedelta(days=3), NOW).state == "CLOSED"
    assert rules.sla_state("CANCELLED", NOW - timedelta(days=3), NOW).state == "CLOSED"


def test_sla_states_for_open_tasks():
    assert rules.sla_state("OPEN", None, NOW).state == "NO_DUE_DATE"
    overdue = rules.sla_state("OPEN", NOW - timedelta(hours=2), NOW)
    assert overdue.state == "OVERDUE" and overdue.overdue_by == timedelta(hours=2)
    assert rules.sla_state("IN_PROGRESS", NOW + timedelta(hours=5), NOW).state == "DUE_SOON"
    assert rules.sla_state("OPEN", NOW + timedelta(days=3), NOW).state == "ON_TRACK"


def test_naive_datetimes_are_refused():
    with pytest.raises(rules.WorkflowRuleError):
        rules.sla_state("OPEN", datetime(2026, 12, 22, 12, 0), NOW)


def test_owner_and_reason_are_required():
    with pytest.raises(rules.WorkflowRuleError):
        rules.require_owner("   ")
    with pytest.raises(rules.WorkflowRuleError):
        rules.check_reassignment("a", "b", "OPEN", "  ")


def test_reassignment_rules():
    assert rules.check_reassignment("maker1", " checker1 ", "OPEN", "covering leave") == "checker1"
    with pytest.raises(rules.WorkflowRuleError):
        rules.check_reassignment("maker1", "MAKER1", "OPEN", "same person")
    with pytest.raises(rules.WorkflowRuleError):
        rules.check_reassignment("maker1", "checker1", "DONE", "too late")


def test_escalation_moves_exactly_one_level():
    assert rules.check_escalation(0, "OPEN", "zonal1", "overdue 3 days") == (1, "zonal1")
    assert rules.check_escalation(1, "ESCALATED", "head", "still open") == (2, "head")
    with pytest.raises(rules.WorkflowRuleError):
        rules.check_escalation(0, "CANCELLED", "zonal1", "closed")
    with pytest.raises(rules.WorkflowRuleError):
        rules.check_escalation(0, "OPEN", "zonal1", "")


# ---- service against a live test database ----------------------------------

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
live = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")
ALL = lambda *_: True  # noqa: E731  (global caller: every branch in scope)


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run workflow tests against the demo database.")
    url = TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    c = psycopg.connect(url)
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def seed_case(conn, zone="Z1", branch_suffix="A"):
    """A case linked to a loan in a branch of the given zone. Returns the case id."""
    branch_id = f"WF-BR-{zone}-{branch_suffix}"
    loan_id = f"WF-LN-{uuid.uuid4().hex[:8]}"
    case_id = f"WF-{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO branches (branch_id, branch_name, state, region_id, zone_id, city, branch_type, "
            "active_status, created_at) VALUES (%s, 'WF test branch', 'KA', %s, %s, '', '', 'ACTIVE', now()) "
            "ON CONFLICT DO NOTHING", (branch_id, f"R-{zone}", zone))
        cur.execute(
            "INSERT INTO loan_records (loan_id, branch_id, loan_status, source_payload, created_at, updated_at) "
            "VALUES (%s, %s, 'OPEN', '{}', now(), now())", (loan_id, branch_id))
        cur.execute(
            "INSERT INTO audit_cases (case_id, status, loan_reference) VALUES (%s, 'Draft', %s)",
            (case_id, loan_id))
    return case_id


@live
def test_task_lifecycle_writes_history(conn):
    from src.workflow import task_service as svc

    case_id = seed_case(conn)
    task_id = svc.create_task(conn, case_id=case_id, stage="Sanction review", owner_id="maker1",
                              actor_id="admin1", scope=ALL, owner_check=ALL, due_at=NOW - timedelta(hours=1))
    svc.reassign_task(conn, task_id=task_id, new_owner="checker1", actor_id="admin1",
                      reason="leave cover", scope=ALL, owner_check=ALL)
    level = svc.escalate_task(conn, task_id=task_id, escalated_to="zonal1", actor_id="checker1",
                              reason="overdue", scope=ALL, owner_check=ALL)
    assert level == 1

    queue = svc.list_queue(conn, owner_id="zonal1", now=NOW)
    assert len(queue) == 1
    assert queue[0]["escalation_level"] == 1
    assert queue[0]["status"] == "ESCALATED"
    assert queue[0]["sla_state"] == "OVERDUE"

    with conn.cursor() as cur:
        cur.execute("SELECT to_state FROM workflow_transitions WHERE task_id = %s ORDER BY at", (task_id,))
        states = [r[0] for r in cur.fetchall()]
    assert states == ["OPEN", "REASSIGNED", "ESCALATED"]


@live
def test_close_marks_done_and_refuses_twice(conn):
    from src.workflow import task_service as svc

    case_id = seed_case(conn)
    task_id = svc.create_task(conn, case_id=case_id, stage="Legal", owner_id="maker1",
                              actor_id="admin1", scope=ALL, owner_check=ALL)
    svc.close_task(conn, task_id=task_id, actor_id="maker1", scope=ALL)
    with pytest.raises(rules.WorkflowRuleError):
        svc.close_task(conn, task_id=task_id, actor_id="maker1", scope=ALL)


@live
def test_out_of_scope_case_is_refused(conn):
    from src.workflow import task_service as svc

    case_id = seed_case(conn, zone="Z9")
    with pytest.raises(svc.TaskAccessDenied):
        svc.create_task(conn, case_id=case_id, stage="Legal", owner_id="maker1",
                        actor_id="admin1", scope=lambda b, r, z: z == "Z1", owner_check=ALL)


@live
def test_case_without_loan_is_refused_for_non_global_callers(conn):
    from src.workflow import task_service as svc

    case_id = f"WF-NOLOAN-{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute("INSERT INTO audit_cases (case_id, status) VALUES (%s, 'Draft')", (case_id,))
    with pytest.raises(svc.TaskAccessDenied):
        svc.create_task(conn, case_id=case_id, stage="Legal", owner_id="maker1",
                        actor_id="admin1", scope=ALL, owner_check=ALL)


@live
def test_queue_hides_other_owners_out_of_scope_tasks(conn):
    from src.workflow import task_service as svc

    inside = seed_case(conn, zone="Z1")
    outside = seed_case(conn, zone="Z9")
    svc.create_task(conn, case_id=inside, stage="A", owner_id="maker-q", actor_id="admin1", scope=ALL, owner_check=ALL)
    svc.create_task(conn, case_id=outside, stage="B", owner_id="maker-q", actor_id="admin1", scope=ALL, owner_check=ALL)
    only_z1 = lambda b, r, z: z == "Z1"  # noqa: E731
    seen = svc.list_queue(conn, owner_id="maker-q", now=NOW, viewer_id="auditor-z1", scope=only_z1)
    assert [t["audit_case_id"] for t in seen] == [inside]
    own = svc.list_queue(conn, owner_id="maker-q", now=NOW, viewer_id="maker-q", scope=None)
    assert len(own) == 2


@live
def test_escalation_cannot_skip_a_level_in_the_database(conn):
    import psycopg
    from src.workflow import task_service as svc

    case_id = seed_case(conn)
    task_id = svc.create_task(conn, case_id=case_id, stage="Legal", owner_id="maker1",
                              actor_id="admin1", scope=ALL, owner_check=ALL)
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO workflow_escalations (escalation_id, task_id, from_level, to_level, escalated_to, "
                "reason, actor_id) VALUES (%s, %s, 0, 2, 'x', 'skip', 'admin1')",
                (str(uuid.uuid4()), task_id),
            )


@live
def test_new_owner_outside_case_scope_is_refused(conn):
    from src.workflow import task_service as svc

    case_id = seed_case(conn, zone="Z1")
    only_z9 = lambda owner, b, r, z: z == "Z9"  # noqa: E731
    with pytest.raises(svc.TaskAccessDenied):
        svc.create_task(conn, case_id=case_id, stage="Legal", owner_id="maker1",
                        actor_id="admin1", scope=ALL, owner_check=only_z9)


def test_owner_check_uses_the_owners_own_demo_scope():
    from src.security.demo_roles import owner_check_from_users

    users = {
        "zone_one_auditor": {"username": "zone_one_auditor", "roles": ["auditor"]},
        "branch_maker": {"username": "branch_maker", "roles": ["maker"]},
        "viewer_only": {"username": "viewer_only", "roles": ["viewer"]},
    }
    check = owner_check_from_users(users)
    # auditor is scoped to zone Z1; maker and viewer to branch B01 (demo mapping)
    assert check("zone_one_auditor", "BR-1", "R-1", "Z1") is True
    assert check("zone_one_auditor", "BR-9", "R-9", "Z9") is False
    assert check("branch_maker", "B01", "R-1", "Z1") is True
    assert check("branch_maker", "B02", "R-1", "Z1") is False
    assert check("unknown_user", "B01", "R-1", "Z1") is False
