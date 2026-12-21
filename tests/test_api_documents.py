
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.storage.backend import (
    get_storage_backend,
    reset_storage_backend_for_tests,
)
from src.api.main import app
from src.db.base import Base
from src.db.models import (
    AuditEvent,
    BackgroundJob,
    Branch,
    JobOutbox,
    LoanDocument,
    LoanRecord,
)
from src.db.session import get_db

from src.security.rbac import OrgLevel, Principal, UserRole


@pytest.fixture
def api_db(tmp_path, monkeypatch, pg_engine):
    import src.api.main as api_main

    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path / "vault"))
    reset_storage_backend_for_tests()

    monkeypatch.setattr(api_main.settings, "max_upload_bytes", 1024)

    engine = pg_engine

    Base.metadata.create_all(engine)
    session = Session(engine)

    session.add_all([
        Branch(
            branch_id="BR001",
            branch_name="Mumbai",
            state="Maharashtra",
            region_id="REG_WEST",
            zone_id="ZONE_WEST",
        ),
        Branch(
            branch_id="BR002",
            branch_name="Delhi",
            state="Delhi",
            region_id="REG_NORTH",
            zone_id="ZONE_NORTH",
        ),
    ])
    session.flush()

    session.add_all([
        LoanRecord(
            loan_id="LN001",
            branch_id="BR001",
            loan_status="SANCTIONED",
        ),
        LoanRecord(
            loan_id="LN002",
            branch_id="BR002",
            loan_status="DISBURSED",
        ),
    ])
    session.commit()

    previous_overrides = app.dependency_overrides.copy()

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        yield session
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)

        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
        reset_storage_backend_for_tests()


def headers(keycloak_test_identity, role=UserRole.BRANCH_MAKER,
            level=OrgLevel.BRANCH, unit="BR001"):
    token = keycloak_test_identity(
        role=role.value,
        org_level=level.value,
        org_unit_id=unit,
    )
    return {"Authorization": f"Bearer {token}"}


def test_valid_pdf_is_quarantined_and_hashed(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN001/documents",
            headers=headers(keycloak_test_identity),
            files={
                "file": (
                    "sanction.pdf",
                    b"%PDF-1.7 synthetic-test",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 201, response.text

    body = response.json()
    assert body["status"] == "QUARANTINED"
    assert body["branch_id"] == "BR001"
    assert body["job_id"]
    assert body["job_status"] == "QUEUED"

    record = api_db.get(LoanDocument, body["document_id"])
    assert record is not None
    assert record.sha256 == body["sha256"]

    storage = get_storage_backend()
    assert storage.exists(record.storage_key)

    job = api_db.get(BackgroundJob, body["job_id"])
    assert job is not None
    assert job.document_id == body["document_id"]
    assert job.status == "QUEUED"

    outbox = api_db.scalars(
        select(JobOutbox).where(JobOutbox.job_id == body["job_id"])
    ).first()

    assert outbox is not None
    assert outbox.event_type == "DOCUMENT_OCR_REQUESTED"


def test_upload_to_other_branch_loan_is_hidden(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN002/documents",
            headers=headers(keycloak_test_identity),
            files={
                "file": (
                    "proof.pdf",
                    b"%PDF-1.4 sample",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 404
    assert api_db.scalars(select(LoanDocument)).all() == []
    assert api_db.scalars(select(BackgroundJob)).all() == []


def test_role_without_upload_permission_is_denied(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN001/documents",
            headers=headers(keycloak_test_identity,
                UserRole.AUDIT_CHECKER,
                OrgLevel.BRANCH,
                "BR001",
            ),
            files={
                "file": (
                    "proof.pdf",
                    b"%PDF-1.4 sample",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 403
    assert api_db.scalars(select(LoanDocument)).all() == []
    assert api_db.scalars(select(BackgroundJob)).all() == []


def test_extension_and_content_must_match(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN001/documents",
            headers=headers(keycloak_test_identity),
            files={
                "file": (
                    "fake.pdf",
                    b"not-a-pdf",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 415
    assert api_db.scalars(select(LoanDocument)).all() == []


def test_unsupported_extension_rejected(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN001/documents",
            headers=headers(keycloak_test_identity),
            files={
                "file": (
                    "payload.exe",
                    b"MZ-not-allowed",
                    "application/octet-stream",
                )
            },
        )

    assert response.status_code == 415


def test_upload_size_limit_enforced(api_db, keycloak_test_identity):
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/loans/LN001/documents",
            headers=headers(keycloak_test_identity),
            files={
                "file": (
                    "large.pdf",
                    b"%PDF-" + b"x" * 1100,
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 413
    assert api_db.scalars(select(LoanDocument)).all() == []

def test_job_status_from_other_branch_is_hidden(api_db, keycloak_test_identity):
    from src.db.models import BackgroundJob, LoanDocument
    document = LoanDocument(
        document_id="DOC_OTHER_BRANCH",
        loan_id="LN002",
        branch_id="BR002",
        filename="other-branch.pdf",
        storage_key="test/other-branch.pdf",
        sha256="a" * 64,
        size_bytes=100,
        uploaded_by="test-user",
    )
    job = BackgroundJob(
        job_id="JOB_OTHER_BRANCH",
        document_id="DOC_OTHER_BRANCH",
        job_type="DOCUMENT_OCR",
        status="QUEUED",
        attempt_count=0,
    )
    api_db.add(document)
    api_db.flush()
    api_db.add(job)
    api_db.commit()

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/jobs/JOB_OTHER_BRANCH",
            headers=headers(keycloak_test_identity),
        )

    assert response.status_code == 404
