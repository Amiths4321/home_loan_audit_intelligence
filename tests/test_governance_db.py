"""Database-backed governance stores. Runs only against the isolated test database."""
import os
import uuid
from datetime import date
from decimal import Decimal

import pytest

TEST_URL = os.environ.get("ENTERPRISE_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="ENTERPRISE_TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    if "heronidp_migrated" in TEST_URL:
        pytest.fail("Refusing to run governance DB tests against the demo database.")
    c = psycopg.connect(TEST_URL.replace("postgresql+psycopg://", "postgresql://", 1))
    yield c
    c.close()


def _uid():
    return f"BOR-{uuid.uuid4().hex[:10]}"


def test_consent_grant_withdraw_and_status_in_database(conn):
    from src.db.governance_store import DbConsentStore
    store = DbConsentStore(conn)
    b = _uid()
    assert store.status(b, "LOAN_AUDIT") == "NONE"
    store.grant(b, "LOAN_AUDIT", "branch form", "NOTICE-v2")
    assert store.status(b, "LOAN_AUDIT") == "GRANTED"
    store.withdraw(b, "LOAN_AUDIT", "letter")
    assert store.status(b, "LOAN_AUDIT") == "WITHDRAWN"


def test_consent_grant_without_source_is_refused(conn):
    from src.db.governance_store import DbConsentStore
    from src.governance.governance import GovernanceError
    with pytest.raises(GovernanceError):
        DbConsentStore(conn).grant(_uid(), "LOAN_AUDIT", "", "NOTICE-v2")


def test_consent_rows_hold_a_hash_not_the_borrower_id(conn):
    from src.db.governance_store import DbConsentStore
    b = _uid()
    DbConsentStore(conn).grant(b, "LOAN_AUDIT", "web", "NOTICE-v2")
    with conn.cursor() as cur:
        cur.execute("SELECT borrower_hash FROM consent_events WHERE borrower_hash = (SELECT borrower_hash FROM consent_events ORDER BY recorded_at DESC LIMIT 1)")
        stored = cur.fetchone()[0]
    assert b not in stored and len(stored) == 64


def test_saved_report_is_stored_once_per_hash(conn):
    from src.db.governance_store import save_report_db
    report = {"audit_run_id": str(uuid.uuid4()), "loan_reference": "*******0001", "findings": []}
    d1 = save_report_db(conn, report)
    d2 = save_report_db(conn, report)
    assert d1 == d2
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM saved_reports WHERE report_sha256 = %s", (d1,))
        assert cur.fetchone()[0] == 1


def test_audit_step_is_recorded(conn):
    from src.db.governance_store import record_step_db
    run = str(uuid.uuid4())
    record_step_db(conn, run, {"step": "prepayment_rules", "status": "FAILED", "attempts": 2,
                               "input_sha256": "a" * 64, "output_summary": None, "error": "tool unavailable",
                               "model_id": "deterministic-rules-v1",
                               "started_at": "2026-12-23T00:00:00+00:00", "finished_at": "2026-12-23T00:00:01+00:00"})
    with conn.cursor() as cur:
        cur.execute("SELECT status, attempts FROM audit_run_steps WHERE run_id = %s", (run,))
        assert cur.fetchone() == ("FAILED", 2)


def test_draft_approval_is_bound_to_the_exact_text(conn):
    from src.drafting.drafts import Draft, DraftError
    from src.db.governance_store import DbApprovalLog
    log = DbApprovalLog(conn)
    d = Draft(kind="REVIEWER_NOTE", loan_reference="*******0001", text=f"Note {uuid.uuid4()}", cites=("PP-05",),
              evidence_refs=())
    assert log.is_approved(d) is False
    log.approve(d, "reviewer1", ["REVIEWER"], "Checked against the cited rules and sources")
    assert log.is_approved(d) is True
    edited = Draft(kind=d.kind, loan_reference=d.loan_reference, text=d.text + " edited", cites=d.cites,
                   evidence_refs=d.evidence_refs)
    assert log.is_approved(edited) is False
    with pytest.raises(DraftError):
        log.approve(d, "maker1", ["BRANCH_MAKER"], "Checked against the cited rules and sources")


def test_rule_decision_needs_regulatory_approver_role(conn):
    from src.db.governance_store import record_rule_approval
    from src.governance.governance import GovernanceError
    with pytest.raises(GovernanceError):
        record_rule_approval(conn, rule_id="PP-05", rule_version="1.0", source_document_ref="RBI/2025-26/64",
                             source_url="https://rbi.org.in/x", source_checked_on=date(2026, 6, 1),
                             approver="reviewer1", roles=["REVIEWER"], decision="KEEP_VERIFY",
                             previous_status="VERIFY", new_status="VERIFY", effective_date=None,
                             rationale="Checked the primary text; still unresolved")


def test_activate_needs_source_check_date_and_effective_date(conn):
    from src.db.governance_store import record_rule_approval
    from src.governance.governance import GovernanceError
    with pytest.raises(GovernanceError):
        record_rule_approval(conn, rule_id="PP-05", rule_version="1.0", source_document_ref="RBI/2025-26/64",
                             source_url="https://rbi.org.in/x", source_checked_on=None, approver="approver1",
                             roles=["REGULATORY_APPROVER"], decision="ACTIVATE", previous_status="VERIFY",
                             new_status="ACTIVE", effective_date=None,
                             rationale="Primary text checked by approver")


def test_keep_verify_decision_is_recorded(conn):
    from src.db.governance_store import record_rule_approval
    aid = record_rule_approval(conn, rule_id="PP-05", rule_version="1.0", source_document_ref="RBI/2025-26/64",
                               source_url="https://rbi.org.in/x", source_checked_on=date(2026, 6, 1),
                               approver="approver1", roles=["REGULATORY_APPROVER"], decision="KEEP_VERIFY",
                               previous_status="VERIFY", new_status="VERIFY", effective_date=None,
                               rationale="Primary text checked; status still unresolved")
    assert aid


def test_audit_run_steps_are_written_to_the_database_when_connected(conn, tmp_path):
    from src.agents.audit_run import AuditRun
    run = AuditRun(loan_reference="LN-SYN-0002", log_dir=tmp_path, db_conn=conn)
    run.run_step("applicability", lambda: ["ok"], {"x": 1})
    with conn.cursor() as cur:
        cur.execute("SELECT step_name, status FROM audit_run_steps WHERE run_id = %s", (run.run_id,))
        assert cur.fetchall() == [("applicability", "OK")]
