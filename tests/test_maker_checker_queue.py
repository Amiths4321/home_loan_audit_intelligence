"""Maker-checker queue classification (pure)."""
from types import SimpleNamespace as NS

from src.findings.queue import classify


def _v(fid, review, status):
    return NS(finding=NS(finding_id=fid, review_status=review, status=status))


def test_accepted_open_or_returned_awaits_a_response():
    q = classify([_v("a", "ACCEPTED", "OPEN"), _v("b", "ACCEPTED", "RETURNED")])
    assert [v.finding.finding_id for v in q.awaiting_response] == ["a", "b"]
    assert q.awaiting_decision == []


def test_responded_awaits_a_checker_decision():
    q = classify([_v("c", "ACCEPTED", "RESPONDED")])
    assert [v.finding.finding_id for v in q.awaiting_decision] == ["c"]
    assert q.awaiting_response == []


def test_unreviewed_rejected_and_closed_are_in_neither_queue():
    q = classify([_v("d", "PENDING_HUMAN_REVIEW", "OPEN"), _v("e", "REJECTED", "OPEN"),
                  _v("f", "ACCEPTED", "CLOSED"), _v("g", "NEEDS_MORE_EVIDENCE", "OPEN")])
    assert q.awaiting_response == [] and q.awaiting_decision == []
