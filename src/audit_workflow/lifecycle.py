"""Maker-checker finding lifecycle validation."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class FindingStatus(str, Enum):
    OPEN = "OPEN"
    RESPONDED = "RESPONDED"
    RETURNED = "RETURNED"
    CLOSED = "CLOSED"

class FindingDecision(str, Enum):
    RETURN = "RETURN"
    CLOSE = "CLOSE"
    REOPEN = "REOPEN"

@dataclass(frozen=True)
class WorkflowActor:
    user_id: str
    role: str

def validate_maker_response(status: str, actor: WorkflowActor, response: str) -> str:
    if actor.role not in {"BRANCH_MAKER", "HERON_DEVELOPER"}:
        raise PermissionError("Actor may not submit a finding response")
    if status not in {FindingStatus.OPEN.value, FindingStatus.RETURNED.value}:
        raise ValueError("Finding is not in a state that accepts a maker response")
    if not response or not response.strip():
        raise ValueError("A non-empty maker response is required")
    return FindingStatus.RESPONDED.value

def validate_checker_decision(
    status: str,
    actor: WorkflowActor,
    decision: str,
    *,
    last_maker_id: str | None,
) -> str:
    if actor.role not in {"AUDIT_CHECKER", "REGIONAL_AUDITOR", "ZONAL_AUDITOR", "NATIONAL_ADMIN", "HERON_DEVELOPER"}:
        raise PermissionError("Actor is not authorised to review findings")
    if not last_maker_id:
        raise ValueError("No maker response is recorded for this finding")
    if actor.user_id == last_maker_id:
        raise PermissionError("Maker-checker segregation: maker cannot review their own response")
    try:
        action = FindingDecision(decision)
    except ValueError as exc:
        raise ValueError("Unsupported finding decision") from exc
    if action == FindingDecision.RETURN:
        if status != FindingStatus.RESPONDED.value:
            raise ValueError("Only a responded finding can be returned")
        return FindingStatus.RETURNED.value
    if action == FindingDecision.CLOSE:
        if status != FindingStatus.RESPONDED.value:
            raise ValueError("Only a responded finding can be closed after checker review")
        return FindingStatus.CLOSED.value
    if action == FindingDecision.REOPEN:
        if status != FindingStatus.CLOSED.value:
            raise ValueError("Only a closed finding can be reopened")
        return FindingStatus.OPEN.value
    raise ValueError("Unsupported finding decision")
