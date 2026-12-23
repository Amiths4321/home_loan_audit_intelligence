"""P0.2 live maker-checker workflow against the findings service.

Each test runs inside one database transaction that is ALWAYS rolled back, so the demo
records are not changed. Actors are built from the same principals the API uses.
"""
import pytest
from sqlalchemy import text

from src.db.session import get_session_factory
from src.findings import service as svc
from src.findings.access import actor_from_principal
from src.security.rbac import OrgLevel, Principal, UserRole

ADMIN = Principal(user_id="demo_admin", role=UserRole.NATIONAL_ADMIN, org_level=OrgLevel.HEAD_OFFICE,
                  org_unit_id="HO", username="demo_admin")
CHECKER = Principal(user_id="demo_checker", role=UserRole.AUDIT_CHECKER, org_level=OrgLevel.BRANCH,
                    org_unit_id="BR-SMOKE-01", username="demo_checker")
MAKER = Principal(user_id="demo_maker", role=UserRole.BRANCH_MAKER, org_level=OrgLevel.BRANCH,
                  org_unit_id="BR-SMOKE-01", username="demo_maker")


@pytest.fixture()
def session():
    s = get_session_factory()()
    _SESSION[0] = s
    try:
        yield s
    finally:
        s.rollback()  # never keep changes from these tests
        s.close()


def _case_id(session):
    """Create a branch, a loan and a Draft case inside this test's transaction (rolled back afterwards).
    The tests therefore need no pre-existing demo data and run on any migrated database."""
    import uuid
    suffix = uuid.uuid4().hex[:8]
    session.execute(text(
        "INSERT INTO branches (branch_id, branch_name, state, region_id, zone_id, city, branch_type, "
        "active_status, created_at) VALUES ('BR-SMOKE-01', 'Smoke branch', 'KA', 'R-SMOKE', 'Z-SMOKE', '', '', "
        "'ACTIVE', now()) ON CONFLICT DO NOTHING"))
    loan_id = f"MC-LN-{suffix}"
    session.execute(text(
        "INSERT INTO loan_records (loan_id, branch_id, loan_status, source_payload, created_at, updated_at) "
        "VALUES (:l, 'BR-SMOKE-01', 'OPEN', '{}', now(), now())"), {"l": loan_id})
    case_id = f"MC-{suffix}"
    session.execute(text(
        "INSERT INTO audit_cases (case_id, status, maker, assigned_to, loan_reference) "
        "VALUES (:c, 'Draft', 'demo_maker', 'demo_checker', :l)"), {"c": case_id, "l": loan_id})
    return case_id


_SESSION = [None]


def _loan_id(session):
    return session.execute(text("SELECT loan_id FROM loan_records WHERE branch_id = 'BR-SMOKE-01' "
                                "ORDER BY created_at DESC LIMIT 1")).scalar()


def _new(case_id):
    return svc.NewFinding(
        audit_case_id=case_id, rule_id="TEST-MC-001", description="Synthetic maker-checker test finding",
        severity="HIGH", source_document_name="synthetic.pdf", source_page=1,
        evidence="Synthetic evidence for the maker-checker test", confidence=0.9,
        limitations="Synthetic test record", corrective_action="None (test)",
        loan_reference=_loan_id(_SESSION[0]), loan_record_id=_loan_id(_SESSION[0]))


def _actor(p):
    return actor_from_principal(p)


def _created_finding(session, creator=ADMIN):
    result = svc.create_finding(session, _actor(creator), _new(_case_id(session)))
    return result.finding_id if hasattr(result, "finding_id") else result.finding.finding_id


def test_full_workflow_accept_respond_close_with_separation(session):
    fid = _created_finding(session)
    svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "Reviewed: evidence supports the finding")
    svc.respond(session, _actor(MAKER), fid, "Responded with evidence reference")
    f = svc.checker_decision(session, _actor(CHECKER), fid, "CLOSE", "Closed after checker review")
    assert f.status == "CLOSED"
    assert f.closure_status == "CLOSED"


