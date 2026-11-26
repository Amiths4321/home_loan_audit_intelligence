from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.base import Base
from src.db.models import Branch, LoanRecord, AuditFinding
from src.security.rbac import Principal, OrgLevel, UserRole
from src.reporting.scoped_mis import fetch_authorized_findings, authorized_filter_values


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add_all([
        Branch(branch_id="B1", branch_name="Branch 1", state="S1", region_id="R1", zone_id="Z1"),
        Branch(branch_id="B2", branch_name="Branch 2", state="S1", region_id="R2", zone_id="Z1"),
        Branch(branch_id="B3", branch_name="Branch 3", state="S2", region_id="R3", zone_id="Z2"),
    ])
    session.flush()
    for idx, branch in enumerate(["B1", "B2", "B3"], start=1):
        loan_id = f"L{idx}"
        session.add(LoanRecord(loan_id=loan_id, branch_id=branch, loan_status="ACTIVE"))
        session.add(AuditFinding(
            finding_id=f"F{idx}", loan_id=loan_id, branch_id=branch,
            rule_id="PRE-001", outcome="FAIL", severity="HIGH",
            observation="synthetic", status="OPEN",
            created_at=datetime(2026, 1, idx, tzinfo=timezone.utc),
        ))
    session.commit()
    yield session
    session.close()
    engine.dispose()


def test_branch_scope_is_enforced_in_database_query(db):
    p = Principal("u1", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "B1")
    rows = fetch_authorized_findings(db, p)
    assert [r["branch_id"] for r in rows] == ["B1"]


def test_regional_scope_is_enforced(db):
    p = Principal("u2", UserRole.REGIONAL_AUDITOR, OrgLevel.REGIONAL_OFFICE, "R2")
    rows = fetch_authorized_findings(db, p)
    assert [r["branch_id"] for r in rows] == ["B2"]


def test_zonal_scope_is_enforced(db):
    p = Principal("u3", UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "Z1")
    rows = fetch_authorized_findings(db, p)
    assert {r["branch_id"] for r in rows} == {"B1", "B2"}


def test_national_scope(db):
    p = Principal("u4", UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO")
    rows = fetch_authorized_findings(db, p)
    assert len(rows) == 3


def test_filters_only_narrow_authorized_scope(db):
    p = Principal("u5", UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "Z1")
    rows = fetch_authorized_findings(db, p, branch_id="B3")
    assert rows == []


def test_date_and_status_filters(db):
    p = Principal("u6", UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO")
    rows = fetch_authorized_findings(
        db, p, created_from=datetime(2026, 1, 2).date(),
        created_to=datetime(2026, 1, 2).date(), status="OPEN"
    )
    assert [r["finding_id"] for r in rows] == ["F2"]


def test_authorized_filter_values_are_scoped(db):
    p = Principal("u7", UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "Z1")
    values = authorized_filter_values(db, p)
    assert values["branches"] == ["B1", "B2"]
    assert values["zones"] == ["Z1"]


def test_unauthorized_role_fails_closed(db):
    # Role/org level combination itself is invalid at Principal construction.
    with pytest.raises(ValueError):
        Principal("u8", UserRole.BRANCH_MAKER, OrgLevel.ZONAL_OFFICE, "Z1")


def test_bad_date_range_rejected(db):
    p = Principal("u9", UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO")
    with pytest.raises(ValueError):
        fetch_authorized_findings(
            db, p, created_from=datetime(2026, 2, 1).date(),
            created_to=datetime(2026, 1, 1).date()
        )
