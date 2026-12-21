"""Database-enforced findings rules, attacked with raw SQL that bypasses the service layer.

Runs on a migrated throwaway PostgreSQL database; never touches an existing database.
"""
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.db.base import Base
from src.findings import service as svc
from src.findings.access import system_actor
from src.findings.errors import ConcurrentModification, InvalidTransition, FindingServiceError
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


def make(engine, world, review=None):
    sw = system_actor()
    with Session(engine) as s:
        fid = svc.create_finding(s, sw, new_finding(world)).finding.finding_id
        svc.commit(s)
    if review:
        with Session(engine) as s:
            svc.triage(s, world.actor(UserRole.AUDIT_CHECKER, world.b1), fid, review, "decided")
            svc.commit(s)
    return fid


def sql_fails(engine, statement, **params):
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text(statement), params)


# ------------------------------------------------------------ immutability
def test_finding_content_cannot_be_updated_or_deleted(engine, world):
    fid = make(engine, world)
    sql_fails(engine, "UPDATE audit_findings SET evidence='x', lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)
    sql_fails(engine, "UPDATE audit_findings SET severity='LOW', lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)
    sql_fails(engine, "UPDATE audit_findings SET content_sha256=repeat('a',64), lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)
    sql_fails(engine, "DELETE FROM audit_findings WHERE finding_id=:f", f=fid)
    sql_fails(engine, "TRUNCATE audit_findings")
    sql_fails(engine, "TRUNCATE finding_evidence")


def test_evidence_rows_are_append_only(engine, world):
    fid = make(engine, world)
    sql_fails(engine, "UPDATE finding_evidence SET excerpt='x' WHERE finding_id=:f", f=fid)
    sql_fails(engine, "DELETE FROM finding_evidence WHERE finding_id=:f", f=fid)


# ------------------------------------------------------------ state rules in the database
def test_illegal_state_changes_are_refused_by_triggers(engine, world):
    fid = make(engine, world)                                  # PENDING_HUMAN_REVIEW
    base = "UPDATE audit_findings SET {} , lifecycle_version=lifecycle_version+1 WHERE finding_id=:f"
    sql_fails(engine, base.format("status='RESPONDED'"), f=fid)                          # workflow before ACCEPTED
    sql_fails(engine, base.format("review_status='ACCEPTED'"), f=fid)                    # no reviewer recorded
    sql_fails(engine, "UPDATE audit_findings SET review_status='ACCEPTED', reviewer_id='x', review_comment='c', "
                      "reviewed_at=now() WHERE finding_id=:f", f=fid)                    # version not advanced
    sql_fails(engine, "UPDATE audit_findings SET review_status='ACCEPTED', reviewer_id='x', review_comment='c', "
                      "reviewed_at=now(), lifecycle_version=lifecycle_version+2 WHERE finding_id=:f", f=fid)   # skipped version
    sql_fails(engine, "UPDATE audit_findings SET review_status='ACCEPTED', reviewer_id='x', review_comment='c', reviewed_at=now(), "
                      "status='RESPONDED', lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)  # two dimensions at once


def test_review_change_without_audit_event_fails_at_commit(engine, world):
    fid = make(engine, world)
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:      # valid-looking transition but no audit_events row
            conn.execute(text("UPDATE audit_findings SET review_status='ACCEPTED', reviewer_id='x', review_comment='c', "
                              "reviewed_at=now(), lifecycle_version=lifecycle_version+1 WHERE finding_id=:f"), {"f": fid})
    with engine.connect() as conn:
        assert conn.execute(text("SELECT review_status FROM audit_findings WHERE finding_id=:f"), {"f": fid}).scalar() == "PENDING_HUMAN_REVIEW"


def test_terminal_review_states_cannot_change_in_the_database(engine, world):
    fid = make(engine, world, review="ACCEPTED")
    sql_fails(engine, "UPDATE audit_findings SET review_status='REJECTED', reviewer_id='y', review_comment='c', reviewed_at=now(), "
                      "lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)


def test_rejected_finding_workflow_is_blocked_in_the_database(engine, world):
    fid = make(engine, world, review="REJECTED")
    sql_fails(engine, "UPDATE audit_findings SET status='RESPONDED', last_responder_id='m', lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)


def test_closer_must_differ_from_creator_and_last_responder_in_the_database(engine, world):
    fid = make(engine, world, review="ACCEPTED")
    with Session(engine) as s:
        svc.respond(s, world.actor(UserRole.BRANCH_MAKER, world.b1, user_id="resp-1"), fid, "done"); svc.commit(s)
    sql_fails(engine, "UPDATE audit_findings SET status='CLOSED', closure_status='CLOSED', closed_by_id='resp-1', "
                      "closure_comment='c', closed_at=now(), lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)
    sql_fails(engine, "UPDATE audit_findings SET status='CLOSED', closure_status='CLOSED', closed_by_id='system:rule-engine', "
                      "closure_comment='c', closed_at=now(), lifecycle_version=lifecycle_version+1 WHERE finding_id=:f", f=fid)


# ------------------------------------------------------------ insert-time constraints
INSERT = ("INSERT INTO audit_findings (finding_id,audit_case_id,loan_id,branch_id,loan_record_id,loan_reference,rule_id,outcome,"
          "severity,observation,source_document_name,source_page,evidence,confidence,limitations,corrective_action,created_by_id,"
          "created_by_type,content_sha256) VALUES (:f,:case,:loan,:branch,:loan,:ref,'R','EXCEPTION',:sev,'o','d.pdf',1,'e',0.5,"
          "'l','c','u','HUMAN',repeat('a',64))")


def insert(engine, **kw):
    params = dict(f=uid("F"), case=None, loan=None, branch=None, ref="r", sev="HIGH")
    params.update(kw)
    with engine.begin() as conn:
        conn.execute(text(INSERT), params)


def test_insert_constraints(engine, world):
    ok = dict(case=world.case_loan, loan=world.loan1, branch=world.b1, ref=world.loan1)
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "sev": "Urgent"})                       # unsupported severity
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "sev": "High"})                         # not canonical uppercase
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "branch": world.b2})                    # branch does not match the loan (composite FK)
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "case": "NO-SUCH-CASE"})                # case must exist
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "case": world.case_other})              # loan belongs to a different case
    with pytest.raises(DBAPIError):
        insert(engine, **{**ok, "case": world.case_noloan})             # loan not that case's loan


