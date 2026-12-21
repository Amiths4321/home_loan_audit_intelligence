"""Finding state machine: the single source of truth for permitted transitions.

Two independent dimensions (enforced here, in the service, and again by database
triggers in migration e8b5c2d91f47):

review_status   human triage of the finding itself
    PENDING_HUMAN_REVIEW -> ACCEPTED | REJECTED | NEEDS_MORE_EVIDENCE
    NEEDS_MORE_EVIDENCE  -> PENDING_HUMAN_REVIEW (maker resubmits) | ACCEPTED | REJECTED
    ACCEPTED, REJECTED   -> nothing (terminal; a correction is a new superseding finding)

status          branch response and checker closure (ACCEPTED findings only)
    OPEN      -> RESPONDED (respond)
    RETURNED  -> RESPONDED (respond)
    RESPONDED -> RETURNED (return) | CLOSED (close)
    CLOSED    -> OPEN (reopen)
    A REJECTED or still-unreviewed finding allows no workflow action at all.
"""
from __future__ import annotations

from src.findings.errors import InvalidTransition

REVIEW_DECISIONS = ("ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE")
TERMINAL_REVIEW = frozenset({"ACCEPTED", "REJECTED"})

REVIEW_TRANSITIONS = frozenset({
    ("PENDING_HUMAN_REVIEW", "ACCEPTED"),
    ("PENDING_HUMAN_REVIEW", "REJECTED"),
    ("PENDING_HUMAN_REVIEW", "NEEDS_MORE_EVIDENCE"),
    ("NEEDS_MORE_EVIDENCE", "PENDING_HUMAN_REVIEW"),
    ("NEEDS_MORE_EVIDENCE", "ACCEPTED"),
    ("NEEDS_MORE_EVIDENCE", "REJECTED"),
})

# action -> {from_status: to_status}
WORKFLOW_ACTIONS = {
    "RESPOND": {"OPEN": "RESPONDED", "RETURNED": "RESPONDED"},
    "RETURN": {"RESPONDED": "RETURNED"},
    "CLOSE": {"RESPONDED": "CLOSED"},
    "REOPEN": {"CLOSED": "OPEN"},
}
WORKFLOW_TRANSITIONS = frozenset(
    (src, dst) for moves in WORKFLOW_ACTIONS.values() for src, dst in moves.items()
)


def next_review_status(review_status: str, closure_status: str, decision: str) -> str:
    """Triage decision (ACCEPTED/REJECTED/NEEDS_MORE_EVIDENCE) or 'RESUBMIT'."""
    if closure_status == "CLOSED":
        raise InvalidTransition("A closed finding cannot be reviewed")
    target = "PENDING_HUMAN_REVIEW" if decision == "RESUBMIT" else decision
    if decision != "RESUBMIT" and decision not in REVIEW_DECISIONS:
        raise InvalidTransition(f"Unsupported review decision: {decision!r}")
    if review_status in TERMINAL_REVIEW:
        raise InvalidTransition(
            f"A {review_status} finding is final; record a correction as a new superseding finding"
        )
    if (review_status, target) not in REVIEW_TRANSITIONS:
        raise InvalidTransition(f"Cannot move a finding from {review_status} to {target}")
    return target


def next_workflow_status(review_status: str, status: str, action: str) -> str:
    """Workflow action RESPOND/RETURN/CLOSE/REOPEN; every action needs an ACCEPTED finding."""
    if action not in WORKFLOW_ACTIONS:
        raise InvalidTransition(f"Unsupported workflow action: {action!r}")
    if review_status != "ACCEPTED":
        if review_status == "REJECTED":
            raise InvalidTransition("A rejected finding allows no response or closure")
        raise InvalidTransition("Only an accepted finding can move through the response workflow")
    target = WORKFLOW_ACTIONS[action].get(status)
    if target is None:
        raise InvalidTransition(f"Cannot {action.lower()} a finding that is {status}")
    return target
