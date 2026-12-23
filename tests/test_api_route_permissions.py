"""P0.1 route permission matrix: positive and negative tests per demo role.

Runs the real API in development legacy-token mode with the local demo users.
Write attempts use ids that do not exist, so refusals are decided before any change is made
and no demo case data is written.
"""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    mp = pytest.MonkeyPatch()
    mp.setenv("AUTH_MODE", "legacy")
    mp.setenv("ENVIRONMENT", "development")
    mp.setenv("APP_ENV", "development")
    from config.settings import get_settings
    get_settings.cache_clear()
    from src.api.main import app
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
    mp.undo()


def _password(username):
    from pathlib import Path
    sheet = Path(__file__).resolve().parents[1] / "docs" / "demo" / "DEMO_CREDENTIALS.md"
    for line in sheet.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {username} |"):
            return line.split("|")[2].strip()
    pytest.skip(f"no demo password for {username}")


_TOKENS = {}


def _auth(client, username):
    if username not in _TOKENS:
        r = client.post("/api/v1/auth/demo-login", json={"username": username, "password": _password(username)})
        assert r.status_code == 200, r.text
        _TOKENS[username] = r.json()["access_token"]
    return {"Authorization": f"Bearer {_TOKENS[username]}"}


# ---- authentication required on every protected route ---------------------

PROTECTED = [
    ("GET", "/api/v1/me", None),
    ("GET", "/api/v1/loans", None),
    ("GET", "/api/v1/loans/L-404", None),
    ("GET", "/api/v1/jobs/J-404", None),
    ("GET", "/api/v1/findings", None),
    ("GET", "/api/v1/findings/F-404", None),
    ("GET", "/api/v1/findings/F-404/history", None),
    ("GET", "/api/v1/findings/F-404/integrity", None),
    ("POST", "/api/v1/findings", {}),
    ("POST", "/api/v1/findings/F-404/review", {"decision": "CLOSE", "remarks": "x"}),
    ("POST", "/api/v1/findings/F-404/responses", {}),
    ("POST", "/api/v1/findings/F-404/triage", {}),
    ("POST", "/api/v1/findings/F-404/resubmit", {}),
    ("POST", "/api/v1/findings/F-404/evidence", {}),
    ("POST", "/api/v1/findings/F-404/supersede", {}),
    ("POST", "/api/v1/loans/L-404/documents", None),
    ("GET", "/api/v1/workflow/tasks/queue", None),
    ("POST", "/api/v1/workflow/tasks", {}),
    ("POST", "/api/v1/workflow/tasks/T-404/reassign", {"new_owner": "x", "reason": "r"}),
    ("POST", "/api/v1/workflow/tasks/T-404/escalate", {"escalated_to": "x", "reason": "r"}),
    ("POST", "/api/v1/workflow/tasks/T-404/close", None),
]


@pytest.mark.parametrize("method,path,body", PROTECTED)
def test_protected_route_refuses_anonymous_callers(client, method, path, body):
    r = client.request(method, path, json=body) if body is not None else client.request(method, path)
    assert r.status_code == 401, f"{method} {path} returned {r.status_code}"


@pytest.mark.parametrize("method,path,body", PROTECTED)
def test_protected_route_refuses_forged_token(client, method, path, body):
    headers = {"Authorization": "Bearer forged.token.value"}
    r = client.request(method, path, json=body, headers=headers) if body is not None else client.request(method, path, headers=headers)
    assert r.status_code == 401, f"{method} {path} returned {r.status_code}"


# ---- Viewer: read-only ----------------------------------------------------

def test_viewer_can_read_identity_and_loans(client):
    assert client.get("/api/v1/me", headers=_auth(client, "demo_viewer")).status_code == 200
    assert client.get("/api/v1/loans", headers=_auth(client, "demo_viewer")).status_code == 200


