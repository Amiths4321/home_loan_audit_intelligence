"""P0.1 full permission matrix: every protected API operation against every demo role.

Each row was reviewed against the role model (src/security/rbac.py, the findings and workflow
services). A role marked DENIED must receive 403 (or 401 anonymously); a role marked ALLOWED must
get past authorization (any status other than 401/403). Unknown ids are used, so nothing is written.
The admin row for POST /api/v1/workflow/tasks is 403 for a scope reason (unknown case), checked by message.
"""
import pytest
from fastapi.testclient import TestClient

ROLES = ["demo_admin", "demo_auditor", "demo_maker", "demo_checker", "demo_viewer"]
NEW_FINDING = {"audit_case_id": "NOPE-404", "rule_id": "R1", "description": "d", "severity": "High",
               "source_document_name": "a.pdf", "source_page": 1, "evidence": "e", "confidence": 0.9,
               "limitations": "l", "corrective_action": "c"}

# (method, path, body-or-None, denied roles)
MATRIX = [
    ("GET", "/api/v1/me", None, set()),
    ("GET", "/api/v1/loans", None, set()),
    ("GET", "/api/v1/loans/NOPE-404", None, set()),
    ("GET", "/api/v1/jobs/NOPE-404", None, set()),
    ("GET", "/api/v1/findings", None, set()),
    ("GET", "/api/v1/findings/NOPE-404", None, set()),
    ("GET", "/api/v1/findings/NOPE-404/history", None, set()),
    ("GET", "/api/v1/findings/NOPE-404/integrity", None, set()),
    ("GET", "/api/v1/workflow/tasks/queue", None, set()),
    ("POST", "/api/v1/loans/NOPE-404/documents", "FILE", {"demo_auditor", "demo_checker", "demo_viewer"}),
    ("POST", "/api/v1/findings", NEW_FINDING, {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/triage", {"decision": "ACCEPTED", "comment": "c"},
     {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/evidence", {"excerpt": "x"}, {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/supersede", {"reason": "r", "finding": NEW_FINDING},
     {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/responses", {"response": "x"},
     {"demo_auditor", "demo_checker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/resubmit", {"comment": "x"}, {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/findings/NOPE-404/review", {"decision": "CLOSE", "remarks": "x"},
     {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/workflow/tasks", {"audit_case_id": "NOPE-404", "stage": "x", "owner_id": "demo_maker"},
     {"demo_admin", "demo_auditor", "demo_maker", "demo_checker", "demo_viewer"}),
    ("POST", "/api/v1/workflow/tasks/NOPE-404/reassign", {"new_owner": "demo_checker", "reason": "x"},
     {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/workflow/tasks/NOPE-404/escalate", {"escalated_to": "demo_auditor", "reason": "x"},
     {"demo_maker", "demo_viewer"}),
    ("POST", "/api/v1/workflow/tasks/NOPE-404/close", None, {"demo_maker", "demo_viewer"}),
]


def _password(username):
    from pathlib import Path
    sheet = Path(__file__).resolve().parents[1] / "docs" / "demo" / "DEMO_CREDENTIALS.md"
    for line in sheet.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {username} |"):
            return line.split("|")[2].strip()
    pytest.skip(f"no demo password for {username}")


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
        tokens = {}
        for user in ROLES:
            r = c.post("/api/v1/auth/demo-login", json={"username": user, "password": _password(user)})
            assert r.status_code == 200, r.text
            tokens[user] = r.json()["access_token"]
        c.tokens = tokens
        yield c
    get_settings.cache_clear()
    mp.undo()


def _call(client, user, method, path, body):
    headers = {"Authorization": f"Bearer {client.tokens[user]}"}
    if body == "FILE":
        return client.post(path, headers=headers, files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")})
    if body is None:
        return client.request(method, path, headers=headers)
    return client.request(method, path, headers=headers, json=body)


CASES = [(m, p, b, user, user in denied) for m, p, b, denied in MATRIX for user in ROLES]


@pytest.mark.parametrize("method,path,body,user,denied", CASES,
                         ids=lambda v: v if isinstance(v, str) else str(v)[:20])
def test_matrix(client, method, path, body, user, denied):
    r = _call(client, user, method, path, body)
    assert r.status_code != 401, f"{user} {method} {path} was not authenticated"
    if denied:
        assert r.status_code == 403, f"{user} {method} {path} returned {r.status_code}, expected 403"
    else:
        assert r.status_code != 403, f"{user} {method} {path} returned 403 but should be allowed"


def test_admin_task_create_is_refused_only_by_scope_for_unknown_case(client):
    r = _call(client, "demo_admin", "POST", "/api/v1/workflow/tasks",
              {"audit_case_id": "NOPE-404", "stage": "x", "owner_id": "demo_maker"})
    assert r.status_code == 403
    assert "outside" in r.json()["detail"].lower()


def test_anonymous_callers_get_401_on_every_protected_operation(client):
    for method, path, body, _ in MATRIX:
        anon = client.request(method, path, json=body if isinstance(body, dict) else None) \
            if body != "FILE" else client.post(path, files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")})
        assert anon.status_code == 401, f"anonymous {method} {path} returned {anon.status_code}"