def test_maker_cannot_triage_a_finding(session):
    fid = _created_finding(session)
    with pytest.raises(Exception) as exc:
        svc.triage(session, _actor(MAKER), fid, "ACCEPTED", "maker tries to accept")
    assert "denied" in type(exc.value).__name__.lower() or "permission" in str(exc.value).lower() \
        or "AccessDenied" in type(exc.value).__name__


def test_creator_cannot_triage_own_finding(session):
    fid = _created_finding(session, creator=CHECKER)
    with pytest.raises(Exception):
        svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "creator tries to accept own finding")


def test_last_responder_cannot_close_their_own_response(session):
    fid = _created_finding(session)
    svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "Reviewed")
    svc.respond(session, _actor(MAKER), fid, "Responded")
    with pytest.raises(Exception):
        svc.checker_decision(session, _actor(MAKER), fid, "CLOSE", "maker tries to close")


def test_creator_cannot_close_own_finding(session):
    fid = _created_finding(session, creator=CHECKER)
    svc.triage(session, _actor(ADMIN), fid, "ACCEPTED", "Reviewed by admin")
    svc.respond(session, _actor(MAKER), fid, "Responded")
    with pytest.raises(Exception):
        svc.checker_decision(session, _actor(CHECKER), fid, "CLOSE", "creator tries to close")


def test_creator_cannot_return_own_finding(session):
    # Gap found in P0.2: the creator may return a finding they created. Must be refused.
    fid = _created_finding(session, creator=CHECKER)
    svc.triage(session, _actor(ADMIN), fid, "ACCEPTED", "Reviewed by admin")
    svc.respond(session, _actor(MAKER), fid, "Responded")
    with pytest.raises(Exception):
        svc.checker_decision(session, _actor(CHECKER), fid, "RETURN", "creator tries to return own finding")


def test_rejected_finding_cannot_receive_a_branch_response(session):
    fid = _created_finding(session)
    f = svc.triage(session, _actor(CHECKER), fid, "REJECTED", "Rejected: evidence contradicts the finding")
    assert f.review_status == "REJECTED"
    with pytest.raises(Exception):
        svc.respond(session, _actor(MAKER), fid, "Trying to respond to a rejected finding")


def test_needs_more_evidence_then_creator_resubmits_then_accepted(session):
    fid = _created_finding(session)  # creator is ADMIN
    f = svc.triage(session, _actor(CHECKER), fid, "NEEDS_MORE_EVIDENCE", "Please add the salary slip")
    assert f.review_status == "NEEDS_MORE_EVIDENCE"
    svc.add_evidence(session, _actor(ADMIN), fid,
                     svc.EvidenceInput(excerpt="Salary slip (synthetic) added as evidence", page=1))
    f = svc.resubmit(session, _actor(ADMIN), fid, "Salary slip added as evidence")
    assert f.review_status == "PENDING_HUMAN_REVIEW"
    f = svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "Evidence now supports the finding")
    assert f.review_status == "ACCEPTED"


def test_only_the_creator_may_resubmit(session):
    fid = _created_finding(session)
    svc.triage(session, _actor(CHECKER), fid, "NEEDS_MORE_EVIDENCE", "Add evidence")
    with pytest.raises(Exception):
        svc.resubmit(session, _actor(CHECKER), fid, "checker tries to resubmit")


def test_checker_can_return_a_responded_finding_for_correction(session):
    fid = _created_finding(session)
    svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "Reviewed")
    svc.respond(session, _actor(MAKER), fid, "First response")
    f = svc.checker_decision(session, _actor(CHECKER), fid, "RETURN", "Response incomplete, please correct")
    assert f.status != "CLOSED"


def test_every_decision_writes_an_audit_event(session):
    fid = _created_finding(session)
    svc.triage(session, _actor(CHECKER), fid, "ACCEPTED", "Reviewed")
    svc.respond(session, _actor(MAKER), fid, "Responded")
    svc.checker_decision(session, _actor(CHECKER), fid, "CLOSE", "Closed")
    n = session.execute(text("SELECT count(*) FROM audit_events WHERE resource_id = :f"), {"f": fid}).scalar()
    assert n >= 3, f"expected at least 3 audit events for the finding, found {n}"
