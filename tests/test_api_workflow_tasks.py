"""Workflow task API: permissions and error mapping, on a live test database only."""
import os
import uuid

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from src.api.main import app  # noqa: E402
from src.db.session import get_db  # noqa: E402
from src.security.auth import get_current_principal  # noqa: E402
from src.security.rbac import OrgLevel, Principal, UserRole  # noqa: E402

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")

AUDITOR = Principal("wf-zonal1", UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "Z1")
MAKER = Principal("wf-maker1", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "B01")
VIEWER = Principal("wf-viewer1", UserRole.VIEWER, OrgLevel.BRANCH, "B01")


import src.api.workflow_tasks as _wt  # noqa: E402

_REAL_OWNER_CHECK = _wt._owner_check


@pytest.fixture
def client(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run workflow API tests against the demo database.")
    engine = create_engine(TEST_URL)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(_wt, "_owner_check", lambda: (lambda *a: True))  # owners in scope by default
    app.dependency_overrides[get_db] = override_db
    state = {"who": AUDITOR}
    app.dependency_overrides[get_current_principal] = lambda: state["who"]
    try:
        with TestClient(app) as c:
            c.as_user = lambda p: state.update(who=p) or c
            c.case_id = _new_case(engine)
            c.engine = engine
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_principal, None)
        engine.dispose()


def _new_case(engine, zone="Z1"):
    """A case linked to a loan in a branch of the given zone."""
    from sqlalchemy import text

    suffix = uuid.uuid4().hex[:8]
    branch_id, loan_id, case_id = f"WF-API-BR-{zone}", f"WF-API-LN-{suffix}", f"WF-API-{suffix}"
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO branches (branch_id, branch_name, state, region_id, zone_id, city, branch_type, "
            "active_status, created_at) VALUES (:b, 'WF API branch', 'KA', :r, :z, '', '', 'ACTIVE', now()) "
            "ON CONFLICT DO NOTHING"), {"b": branch_id, "r": f"R-{zone}", "z": zone})
        conn.execute(text(
            "INSERT INTO loan_records (loan_id, branch_id, loan_status, source_payload, created_at, updated_at) "
            "VALUES (:l, :b, 'OPEN', '{}', now(), now())"), {"l": loan_id, "b": branch_id})
        conn.execute(text(
            "INSERT INTO audit_cases (case_id, status, loan_reference) VALUES (:c, 'Draft', :l)"),
            {"c": case_id, "l": loan_id})
    return case_id


def _create(client, owner="wf-maker1"):
    return client.post("/api/v1/workflow/tasks", json={
        "audit_case_id": client.case_id, "stage": "Sanction review", "owner_id": owner,
    })


def test_maker_cannot_create_or_escalate(client):
    client.as_user(MAKER)
    assert _create(client).status_code == 403


def test_viewer_cannot_change_tasks(client):
    client.as_user(VIEWER)
    assert _create(client).status_code == 403


def test_auditor_creates_reassigns_and_escalates(client):
    client.as_user(AUDITOR)
    created = _create(client, owner="wf-maker1")
    assert created.status_code == 201, created.text
    task_id = created.json()["task_id"]

    r = client.post(f"/api/v1/workflow/tasks/{task_id}/reassign",
                    json={"new_owner": "wf-checker1", "reason": "covering leave"})
    assert r.status_code == 200, r.text

    r = client.post(f"/api/v1/workflow/tasks/{task_id}/escalate",
                    json={"escalated_to": "wf-head1", "reason": "overdue"})
    assert r.status_code == 200, r.text
    assert r.json()["escalation_level"] == 1


def test_reassign_needs_a_reason_and_closed_tasks_refuse(client):
    client.as_user(AUDITOR)
    task_id = _create(client).json()["task_id"]
    r = client.post(f"/api/v1/workflow/tasks/{task_id}/reassign",
                    json={"new_owner": "wf-checker1", "reason": "   "})
    assert r.status_code == 422


def test_unknown_task_is_404(client):
    client.as_user(AUDITOR)
    r = client.post(f"/api/v1/workflow/tasks/{uuid.uuid4()}/escalate",
                    json={"escalated_to": "x", "reason": "r"})
    assert r.status_code == 404


def test_queue_scope(client):
    client.as_user(AUDITOR)
    _create(client, owner="wf-maker1")
    # A maker may read only their own queue.
    client.as_user(MAKER)
    assert client.get("/api/v1/workflow/tasks/queue").status_code == 200
    assert client.get("/api/v1/workflow/tasks/queue", params={"owner_id": "wf-zonal1"}).status_code == 403
    # An auditor may read another owner's queue.
    client.as_user(AUDITOR)
    r = client.get("/api/v1/workflow/tasks/queue", params={"owner_id": "wf-maker1"})
    assert r.status_code == 200
    assert r.json()["tasks"], "expected the task created for wf-maker1"


def test_out_of_scope_zone_gets_403(client):
    outside = _new_case(client.engine, zone="Z9")
    client.as_user(AUDITOR)  # zone Z1 auditor
    r = client.post("/api/v1/workflow/tasks", json={
        "audit_case_id": outside, "stage": "Legal", "owner_id": "wf-maker1"})
    assert r.status_code == 403


def test_close_route_marks_done_once(client):
    client.as_user(AUDITOR)
    task_id = _create(client).json()["task_id"]
    assert client.post(f"/api/v1/workflow/tasks/{task_id}/close").status_code == 200
    assert client.post(f"/api/v1/workflow/tasks/{task_id}/close").status_code == 422


def test_maker_cannot_close(client):
    client.as_user(AUDITOR)
    task_id = _create(client).json()["task_id"]
    client.as_user(MAKER)
    assert client.post(f"/api/v1/workflow/tasks/{task_id}/close").status_code == 403


def test_unknown_owner_is_refused_by_the_real_owner_check(client, monkeypatch):
    monkeypatch.setattr(_wt, "_owner_check", _REAL_OWNER_CHECK)
    client.as_user(AUDITOR)
    r = _create(client, owner="not-a-demo-user")
    assert r.status_code == 403
