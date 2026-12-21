"""Pure unit tests: state machine, RBAC permission, integrity hashing. No database."""
import itertools
from decimal import Decimal

import pytest

from src.findings import integrity, state_machine as sm
from src.findings.errors import InvalidTransition
from src.security.rbac import Permission, ROLE_PERMISSIONS, UserRole

REVIEW = ("PENDING_HUMAN_REVIEW", "ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE")
STATUS = ("OPEN", "RESPONDED", "RETURNED", "CLOSED")


@pytest.mark.parametrize("src,decision", itertools.product(REVIEW, ("ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE", "RESUBMIT")))
def test_review_matrix_is_exhaustive(src, decision):
    target = "PENDING_HUMAN_REVIEW" if decision == "RESUBMIT" else decision
    allowed = (src, target) in sm.REVIEW_TRANSITIONS
    if allowed:
        assert sm.next_review_status(src, "OPEN", decision) == target
    else:
        with pytest.raises(InvalidTransition):
            sm.next_review_status(src, "OPEN", decision)


def test_terminal_review_states_and_closed_findings_allow_no_review():
    for terminal in ("ACCEPTED", "REJECTED"):
        for d in ("ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE", "RESUBMIT"):
            with pytest.raises(InvalidTransition):
                sm.next_review_status(terminal, "OPEN", d)
    with pytest.raises(InvalidTransition):
        sm.next_review_status("PENDING_HUMAN_REVIEW", "CLOSED", "ACCEPTED")


@pytest.mark.parametrize("review,status,action", itertools.product(REVIEW, STATUS, ("RESPOND", "RETURN", "CLOSE", "REOPEN")))
def test_workflow_matrix_is_exhaustive_and_requires_accepted(review, status, action):
    expected = sm.WORKFLOW_ACTIONS[action].get(status)
    if review == "ACCEPTED" and expected:
        assert sm.next_workflow_status(review, status, action) == expected
    else:
        with pytest.raises(InvalidTransition):
            sm.next_workflow_status(review, status, action)


def test_responding_never_closes():
    assert all(dst != "CLOSED" for dst in sm.WORKFLOW_ACTIONS["RESPOND"].values())


def test_unknown_inputs_rejected():
    with pytest.raises(InvalidTransition):
        sm.next_review_status("PENDING_HUMAN_REVIEW", "OPEN", "APPROVE")
    with pytest.raises(InvalidTransition):
        sm.next_workflow_status("ACCEPTED", "OPEN", "DELETE")


def test_create_finding_permission_is_explicit_not_universal():
    holders = {r for r, p in ROLE_PERMISSIONS.items() if Permission.CREATE_FINDING in p}
    assert {UserRole.AUDIT_CHECKER, UserRole.ZONAL_AUDITOR, UserRole.REGIONAL_AUDITOR,
            UserRole.NATIONAL_ADMIN, UserRole.HERON_DEVELOPER} <= holders
    assert UserRole.BRANCH_MAKER not in holders
    assert len(holders) < len(UserRole)


def test_legacy_in_memory_review_is_terminal():
    from src.audit_engine import findings as fd
    names = [n for n in dir(fd) if n.startswith("TERMINAL")]
    assert "TERMINAL_REVIEW_STATUSES" in names and set(fd.TERMINAL_REVIEW_STATUSES) == {"ACCEPTED", "REJECTED"}


BASE = dict(finding_id="F1", audit_case_id="C1", loan_id="L1", branch_id="B1", loan_record_id="L1", loan_reference="L1",
            rule_id="R", outcome="EXCEPTION", severity="HIGH", observation="o", requires_human_signoff=True,
            source_document_id=None, source_document_name="d.pdf", source_page=3, evidence="e", confidence=Decimal("0.8"),
            limitations="l", corrective_action="c", financial_impact=Decimal("7930.61"), created_by_id="u",
            created_by_type="HUMAN", supersedes_finding_id=None, supersede_reason=None)


def test_hash_is_deterministic_and_representation_independent():
    h = integrity.content_hash(BASE)
    assert h == integrity.content_hash(dict(reversed(list(BASE.items()))))
    assert h == integrity.content_hash({**BASE, "confidence": Decimal("0.800"), "financial_impact": Decimal("7930.610")})
    assert h == integrity.content_hash({**BASE, "confidence": 0.8, "financial_impact": "7930.61"})
    assert len(h) == 64


@pytest.mark.parametrize("field,value", [("evidence", "other"), ("severity", "LOW"), ("financial_impact", Decimal("1.00")),
                                         ("source_page", 4), ("observation", "o "), ("loan_id", "L2"), ("created_by_id", "v")])
def test_any_content_change_changes_the_hash(field, value):
    assert integrity.content_hash({**BASE, field: value}) != integrity.content_hash(BASE)


def test_mutable_workflow_fields_do_not_affect_the_hash():
    extra = {**BASE, "review_status": "ACCEPTED", "status": "CLOSED", "lifecycle_version": 9, "reviewer_id": "x"}
    assert integrity.content_hash(extra) == integrity.content_hash(BASE)


def test_unicode_and_injection_text_hash_stably():
    row = {**BASE, "observation": "₹60,000 — 'x\"; DROP TABLE t; --\u0000"}
    assert integrity.content_hash(row) == integrity.content_hash(dict(row))