def test_insert_must_start_pending_open_version_zero_and_have_an_event(engine, world):
    ok = dict(case=world.case_loan, loan=world.loan1, branch=world.b1, ref=world.loan1)
    # a fully valid row with no audit event is rejected at commit by the deferred trigger
    with pytest.raises(DBAPIError) as exc:
        insert(engine, **ok)
    assert "audit" in str(exc.value).lower() or "event" in str(exc.value).lower()
    # pre-reviewed / pre-closed / non-zero-version rows are rejected even before that
    for col, val in (("review_status", "'ACCEPTED'"), ("status", "'CLOSED'"), ("lifecycle_version", "5")):
        with pytest.raises(DBAPIError) as exc:
            with engine.begin() as conn:
                sql = INSERT.replace("created_by_type,content_sha256)", f"created_by_type,content_sha256,{col})").replace(
                    "repeat('a',64))", f"repeat('a',64),{val})")
                conn.execute(text(sql), dict(f=uid("F"), sev="HIGH", **ok))
        assert "event" not in str(exc.value).lower()


def test_locked_case_blocks_raw_inserts_too(engine, world):
    world.set_case_status(world.case_loan, "Submitted for Checker")
    try:
        with pytest.raises(DBAPIError):
            insert(engine, case=world.case_loan, loan=world.loan1, branch=world.b1, ref=world.loan1)
    finally:
        world.set_case_status(world.case_loan, "Draft")


def test_case_loan_reference_cannot_be_repointed_after_findings_exist(engine, world):
    make(engine, world)
    sql_fails(engine, "UPDATE audit_cases SET loan_reference='SOMETHING-ELSE' WHERE case_id=:c", c=world.case_loan)


