"""Findings service against the REAL migrated schema (triggers, constraints, FKs).

Runs on a throwaway local PostgreSQL database; no Docker.
"""
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from src.db.models import AuditEvent, AuditFinding, FindingEvidence
from src.findings import integrity, service as svc
from src.findings.access import system_actor
from src.findings.errors import (
    AccessDenied, CaseLocked, FindingNotFound, IntegrityFailure, InvalidTransition, ValidationFailure,
)
from src.security.rbac import UserRole
from tests.findings_support import World, make_engine, new_finding, uid


@pytest.fixture(scope="module")
def engine(migrated_pg_url):
    e = make_engine(migrated_pg_url)
    yield e
    e.dispose()


@pytest.fixture(scope="module")
def world(engine):
    return World(engine)


@pytest.fixture
def db(engine):
    s = Session(engine)
    yield s
    s.rollback()
    s.close()


@pytest.fixture
def people(world):
    return {
        "sw": system_actor(),
        "checker1": world.actor(UserRole.AUDIT_CHECKER, world.b1),
        "checker2": world.actor(UserRole.AUDIT_CHECKER, world.b1),
        "maker": world.actor(UserRole.BRANCH_MAKER, world.b1, username=world.maker_name),
        "maker2": world.actor(UserRole.BRANCH_MAKER, world.b1),
        "zonal": world.actor(UserRole.ZONAL_AUDITOR, world.z1),
        "zonal_other": world.actor(UserRole.ZONAL_AUDITOR, world.z2),
        "regional": world.actor(UserRole.REGIONAL_AUDITOR, world.r1),
        "regional_other": world.actor(UserRole.REGIONAL_AUDITOR, world.r2),
        "checker_b2": world.actor(UserRole.AUDIT_CHECKER, world.b2),
        "admin": world.actor(UserRole.NATIONAL_ADMIN, "HO"),
        "dev": world.actor(UserRole.HERON_DEVELOPER, "HO"),
    }


def create(db, world, actor, **kw):
    result = svc.create_finding(db, actor, new_finding(world, **kw))
    svc.commit(db)
    return result.finding.finding_id


def accepted(db, world, p, **kw):
    fid = create(db, world, p["sw"], **kw)
    svc.triage(db, p["checker1"], fid, "ACCEPTED", "confirmed with workings")
    svc.commit(db)
    return fid


def events(db, fid):
    return [(e.action, e.details.get("lifecycle_version")) for e in svc.history(db, system_actor_admin(db), fid)]