def test_viewer_cannot_upload_documents(client):
    r = client.post("/api/v1/loans/L-404/documents", headers=_auth(client, "demo_viewer"),
                    files={"file": ("x.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 403, r.text


def test_viewer_cannot_create_findings(client):
    r = client.post("/api/v1/findings", headers=_auth(client, "demo_viewer"), json={})
    assert r.status_code in (403, 422), r.text
    assert r.status_code != 201


def test_viewer_cannot_decide_findings(client):
    r = client.post("/api/v1/findings/F-404/review", headers=_auth(client, "demo_viewer"),
                    json={"decision": "CLOSE", "remarks": "x"})
    assert r.status_code == 403, r.text


def test_viewer_cannot_respond_to_findings(client):
    r = client.post("/api/v1/findings/F-404/responses", headers=_auth(client, "demo_viewer"), json={})
    assert r.status_code in (403, 422), r.text
    assert r.status_code != 201


# ---- Maker -----------------------------------------------------------------

def test_maker_cannot_decide_findings(client):
    r = client.post("/api/v1/findings/F-404/review", headers=_auth(client, "demo_maker"),
                    json={"decision": "CLOSE", "remarks": "x"})
    assert r.status_code == 403, r.text


def test_maker_can_upload_permission_is_granted(client):
    # Permission passes for a maker: the request then fails on the unknown loan, not on permission.
    r = client.post("/api/v1/loans/L-404/documents", headers=_auth(client, "demo_maker"),
                    files={"file": ("x.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code != 403, r.text


# ---- Checker ---------------------------------------------------------------

def test_checker_passes_review_permission(client):
    r = client.post("/api/v1/findings/F-404/review", headers=_auth(client, "demo_checker"),
                    json={"decision": "CLOSE", "remarks": "x"})
    assert r.status_code == 404, r.text


def test_checker_cannot_upload_documents(client):
    r = client.post("/api/v1/loans/L-404/documents", headers=_auth(client, "demo_checker"),
                    files={"file": ("x.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 403, r.text


# ---- Admin -----------------------------------------------------------------

def test_admin_identity_and_review_permission(client):
    assert client.get("/api/v1/me", headers=_auth(client, "demo_admin")).json()["role"] == "NATIONAL_ADMIN"
    r = client.post("/api/v1/findings/F-404/review", headers=_auth(client, "demo_admin"),
                    json={"decision": "CLOSE", "remarks": "x"})
    assert r.status_code == 404, r.text


# ---- Workflow tasks (Stage 3) ---------------------------------------------

def test_viewer_reads_own_queue_but_cannot_change_tasks(client):
    h = _auth(client, "demo_viewer")
    assert client.get("/api/v1/workflow/tasks/queue", headers=h).status_code == 200
    assert client.post("/api/v1/workflow/tasks/T-404/close", headers=h).status_code == 403
    assert client.post("/api/v1/workflow/tasks/T-404/escalate", headers=h,
                       json={"escalated_to": "x", "reason": "r"}).status_code == 403


def test_maker_cannot_change_tasks(client):
    h = _auth(client, "demo_maker")
    assert client.post("/api/v1/workflow/tasks/T-404/reassign", headers=h,
                       json={"new_owner": "x", "reason": "r"}).status_code == 403
    assert client.post("/api/v1/workflow/tasks/T-404/close", headers=h).status_code == 403


def test_checker_passes_task_permission_and_unknown_task_is_404(client):
    h = _auth(client, "demo_checker")
    assert client.post("/api/v1/workflow/tasks/T-404/close", headers=h).status_code == 404
    assert client.post("/api/v1/workflow/tasks/T-404/escalate", headers=h,
                       json={"escalated_to": "x", "reason": "r"}).status_code == 404


def test_maker_cannot_read_another_owners_queue(client):
    r = client.get("/api/v1/workflow/tasks/queue", params={"owner_id": "demo_checker"},
                   headers=_auth(client, "demo_maker"))
    assert r.status_code == 403
