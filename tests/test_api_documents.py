import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.api.main import app
from src.db.base import Base
from src.db.models import AuditEvent, Branch, LoanDocument, LoanRecord
from src.db.session import get_db
from src.security.auth import create_access_token
from src.security.rbac import OrgLevel, Principal, UserRole


@pytest.fixture
def api_db(tmp_path, monkeypatch):
    import src.api.main as api_main
    monkeypatch.setattr(api_main.settings, "document_storage_path", tmp_path / "vault")
    monkeypatch.setattr(api_main.settings, "max_upload_bytes", 1024)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add_all([
        Branch(branch_id="BR001", branch_name="Mumbai", state="Maharashtra",
               region_id="REG_WEST", zone_id="ZONE_WEST"),
        Branch(branch_id="BR002", branch_name="Delhi", state="Delhi",
               region_id="REG_NORTH", zone_id="ZONE_NORTH"),
    ])
    session.flush()
    session.add_all([
        LoanRecord(loan_id="LN001", branch_id="BR001", loan_status="SANCTIONED"),
        LoanRecord(loan_id="LN002", branch_id="BR002", loan_status="DISBURSED"),
    ])
    session.commit()

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    yield session
    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def headers(role=UserRole.BRANCH_MAKER, level=OrgLevel.BRANCH, unit="BR001"):
    p = Principal("doc-test-user", role, level, unit)
    return {"Authorization": f"Bearer {create_access_token(p)}"}


def test_valid_pdf_is_quarantined_and_hashed(api_db, tmp_path):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN001/documents",
        headers=headers(),
        files={"file": ("sanction.pdf", b"%PDF-1.7 synthetic-test", "application/pdf")},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "QUARANTINED"
    assert body["branch_id"] == "BR001"
    record = api_db.get(LoanDocument, body["document_id"])
    assert record is not None
    assert record.sha256 == body["sha256"]
    assert (tmp_path / "vault" / record.storage_key).exists()


def test_upload_to_other_branch_loan_is_hidden(api_db):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN002/documents",
        headers=headers(),
        files={"file": ("proof.pdf", b"%PDF-1.4 sample", "application/pdf")},
    )
    assert response.status_code == 404
    assert api_db.scalars(select(LoanDocument)).all() == []


def test_role_without_upload_permission_is_denied(api_db):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN001/documents",
        headers=headers(UserRole.AUDIT_CHECKER, OrgLevel.BRANCH, "BR001"),
        files={"file": ("proof.pdf", b"%PDF-1.4 sample", "application/pdf")},
    )
    assert response.status_code == 403
    assert api_db.scalars(select(LoanDocument)).all() == []


def test_extension_and_content_must_match(api_db):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN001/documents",
        headers=headers(),
        files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert response.status_code == 415
    assert api_db.scalars(select(LoanDocument)).all() == []


def test_unsupported_extension_rejected(api_db):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN001/documents",
        headers=headers(),
        files={"file": ("payload.exe", b"MZ-not-allowed", "application/octet-stream")},
    )
    assert response.status_code == 415


def test_upload_size_limit_enforced(api_db):
    client = TestClient(app)
    response = client.post(
        "/api/v1/loans/LN001/documents",
        headers=headers(),
        files={"file": ("large.pdf", b"%PDF-" + b"x" * 1100, "application/pdf")},
    )
    assert response.status_code == 413
    assert api_db.scalars(select(LoanDocument)).all() == []
