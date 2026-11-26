import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.db.base import Base
from src.db.models import Branch, LoanRecord
from src.db.repository import list_authorized_loans
from src.security.rbac import OrgLevel, Principal, UserRole

@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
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
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()

def test_branch_user_only_sees_assigned_branch(db):
    p = Principal("u1", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "BR001")
    assert [x.loan_id for x in list_authorized_loans(db, p)] == ["LN001"]

def test_regional_user_sees_only_region(db):
    p = Principal("u2", UserRole.REGIONAL_AUDITOR, OrgLevel.REGIONAL_OFFICE, "REG_WEST")
    assert {x.loan_id for x in list_authorized_loans(db, p)} == {"LN001", "LN002"}

def test_zonal_user_sees_only_zone(db):
    p = Principal("u3", UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "ZONE_NORTH")
    assert [x.loan_id for x in list_authorized_loans(db, p)] == ["LN003"]

def test_national_admin_sees_all_loans(db):
    p = Principal("u4", UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO")
    assert len(list_authorized_loans(db, p)) == 3

def test_limit_is_bounded(db):
    p = Principal("u1", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "BR001")
    with pytest.raises(ValueError):
        list_authorized_loans(db, p, limit=1000)
