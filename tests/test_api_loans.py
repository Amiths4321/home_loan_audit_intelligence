import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.api.main import app
from src.db.base import Base
from src.db.models import AuditEvent, Branch, LoanRecord
from src.db.session import get_db
from src.security.rbac import OrgLevel, UserRole


@pytest.fixture
def api_db(pg_engine):
    engine = pg_engine
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add_all([
        Branch(branch_id="BR001", branch_name="Mumbai", state="Maharashtra",
               region_id="REG_WEST", zone_id="ZONE_WEST"),
        Branch(branch_id="BR002", branch_name="Pune", state="Maharashtra",
               region_id="REG_WEST", zone_id="ZONE_WEST"),
        Branch(branch_id="BR003", branch_name="Delhi", state="Delhi",
               region_id="REG_NORTH", zone_id="ZONE_NORTH"),
    ])
    session.flush()
    session.add_all([
        LoanRecord(loan_id="LN001", branch_id="BR001", loan_status="SANCTIONED"),
        LoanRecord(loan_id="LN002", branch_id="BR002", loan_status="DISBURSED"),
        LoanRecord(loan_id="LN003", branch_id="BR003", loan_status="DISBURSED"),
    ])
    session.commit()

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    yield session
    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def auth_headers(
    keycloak_test_identity,
    role=UserRole.BRANCH_MAKER,
    level=OrgLevel.BRANCH,
    unit="BR001",
):
    token = keycloak_test_identity(
        role=role.value,
        org_level=level.value,
        org_unit_id=unit,
    )
    return {"Authorization": f"Bearer {token}"}


def test_loan_list_is_branch_scoped(api_db, keycloak_test_identity):
    client = TestClient(app)
    response = client.get("/api/v1/loans", headers=auth_headers(keycloak_test_identity))
    assert response.status_code == 200
    assert [x["loan_id"] for x in response.json()["items"]] == ["LN001"]


def test_single_loan_outside_scope_returns_404(api_db, keycloak_test_identity):
    client = TestClient(app)
    response = client.get("/api/v1/loans/LN003", headers=auth_headers(keycloak_test_identity))
    assert response.status_code == 404
    events = api_db.scalars(select(AuditEvent).where(AuditEvent.action == "LOAN_READ")).all()
    assert events[-1].outcome == "DENIED"


def test_regional_api_scope(api_db, keycloak_test_identity):
    client = TestClient(app)
    headers = auth_headers(
        keycloak_test_identity,
        UserRole.REGIONAL_AUDITOR, OrgLevel.REGIONAL_OFFICE, "REG_WEST"
    )
    response = client.get("/api/v1/loans", headers=headers)
    assert response.status_code == 200
    assert {x["loan_id"] for x in response.json()["items"]} == {"LN001", "LN002"}


def test_zonal_api_scope(api_db, keycloak_test_identity):
    client = TestClient(app)
    headers = auth_headers(
        keycloak_test_identity,
        UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "ZONE_NORTH"
    )
    response = client.get("/api/v1/loans", headers=headers)
    assert response.status_code == 200
    assert [x["loan_id"] for x in response.json()["items"]] == ["LN003"]


def test_missing_token_denied(api_db, keycloak_test_identity):
    client = TestClient(app)
    response = client.get("/api/v1/loans")
    assert response.status_code == 401


def test_pagination_validation(api_db, keycloak_test_identity):
    client = TestClient(app)
    response = client.get("/api/v1/loans?limit=9999", headers=auth_headers(keycloak_test_identity))
    assert response.status_code == 422
