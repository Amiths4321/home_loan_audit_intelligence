"""P0.2 end-to-end maker-checker over HTTP, on the isolated test database only.

Flow: auditor raises a finding -> triage asks for more evidence -> auditor adds evidence and resubmits
-> triage accepts -> maker responds -> checker returns -> maker responds -> checker closes.
Each step checks the wrong roles are refused, and the history shows every actor and decision.
"""
import os
import uuid

import pytest
from fastapi.testclient import TestClient

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


def _password(username):
    from pathlib import Path
    sheet = Path(__file__).resolve().parents[1] / "docs" / "demo" / "DEMO_CREDENTIALS.md"
    for line in sheet.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {username} |"):
            return line.split("|")[2].strip()
    pytest.skip(f"no demo password for {username}")


@pytest.fixture(scope="module")
def api():
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run the HTTP end-to-end test against the demo database.")
    mp = pytest.MonkeyPatch()
    mp.setenv("AUTH_MODE", "legacy")
    mp.setenv("ENVIRONMENT", "development")
    mp.setenv("APP_ENV", "development")
    mp.setenv("DATABASE_URL", TEST_URL)
    from config.settings import get_settings
    get_settings.cache_clear()
    from src.db import session as db_session
    db_session._build_engine.cache_clear()  # earlier tests may have cached another database's engine
    db_session.get_session_factory.cache_clear()
    from src.api.main import app
    with TestClient(app) as c:
        c.tokens = {}
        for user in ("demo_auditor", "demo_maker", "demo_checker", "demo_viewer"):
            r = c.post("/api/v1/auth/demo-login", json={"username": user, "password": _password(user)})
            assert r.status_code == 200, r.text
            c.tokens[user] = r.json()["access_token"]
        yield c
    get_settings.cache_clear()
    mp.undo()


def _as(api, user):
    return {"Authorization": f"Bearer {api.tokens[user]}"}


def _seed_case():
    """A case linked to a loan in branch B01 (zone Z1), so the auditor, maker and checker can all see it."""
    from sqlalchemy import create_engine, text
    case_id = f"E2E-{uuid.uuid4().hex[:8]}"
    loan_id = f"E2E-LN-{uuid.uuid4().hex[:8]}"
    eng = create_engine(TEST_URL)
    with eng.begin() as c:
        c.execute(text("INSERT INTO branches (branch_id, branch_name, state, region_id, zone_id, city, branch_type, "
                       "active_status, created_at) VALUES ('B01', 'E2E branch', 'KA', 'R1', 'Z1', '', '', 'ACTIVE', now()) "
                       "ON CONFLICT DO NOTHING"))
        c.execute(text("INSERT INTO loan_records (loan_id, branch_id, loan_status, source_payload, created_at, updated_at) "
                       "VALUES (:l, 'B01', 'OPEN', '{}', now(), now())"), {"l": loan_id})
        c.execute(text("INSERT INTO audit_cases (case_id, status, maker, assigned_to, loan_reference) "
                       "VALUES (:c, 'Draft', 'demo_maker', 'demo_checker', :l)"), {"c": case_id, "l": loan_id})
    eng.dispose()
    return case_id, loan_id


def _finding_body(case_id, loan_id):
    return {"audit_case_id": case_id, "loan_record_id": loan_id, "rule_id": "E2E-R1", "description": "Tenure differs between documents",
            "severity": "High", "source_document_name": "sanction.pdf", "source_page": 2,
            "evidence": "Tenure 240 months", "confidence": 0.9, "limitations": "Synthetic",
            "corrective_action": "Confirm tenure with the branch"}


def test_full_maker_checker_cycle_over_http(api):
    case_id, loan_id = _seed_case()
    auditor, maker, checker, viewer = "demo_auditor", "demo_maker", "demo_checker", "demo_viewer"

    r = api.post("/api/v1/findings", headers=_as(api, auditor), json=_finding_body(case_id, loan_id))
    assert r.status_code == 201, r.text
    fid = r.json()["finding_id"]
    assert r.json()["review_status"] == "PENDING_HUMAN_REVIEW"

    # Triage needs a reviewer who is not the creator: the maker and the creator are refused.
    assert api.post(f"/api/v1/findings/{fid}/triage", headers=_as(api, maker),
                    json={"decision": "ACCEPTED", "comment": "ok"}).status_code == 403
    assert api.post(f"/api/v1/findings/{fid}/triage", headers=_as(api, auditor),
                    json={"decision": "ACCEPTED", "comment": "self"}).status_code == 403

    r = api.post(f"/api/v1/findings/{fid}/triage", headers=_as(api, checker),
                 json={"decision": "NEEDS_MORE_EVIDENCE", "comment": "Attach the signed sanction page"})
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "NEEDS_MORE_EVIDENCE"

    # Only the creator may add evidence and resubmit.
    assert api.post(f"/api/v1/findings/{fid}/resubmit", headers=_as(api, maker),
                    json={"comment": "x"}).status_code == 403
    assert api.post(f"/api/v1/findings/{fid}/evidence", headers=_as(api, auditor),
                    json={"excerpt": "Signed page 2: tenure 240 months"}).status_code == 201
    r = api.post(f"/api/v1/findings/{fid}/resubmit", headers=_as(api, auditor),
                 json={"comment": "Evidence attached"})
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "PENDING_HUMAN_REVIEW"

    r = api.post(f"/api/v1/findings/{fid}/triage", headers=_as(api, checker),
                 json={"decision": "ACCEPTED", "comment": "Evidence sufficient"})
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "ACCEPTED"

    # Maker responds. A checker may not respond on the maker's behalf.
    assert api.post(f"/api/v1/findings/{fid}/responses", headers=_as(api, checker),
                    json={"response": "x"}).status_code == 403
    r = api.post(f"/api/v1/findings/{fid}/responses", headers=_as(api, maker),
                 json={"response": "Tenure confirmed at 240 months with the branch"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "RESPONDED"

    # Checker returns for correction. The maker cannot close or return.
    assert api.post(f"/api/v1/findings/{fid}/review", headers=_as(api, maker),
                    json={"decision": "CLOSE", "remarks": "x"}).status_code == 403
    r = api.post(f"/api/v1/findings/{fid}/review", headers=_as(api, checker),
                 json={"decision": "RETURN", "remarks": "Attach the branch confirmation letter"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RETURNED"

    r = api.post(f"/api/v1/findings/{fid}/responses", headers=_as(api, maker),
                 json={"response": "Branch confirmation letter attached"})
    assert r.status_code == 201, r.text
    r = api.post(f"/api/v1/findings/{fid}/review", headers=_as(api, checker),
                 json={"decision": "CLOSE", "remarks": "Confirmed"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"

    # Viewer cannot change anything in the cycle.
    assert api.post(f"/api/v1/findings/{fid}/review", headers=_as(api, viewer),
                    json={"decision": "CLOSE", "remarks": "x"}).status_code == 403

    history = api.get(f"/api/v1/findings/{fid}/history", headers=_as(api, auditor))
    assert history.status_code == 200, history.text
    events = history.json()["events"]
    actions = [e["action"] for e in events]
    print("HISTORY", actions)
    for expected in ("FINDING_TRIAGE", "FINDING_RESUBMITTED", "FINDING_RESPONSE"):
        assert any(expected in a for a in actions), (expected, actions)
    assert all(e["actor_id"] and e["created_at"] for e in events)
    assert {e["actor_id"] for e in events} >= {auditor, maker, checker}
