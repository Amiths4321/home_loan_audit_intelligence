"""Findings HTTP API on the real migrated schema (scratch PostgreSQL, no Docker)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.api.main import app
from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security.rbac import UserRole
from tests.findings_support import World, make_engine, uid


@pytest.fixture(scope="module")
def engine(migrated_pg_url):
    e = make_engine(migrated_pg_url)
    yield e
    e.dispose()


@pytest.fixture(scope="module")
def world(engine):
    return World(engine)


@pytest.fixture
def api(engine, world):
    state = {"principal": None}

    def override_db():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_principal] = lambda: state["principal"]
    client = TestClient(app, raise_server_exceptions=False)

    def as_(role, unit, **kw):
        state["principal"] = world.principal(role, unit, **kw)
        return state["principal"]

    yield client, as_
    app.dependency_overrides.clear()


def body(world, **kw):
    base = {"audit_case_id": world.case_loan, "rule_id": "CALC-EMI-001", "description": f"EMI mismatch {uid()}",
            "severity": "High", "source_document_name": "agreement.pdf", "source_page": 3, "evidence": "EMI INR 60,000",
            "confidence": "0.800", "limitations": "reducing balance assumed", "corrective_action": "Obtain workings",
            "loan_record_id": world.loan1,
            "calculation": {"method": "EMI", "difference": "7930.605"}}
    base.update(kw)
    return base


def create(client, as_, world, **kw):
    as_(UserRole.AUDIT_CHECKER, world.b1)
    r = client.post("/api/v1/findings", json=body(world, **kw))
    assert r.status_code == 201, r.text
    return r.json()["finding_id"]


def test_create_get_and_money_serialisation(api, world):
    client, as_ = api
    as_(UserRole.AUDIT_CHECKER, world.b1)
    r = client.post("/api/v1/findings", json=body(world))
    assert r.status_code == 201
    data = r.json()
    assert data["financial_impact"] == "7930.61" and data["severity"] == "HIGH"
    assert data["review_status"] == "PENDING_HUMAN_REVIEW" and data["integrity_verified"] is True
    assert any(e["unrounded_difference"] == "7930.605" for e in data["evidence_items"])
    assert client.get(f"/api/v1/findings/{data['finding_id']}").json()["content_sha256"] == data["content_sha256"]
    assert client.get(f"/api/v1/findings/{data['finding_id']}/integrity").json()["verified"] is True


def test_branch_maker_cannot_create(api, world):
    client, as_ = api
    as_(UserRole.BRANCH_MAKER, world.b1)
    assert client.post("/api/v1/findings", json=body(world)).status_code == 403


@pytest.mark.parametrize("override", [{"severity": "Urgent"}, {"confidence": "1.5"}, {"source_page": 0},
                                      {"description": "x" * 6000}, {"evidence": ""}])
def test_bad_payloads_rejected(api, world, override):
    client, as_ = api
    as_(UserRole.AUDIT_CHECKER, world.b1)
    assert client.post("/api/v1/findings", json=body(world, **override)).status_code == 422


def test_injection_text_is_stored_verbatim_and_harmless(api, world):
    client, as_ = api
    payload = "'; DROP TABLE audit_findings; --"
    fid = create(client, as_, world, description=payload)
    assert client.get(f"/api/v1/findings/{fid}").json()["description"] == payload


def test_full_workflow_and_negative_paths_over_http(api, world):
    client, as_ = api
    fid = create(client, as_, world)
    as_(UserRole.BRANCH_MAKER, world.b1, user_id="maker-1")
    assert client.post(f"/api/v1/findings/{fid}/responses", json={"response": "x"}).status_code == 409   # unreviewed
    as_(UserRole.AUDIT_CHECKER, world.b1, user_id="checker-other")
    assert client.post(f"/api/v1/findings/{fid}/review", json={"decision": "CLOSE", "remarks": "x"}).status_code == 409
    assert client.post(f"/api/v1/findings/{fid}/triage", json={"decision": "ACCEPTED", "comment": "ok"}).status_code == 200
    assert client.post(f"/api/v1/findings/{fid}/triage", json={"decision": "REJECTED", "comment": "flip"}).status_code == 409
    as_(UserRole.AUDIT_CHECKER, world.b1, user_id="checker-other")
    assert client.post(f"/api/v1/findings/{fid}/responses", json={"response": "x"}).status_code == 403    # checker can't respond
    as_(UserRole.BRANCH_MAKER, world.b1, user_id="maker-1")
    r = client.post(f"/api/v1/findings/{fid}/responses", json={"response": "Fixed"})
    assert r.status_code == 201 and r.json()["status"] == "RESPONDED"
    assert client.post(f"/api/v1/findings/{fid}/review", json={"decision": "CLOSE", "remarks": "x"}).status_code == 403
    as_(UserRole.AUDIT_CHECKER, world.b1, user_id="checker-final")
    r = client.post(f"/api/v1/findings/{fid}/review", json={"decision": "CLOSE", "remarks": "verified"})
    assert r.status_code == 200 and r.json() == {"finding_id": fid, "status": "CLOSED", "decision": "CLOSE"}
    events = client.get(f"/api/v1/findings/{fid}/history").json()["events"]
    assert [e["action"] for e in events] == ["FINDING_CREATED", "FINDING_TRIAGE", "FINDING_RESPONSE", "FINDING_REVIEW"]
    assert events[-1]["details"]["previous_status"] == "RESPONDED" and events[-1]["details"]["new_status"] == "CLOSED"


def test_rejected_finding_cannot_be_answered_or_closed_over_http(api, world):
    client, as_ = api
    fid = create(client, as_, world)
    as_(UserRole.AUDIT_CHECKER, world.b1, user_id="reviewer-r")
    assert client.post(f"/api/v1/findings/{fid}/triage", json={"decision": "REJECTED", "comment": "no"}).status_code == 200
    assert client.post(f"/api/v1/findings/{fid}/review", json={"decision": "CLOSE", "remarks": "x"}).status_code == 409
    as_(UserRole.BRANCH_MAKER, world.b1)
    assert client.post(f"/api/v1/findings/{fid}/responses", json={"response": "x"}).status_code == 409


def test_cross_scope_and_loan_less_visibility(api, world):
    client, as_ = api
    fid = create(client, as_, world)
    for role, unit in ((UserRole.AUDIT_CHECKER, world.b2), (UserRole.REGIONAL_AUDITOR, world.r2),
                       (UserRole.ZONAL_AUDITOR, world.z2)):
        as_(role, unit)
        assert client.get(f"/api/v1/findings/{fid}").status_code == 404
        assert client.get(f"/api/v1/findings/{fid}/history").status_code == 404
        assert client.post(f"/api/v1/findings/{fid}/triage", json={"decision": "ACCEPTED", "comment": "x"}).status_code == 404
    for role, unit in ((UserRole.REGIONAL_AUDITOR, world.r1), (UserRole.ZONAL_AUDITOR, world.z1),
                       (UserRole.NATIONAL_ADMIN, "HO"), (UserRole.HERON_DEVELOPER, "HO")):
        as_(role, unit)
        assert client.get(f"/api/v1/findings/{fid}").status_code == 200

    as_(UserRole.AUDIT_CHECKER, world.b1)           # branch checker cannot file against a loan-less case
    assert client.post("/api/v1/findings", json=body(world, audit_case_id=world.case_noloan, loan_record_id=None)).status_code == 404
    as_(UserRole.NATIONAL_ADMIN, "HO")
    nl = client.post("/api/v1/findings", json=body(world, audit_case_id=world.case_noloan, loan_record_id=None))
    assert nl.status_code == 201, nl.text
    nid = nl.json()["finding_id"]
    for role, unit in ((UserRole.REGIONAL_AUDITOR, world.r1), (UserRole.ZONAL_AUDITOR, world.z1), (UserRole.AUDIT_CHECKER, world.b1)):
        as_(role, unit)
        assert client.get(f"/api/v1/findings/{nid}").status_code == 404
        assert nid not in {f["finding_id"] for f in client.get("/api/v1/findings").json()["findings"]}
    as_(UserRole.NATIONAL_ADMIN, "HO")
    assert client.get(f"/api/v1/findings/{nid}").status_code == 200
    as_(UserRole.BRANCH_MAKER, world.b1, username=world.maker_name)
    assert client.get(f"/api/v1/findings/{nid}").status_code == 200       # case owner


def test_locked_case_blocks_new_finding_with_409(api, world):
    client, as_ = api
    world.set_case_status(world.case_other, "Approved")
    as_(UserRole.AUDIT_CHECKER, world.b2)
    r = client.post("/api/v1/findings", json=body(world, audit_case_id=world.case_other, loan_record_id=world.loan2))
    assert r.status_code == 409
    world.set_case_status(world.case_other, "Draft")


def test_unknown_finding_is_404_and_errors_do_not_leak_sql(api, world):
    client, as_ = api
    as_(UserRole.NATIONAL_ADMIN, "HO")
    r = client.get("/api/v1/findings/NOPE")
    assert r.status_code == 404 and "SELECT" not in r.text.upper()