def system_actor_admin(db):
    from src.findings.access import actor_from_principal
    from src.security.rbac import OrgLevel, Principal
    return actor_from_principal(Principal("auditor-admin", UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO"))


# ------------------------------------------------------------------ creation
def test_created_finding_starts_unreviewed_open_hashed_with_evidence_and_event(db, world, people):
    fid = create(db, world, people["sw"], calculation=svc.CalculationEvidence(
        method="reducing-balance EMI", difference=Decimal("7930.605"), extracted=Decimal("60000"),
        calculated=Decimal("52069.395"), tolerance=Decimal("1.00")))
    f = svc.get_finding(db, people["admin"], fid)
    row = f.finding
    assert (row.review_status, row.status, row.closure_status, row.lifecycle_version) == (
        "PENDING_HUMAN_REVIEW", "OPEN", "OPEN", 0)
    assert row.severity == "HIGH" and row.created_by_type == "SOFTWARE" and row.created_by_id == "system:rule-engine"
    assert f.integrity_verified and integrity.finding_is_intact(row)
    assert row.financial_impact == Decimal("7930.61")                 # ROUND_HALF_UP to paise
    kinds = {e.kind: e for e in f.evidence}
    assert set(kinds) == {"EXTRACTION", "CALCULATION"}
    calc = kinds["CALCULATION"]
    assert calc.unrounded_difference == Decimal("7930.605")           # unrounded figure preserved verbatim
    assert (calc.rounding_mode, calc.rounding_scale, calc.calculation_method) == ("ROUND_HALF_UP", 2, "reducing-balance EMI")
    assert events(db, fid) == [("FINDING_CREATED", 0)]


@pytest.mark.parametrize("difference,expected", [("0.005", "0.01"), ("-0.005", "0.01"), ("0.004", "0.00"),
                                                  ("100", "100.00"), ("2.675", "2.68")])
def test_financial_impact_uses_half_up_on_the_absolute_difference(db, world, people, difference, expected):
    fid = create(db, world, people["sw"], calculation=svc.CalculationEvidence(method="m", difference=Decimal(difference)))
    assert svc.get_finding(db, people["admin"], fid).finding.financial_impact == Decimal(expected)


def test_create_requires_create_finding_permission(db, world, people):
    with pytest.raises(AccessDenied):
        svc.create_finding(db, people["maker"], new_finding(world))
    db.rollback()
    assert svc.create_finding(db, people["checker1"], new_finding(world)).created        # allowed role
    db.rollback()


def test_recreating_identical_content_is_idempotent_and_conflicting_content_is_refused(db, world, people):
    nf = new_finding(world)
    first = svc.create_finding(db, people["sw"], nf); svc.commit(db)
    again = svc.create_finding(db, people["sw"], nf); svc.commit(db)
    assert first.created and not again.created and first.finding.finding_id == again.finding.finding_id
    with pytest.raises(ValidationFailure):
        svc.create_finding(db, people["sw"], new_finding(world, description=nf.description, evidence="different evidence"))
    db.rollback()


@pytest.mark.parametrize("override,message", [
    ({"severity": "Urgent"}, "severity"), ({"confidence": "1.5"}, "confidence"), ({"confidence": "0.8123"}, "confidence"),
    ({"source_page": 0}, "source_page"), ({"evidence": "  "}, "evidence"), ({"rule_id": ""}, "rule_id"),
])
def test_invalid_input_is_rejected_before_the_database(db, world, people, override, message):
    with pytest.raises(ValidationFailure, match=message):
        svc.create_finding(db, people["sw"], new_finding(world, **override))
    db.rollback()


def test_loan_record_must_belong_to_the_same_case(db, world, people):
    with pytest.raises(ValidationFailure, match="does not belong"):
        svc.create_finding(db, people["sw"], new_finding(world, loan_record_id=world.loan2))
    db.rollback()


def test_new_findings_are_blocked_on_a_locked_case_but_existing_ones_stay_workable(db, world, people):
    fid = accepted(db, world, people)
    for status in ("Approved", "Under Review", "Submitted for Checker"):
        world.set_case_status(world.case_loan, status)
        with pytest.raises(CaseLocked):
            svc.create_finding(db, people["sw"], new_finding(world))
        db.rollback()
        svc.respond(db, people["maker"], fid, f"response while {status}")      # lifecycle continues
        svc.commit(db)
        svc.checker_decision(db, people["checker1"], fid, "RETURN", "again"); svc.commit(db)
    world.set_case_status(world.case_loan, "Draft")
    assert svc.create_finding(db, people["sw"], new_finding(world)).created
    db.rollback()


# ------------------------------------------------------------------ workflow happy path
def test_full_lifecycle_with_contiguous_audit_history(db, world, people):
    fid = accepted(db, world, people)
    svc.respond(db, people["maker"], fid, "Corrected the schedule"); svc.commit(db)
    assert svc.get_finding(db, people["checker1"], fid).finding.status == "RESPONDED"   # responding never closes
    svc.checker_decision(db, people["checker1"], fid, "RETURN", "Attach the revised schedule"); svc.commit(db)
    svc.respond(db, people["maker"], fid, "Revised schedule attached"); svc.commit(db)
    closed = svc.checker_decision(db, people["checker2"], fid, "CLOSE", "Evidence verified"); svc.commit(db)
    assert (closed.status, closed.closure_status, closed.closed_by_id) == ("CLOSED", "CLOSED", people["checker2"].user_id)
    assert [v for _, v in events(db, fid)] == [0, 1, 2, 3, 4, 5]
    assert [a for a, _ in events(db, fid)] == ["FINDING_CREATED", "FINDING_TRIAGE", "FINDING_RESPONSE",
                                               "FINDING_REVIEW", "FINDING_RESPONSE", "FINDING_REVIEW"]
    reopened = svc.checker_decision(db, people["checker2"], fid, "REOPEN", "New evidence"); svc.commit(db)
    assert (reopened.status, reopened.closure_status, reopened.closed_by_id) == ("OPEN", "OPEN", None)
    assert len(events(db, fid)) == 7                                     # nothing deleted or rewritten


# ------------------------------------------------------------------ required negative cases
def test_rejected_finding_cannot_receive_a_branch_response(db, world, people):
    fid = create(db, world, people["sw"])
    svc.triage(db, people["checker1"], fid, "REJECTED", "not a real discrepancy"); svc.commit(db)
    before = len(events(db, fid))
    with pytest.raises(InvalidTransition):
        svc.respond(db, people["maker"], fid, "responding anyway")
    db.rollback()
    row = svc.get_finding(db, people["admin"], fid).finding
    assert row.status == "OPEN" and len(events(db, fid)) == before     # unchanged, no event


def test_rejected_finding_cannot_be_closed(db, world, people):
    fid = create(db, world, people["sw"])
    svc.triage(db, people["checker1"], fid, "REJECTED", "not a real discrepancy"); svc.commit(db)
    with pytest.raises(InvalidTransition):
        svc.checker_decision(db, people["checker2"], fid, "CLOSE", "closing")
    db.rollback()


def test_finding_awaiting_review_cannot_be_closed_or_answered(db, world, people):
    fid = create(db, world, people["sw"])
    for call in (lambda: svc.checker_decision(db, people["checker2"], fid, "CLOSE", "closing"),
                 lambda: svc.respond(db, people["maker"], fid, "answer")):
        with pytest.raises(InvalidTransition):
            call()
        db.rollback()


def test_only_an_authorised_other_checker_can_close_an_accepted_finding(db, world, people):
    fid = accepted(db, world, people)
    svc.respond(db, people["maker"], fid, "Fixed"); svc.commit(db)
    creator_is_checker = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    for who, expected in ((people["maker"], AccessDenied),            # no CLOSE permission
                          (people["sw"], AccessDenied),               # software
                          (people["checker_b2"], FindingNotFound)):   # outside scope
        with pytest.raises(expected):
            svc.checker_decision(db, who, fid, "CLOSE", "closing")
        db.rollback()
    # a human creator and the last responder cannot close their own work
    own = create(db, world, creator_is_checker)
    svc.triage(db, people["checker1"], own, "ACCEPTED", "ok"); svc.commit(db)
    svc.respond(db, people["maker"], own, "Fixed"); svc.commit(db)
    with pytest.raises(AccessDenied, match="creator"):
        svc.checker_decision(db, creator_is_checker, own, "CLOSE", "closing my own finding")
    db.rollback()
    responder_checker = world.actor(UserRole.AUDIT_CHECKER, world.b1, user_id=people["maker"].user_id)
    with pytest.raises(AccessDenied):
        svc.checker_decision(db, responder_checker, fid, "CLOSE", "closing my own response")
    db.rollback()
    ok = svc.checker_decision(db, people["checker2"], fid, "CLOSE", "verified"); svc.commit(db)
    assert ok.status == "CLOSED"


# ------------------------------------------------------------------ review dimension
def test_accepted_and_rejected_are_terminal(db, world, people):
    a = create(db, world, people["sw"]); svc.triage(db, people["checker1"], a, "ACCEPTED", "ok"); svc.commit(db)
    r = create(db, world, people["sw"]); svc.triage(db, people["checker1"], r, "REJECTED", "no"); svc.commit(db)
    for fid in (a, r):
        for decision in ("ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE"):
            with pytest.raises(InvalidTransition):
                svc.triage(db, people["checker2"], fid, decision, "second opinion")
            db.rollback()


def test_triage_maker_checker_and_permissions(db, world, people):
    human_creator = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    fid = create(db, world, human_creator)
    for who in (human_creator, people["sw"], people["maker"]):        # self-review, software, no REVIEW permission
        with pytest.raises(AccessDenied):
            svc.triage(db, who, fid, "ACCEPTED", "ok")
        db.rollback()
    with pytest.raises(ValidationFailure):
        svc.triage(db, people["checker1"], fid, "ACCEPTED", "  ")       # comment required
    db.rollback()
    with pytest.raises(FindingNotFound):
        svc.triage(db, people["checker_b2"], fid, "ACCEPTED", "ok")      # out of scope looks like "not found"
    db.rollback()


def test_needs_more_evidence_cycle(db, world, people):
    human_creator = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    fid = create(db, world, human_creator)
    svc.triage(db, people["checker1"], fid, "NEEDS_MORE_EVIDENCE", "attach the schedule page"); svc.commit(db)
    with pytest.raises(InvalidTransition, match="evidence"):
        svc.resubmit(db, human_creator, fid, "done")                      # nothing new added yet
    db.rollback()
    with pytest.raises(AccessDenied):
        svc.add_evidence(db, people["checker2"], fid, svc.EvidenceInput(excerpt="x"))
    db.rollback()
    svc.add_evidence(db, human_creator, fid, svc.EvidenceInput(excerpt="Schedule p.7 shows EMI 60,000", page=7)); svc.commit(db)
    svc.resubmit(db, human_creator, fid, "evidence added"); svc.commit(db)
    row = svc.get_finding(db, people["admin"], fid)
    assert row.finding.review_status == "PENDING_HUMAN_REVIEW" and row.finding.reviewer_id is None
    assert len(row.evidence) == 2 and row.integrity_verified
    svc.triage(db, people["checker1"], fid, "ACCEPTED", "now sufficient"); svc.commit(db)
    with pytest.raises(InvalidTransition):                                # evidence is frozen once reviewed
        svc.add_evidence(db, human_creator, fid, svc.EvidenceInput(excerpt="late"))
    db.rollback()
    actions = [a for a, _ in events(db, fid)]
    assert actions.count("FINDING_TRIAGE") == 2 and "FINDING_RESUBMITTED" in actions   # earlier review not overwritten


# ------------------------------------------------------------------ visibility
def test_visibility_matrix_for_a_loan_linked_finding(db, world, people):
    fid = create(db, world, people["sw"])
    for who in ("checker1", "maker", "zonal", "regional", "admin", "dev"):
        assert svc.get_finding(db, people[who], fid).finding.finding_id == fid
    for who in ("checker_b2", "regional_other", "zonal_other"):
        with pytest.raises(FindingNotFound):
            svc.get_finding(db, people[who], fid)
    visible = {v.finding.finding_id for v in svc.list_findings(db, people["regional_other"])}
    assert fid not in visible


def test_loan_less_findings_are_visible_only_to_global_roles_and_case_owners(db, world, people):
    fid = create(db, world, people["sw"], audit_case_id=world.case_noloan, loan_record_id=None,
                 loan_reference=world.loan_ref_noloan)
    row = svc.get_finding(db, people["admin"], fid).finding
    assert row.loan_id is None and row.branch_id is None and row.loan_reference == world.loan_ref_noloan
    assert svc.get_finding(db, people["maker"], fid)                      # case maker (matched by username)
    for who in ("zonal", "regional", "checker1", "checker_b2", "maker2"):  # scope never applies to loan-less findings
        with pytest.raises(FindingNotFound):
            svc.get_finding(db, people[who], fid)
        assert fid not in {v.finding.finding_id for v in svc.list_findings(db, people[who])}
    assert fid in {v.finding.finding_id for v in svc.list_findings(db, people["maker"], audit_case_id=world.case_noloan)}


def test_case_ownership_does_not_bypass_branch_scope(db, world, people):
    fid = create(db, world, people["sw"])
    owner_other_branch = world.actor(UserRole.BRANCH_MAKER, world.b2, username=world.maker_name)
    with pytest.raises(FindingNotFound):
        svc.get_finding(db, owner_other_branch, fid)


# ------------------------------------------------------------------ supersession
def test_supersede_creates_a_linked_finding_and_leaves_the_original_untouched(db, world, people):
    original = accepted(db, world, people)
    before = svc.get_finding(db, people["admin"], original).finding
    snapshot = (before.review_status, before.status, before.lifecycle_version, before.content_sha256)
    human = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    result = svc.supersede_finding(db, human, original, new_finding(world, description=f"corrected {uid()}"),
                                   reason="Wrong EMI used in the first finding"); svc.commit(db)
    assert result.created and result.finding.supersedes_finding_id == original
    after = svc.get_finding(db, people["admin"], original)
    assert (after.finding.review_status, after.finding.status, after.finding.lifecycle_version,
            after.finding.content_sha256) == snapshot and after.integrity_verified
    assert ("FINDING_SUPERSEDED", None) in events(db, original)
    with pytest.raises(ValidationFailure):                                # one successor per finding
        svc.supersede_finding(db, human, original, new_finding(world, description=f"second {uid()}"), reason="again")
    db.rollback()
    new_view = svc.get_finding(db, people["admin"], result.finding.finding_id)
    assert new_view.finding.review_status == "PENDING_HUMAN_REVIEW"       # the correction needs its own review


def test_supersede_guards(db, world, people):
    pending = create(db, world, people["sw"])
    human = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    with pytest.raises(InvalidTransition):                                # not yet reviewed
        svc.supersede_finding(db, human, pending, new_finding(world, description=f"x {uid()}"), reason="r")
    db.rollback()
    done = accepted(db, world, people)
    with pytest.raises(ValidationFailure, match="same audit case"):
        svc.supersede_finding(db, human, done, new_finding(world, audit_case_id=world.case_noloan, loan_record_id=None,
                                                           loan_reference="X", description=f"y {uid()}"), reason="r")
    db.rollback()
    with pytest.raises(AccessDenied):                                     # software cannot supersede
        svc.supersede_finding(db, people["sw"], done, new_finding(world, description=f"z {uid()}"), reason="r")
    db.rollback()
    with pytest.raises(ValidationFailure):                                # reason required
        svc.supersede_finding(db, human, done, new_finding(world, description=f"w {uid()}"), reason=" ")
    db.rollback()


# ------------------------------------------------------------------ integrity
def _superuser_exec(engine, *statements):
    with engine.begin() as conn:
        for s in statements:
            conn.execute(text(s))


def test_tampered_finding_content_is_detected_on_read_and_blocks_mutation(db, world, people, engine):
    fid = accepted(db, world, people)
    _superuser_exec(engine, "SET LOCAL session_replication_role = replica",     # scratch DB only
                    f"UPDATE audit_findings SET evidence = 'forged evidence' WHERE finding_id = '{fid}'")
    db.expire_all()
    view = svc.get_finding(db, people["admin"], fid)
    assert view.integrity_verified is False and "content hash mismatch" in view.integrity_problems[0]
    assert svc.verify_integrity(db, people["admin"], fid)["verified"] is False
    with pytest.raises(IntegrityFailure):
        svc.respond(db, people["maker"], fid, "responding to tampered data")
    db.rollback()


def test_tampered_evidence_row_is_detected(db, world, people, engine):
    fid = create(db, world, people["sw"], extracted_value="60000")
    _superuser_exec(engine, "SET LOCAL session_replication_role = replica",
                    f"UPDATE finding_evidence SET extracted_value = '1' WHERE finding_id = '{fid}'")
    db.expire_all()
    view = svc.get_finding(db, people["admin"], fid)
    assert view.integrity_verified is False and any("evidence" in p for p in view.integrity_problems)


def test_untampered_hash_verifies_and_ignores_mutable_workflow_fields(db, world, people):
    fid = accepted(db, world, people)
    svc.respond(db, people["maker"], fid, "done"); svc.commit(db)
    row = svc.get_finding(db, people["admin"], fid)
    assert row.integrity_verified and row.finding.lifecycle_version == 2   # workflow changed, hash still valid