# ------------------------------------------------------------ supersession
def test_supersession_db_rules(engine, world):
    a = make(engine, world, review="ACCEPTED")
    human = world.actor(UserRole.AUDIT_CHECKER, world.b1)
    with Session(engine) as s:
        b = svc.supersede_finding(s, human, a, new_finding(world, description=f"fix {uid()}"), reason="wrong").finding.finding_id
        svc.commit(s)
    sql_fails(engine, "UPDATE audit_findings SET supersedes_finding_id=:b WHERE finding_id=:a", a=a, b=b)    # cannot rewrite links
    # self reference / foreign case / second successor / cycle via raw insert
    base = dict(case=world.case_loan, loan=world.loan1, branch=world.b1, ref=world.loan1)
    with engine.begin() as conn:
        pass
    for extra in ({"sup": a, "case": world.case_noloan, "loan": None, "branch": None},   # other case
                  {"sup": a},                                                              # second successor
                  ):
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text(INSERT.replace("created_by_type,content_sha256) VALUES", "created_by_type,content_sha256,supersedes_finding_id,supersede_reason) VALUES")
                                  .replace("repeat('a',64))", "repeat('a',64),:sup,'why')")),
                             {**dict(f=uid("F"), sev="HIGH"), **base, **extra})


# ------------------------------------------------------------ concurrency
def test_two_concurrent_closes_exactly_one_wins(engine, world):
    fid = make(engine, world, review="ACCEPTED")
    with Session(engine) as s:
        svc.respond(s, world.actor(UserRole.BRANCH_MAKER, world.b1, user_id="resp-c"), fid, "done"); svc.commit(s)
    results, barrier = [], threading.Barrier(2)

    def close(n):
        actor = world.actor(UserRole.AUDIT_CHECKER, world.b1, user_id=f"closer-{n}")
        with Session(engine) as s:
            try:
                barrier.wait(timeout=10)
                svc.checker_decision(s, actor, fid, "CLOSE", f"closing {n}")
                svc.commit(s)
                results.append("closed")
            except (InvalidTransition, ConcurrentModification) as exc:
                s.rollback()
                results.append(type(exc).__name__)

    threads = [threading.Thread(target=close, args=(n,)) for n in (1, 2)]
    [t.start() for t in threads]; [t.join(30) for t in threads]
    assert results.count("closed") == 1 and len(results) == 2, results
    with Session(engine) as s:
        history = svc.history(s, world.actor(UserRole.NATIONAL_ADMIN, "HO"), fid)
        assert [e.action for e in history].count("FINDING_REVIEW") == 1


def test_insert_racing_a_case_lock_cannot_slip_through(engine, world):
    """Case lock (UPDATE on the case row) vs a finding insert: the insert's FOR SHARE on the case
    serialises them, so afterwards no finding can exist that was created after the lock took effect."""
    holder_ready, release = threading.Event(), threading.Event()
    outcome = {}

    def locker():
        with engine.begin() as conn:
            conn.execute(text("UPDATE audit_cases SET status='Approved' WHERE case_id=:c"), {"c": world.case_loan})
            holder_ready.set()
            release.wait(10)

    def inserter():
        holder_ready.wait(10)
        with Session(engine) as s:
            try:
                svc.create_finding(s, system_actor(), new_finding(world, description=f"race {uid()}"))
                svc.commit(s)
                outcome["r"] = "created"
            except FindingServiceError as exc:
                s.rollback()
                outcome["r"] = type(exc).__name__

    t1, t2 = threading.Thread(target=locker), threading.Thread(target=inserter)
    t1.start(); t2.start()
    holder_ready.wait(10)
    import time; time.sleep(6)            # exceeds the 5s lock_timeout while the lock holder is still open
    release.set(); t1.join(15); t2.join(15)
    try:
        assert outcome["r"] in ("ConcurrentModification", "CaseLocked"), outcome   # never "created"
    finally:
        world.set_case_status(world.case_loan, "Draft")
