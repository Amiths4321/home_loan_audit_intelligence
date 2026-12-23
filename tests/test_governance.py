"""Governance and privacy controls (Step 6). Synthetic borrowers; files go to a temp folder."""
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from src.governance.governance import (
    ConsentStore, GovernanceError, apply_retention, borrower_hash, dpdp_status, load_config,
    may_process, model_allowed_for_borrower_data, plan_retention, requires_human_review,
)


@pytest.fixture
def store(tmp_path):
    return ConsentStore(tmp_path)


def test_consent_grant_records_source_timestamp_purpose_and_notice_version(store):
    ev = store.grant("BOR-SYN-1", "LOAN_AUDIT", "branch form", "NOTICE-v2")
    assert ev["source"] == "branch form" and ev["notice_version"] == "NOTICE-v2"
    assert ev["at"] and ev["purpose"] == "LOAN_AUDIT"
    assert may_process(store, "BOR-SYN-1", "LOAN_AUDIT") is True


def test_borrower_id_is_never_stored_in_clear(store):
    store.grant("BOR-SYN-1", "LOAN_AUDIT", "branch form", "NOTICE-v2")
    raw = store.path.read_text(encoding="utf-8")
    assert "BOR-SYN-1" not in raw
    assert borrower_hash("BOR-SYN-1") in raw


def test_withdrawal_stops_processing_and_keeps_history(store):
    store.grant("BOR-SYN-2", "DOCUMENT_PROCESSING", "web", "NOTICE-v2")
    store.withdraw("BOR-SYN-2", "DOCUMENT_PROCESSING", "letter")
    assert store.status("BOR-SYN-2", "DOCUMENT_PROCESSING") == "WITHDRAWN"
    assert may_process(store, "BOR-SYN-2", "DOCUMENT_PROCESSING") is False
    assert len(store.history("BOR-SYN-2")) == 2


def test_no_consent_means_no_processing(store):
    assert store.status("BOR-SYN-3", "LOAN_AUDIT") == "NONE"
    assert may_process(store, "BOR-SYN-3", "LOAN_AUDIT") is False


def test_consent_is_per_purpose(store):
    store.grant("BOR-SYN-4", "LOAN_AUDIT", "web", "NOTICE-v2")
    assert may_process(store, "BOR-SYN-4", "MODEL_ASSISTANCE") is False


def test_grant_without_source_or_notice_is_refused(store):
    with pytest.raises(GovernanceError):
        store.grant("BOR-SYN-5", "LOAN_AUDIT", "", "NOTICE-v2")
    with pytest.raises(GovernanceError):
        store.grant("BOR-SYN-5", "LOAN_AUDIT", "web", "")


def test_unknown_purpose_is_refused(store):
    with pytest.raises(GovernanceError):
        store.grant("BOR-SYN-6", "MARKETING", "web", "NOTICE-v2")


def test_blank_borrower_is_refused(store):
    with pytest.raises(GovernanceError):
        store.grant("  ", "LOAN_AUDIT", "web", "NOTICE-v2")


def test_model_without_approved_retention_terms_gets_no_borrower_data():
    cfg = load_config()
    assert model_allowed_for_borrower_data("some-model", cfg) is False


def test_model_with_approved_terms_is_allowed_only_when_flag_is_true():
    cfg = {"approved_models": {"m1": {"retention_terms_approved": True}, "m2": {"retention_terms_approved": False}}}
    assert model_allowed_for_borrower_data("m1", cfg) is True
    assert model_allowed_for_borrower_data("m2", cfg) is False


def test_dpdp_milestones_are_verify_and_in_force_only_on_their_date():
    cfg = load_config()
    before = {m["milestone"]: m for m in dpdp_status(cfg, date(2026, 11, 1))}
    assert before["Consent manager registration"]["in_force_on_date"] is False
    assert all(m["status"] == "VERIFY" for m in before.values())
    after = {m["milestone"]: m for m in dpdp_status(cfg, date(2027, 6, 1))}
    assert after["Core substantive obligations"]["in_force_on_date"] is True


def test_violation_with_borrower_action_needs_human_review():
    assert requires_human_review("VIOLATION", True) is True
    assert requires_human_review("VERIFY", False) is True
    assert requires_human_review("PASS", False) is False


def test_retention_is_dry_run_by_default_and_never_touches_consent(tmp_path, store):
    old_log = tmp_path / "old_run.jsonl"
    old_log.write_text("{}\n", encoding="utf-8")
    past = (datetime.now(timezone.utc) - timedelta(days=400)).timestamp()
    os.utime(old_log, (past, past))
    plan = plan_retention(tmp_path, retention_days=365)
    assert plan.dry_run is True and "old_run.jsonl" in plan.candidates
    assert apply_retention(plan, tmp_path, confirm=False) == []
    assert old_log.exists()
    removed = apply_retention(plan, tmp_path, confirm=True)
    assert removed == ["old_run.jsonl"] and not old_log.exists()
    assert store.path.parent == tmp_path and store.path.name != "old_run.jsonl"


def test_retention_period_must_be_positive(tmp_path):
    with pytest.raises(GovernanceError):
        plan_retention(tmp_path, retention_days=0)
