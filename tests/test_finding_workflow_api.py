from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.api.main import app
from src.db.base import Base
from src.db.models import AuditEvent, AuditFinding, Branch, LoanRecord
from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security.rbac import OrgLevel, Principal, UserRole


def test_review_history_records_real_previous_status():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add(Branch(
        branch_id="BR-TST", branch_name="Test Branch", state="Test",
        region_id="REG-TST", zone_id="ZONE-TST",
    ))
    session.flush()
    session.add(LoanRecord(
        loan_id="LN-TST", branch_id="BR-TST", loan_status="SANCTIONED",
    ))
    session.flush()
    session.add(AuditFinding(
        finding_id="FD-TST", loan_id="LN-TST", branch_id="BR-TST",
        rule_id="RULE-TST", outcome="EXCEPTION", severity="MEDIUM",
        observation="Synthetic test finding", status="OPEN",
    ))
    session.commit()

    principal = Principal("maker-test", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "BR-TST")

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_principal] = lambda: principal
    try:
        client = TestClient(app)
        maker_response = client.post(
            "/api/v1/findings/FD-TST/responses",
            json={"response": "Synthetic response for automated test"},
        )
        assert maker_response.status_code == 201

        principal = Principal(
            "checker-test", UserRole.AUDIT_CHECKER, OrgLevel.BRANCH, "BR-TST"
        )
        checker_response = client.post(
            "/api/v1/findings/FD-TST/review",
            json={"decision": "CLOSE", "remarks": "Synthetic checker review"},
        )
        assert checker_response.status_code == 200

        event = session.scalar(select(AuditEvent).where(
            AuditEvent.action == "FINDING_REVIEW",
            AuditEvent.resource_id == "FD-TST",
        ))
        assert event is not None
        assert event.details["previous_status"] == "RESPONDED"
        assert event.details["new_status"] == "CLOSED"
    finally:
        app.dependency_overrides.clear()
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
