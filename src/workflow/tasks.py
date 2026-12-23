"""Workflow task rules (pure logic, no database).

Covers assignment, reassignment, due dates, SLA state and one-step escalation.
The database enforces the same limits (see migrations f1a2b3c4d5e6 and
a7c3e91d2b44); these checks give the API a clear error before the write.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

OPEN_STATES = frozenset({"OPEN", "IN_PROGRESS", "ESCALATED"})
CLOSED_STATES = frozenset({"DONE", "CANCELLED"})
ALL_STATES = OPEN_STATES | CLOSED_STATES
DUE_SOON_WINDOW = timedelta(hours=24)


class WorkflowRuleError(ValueError):
    """Raised when a workflow change breaks a rule."""


class TaskNotFound(WorkflowRuleError):
    """Raised when the task id does not exist."""


@dataclass(frozen=True)
class SlaState:
    state: str  # CLOSED, NO_DUE_DATE, OVERDUE, DUE_SOON, ON_TRACK
    overdue_by: timedelta | None = None


def sla_state(status: str, due_at: datetime | None, now: datetime) -> SlaState:
    """Classify a task's timeliness. Closed tasks are never overdue."""
    if status in CLOSED_STATES:
        return SlaState("CLOSED")
    if due_at is None:
        return SlaState("NO_DUE_DATE")
    if due_at.tzinfo is None or now.tzinfo is None:
        raise WorkflowRuleError("Due dates and the current time must be timezone-aware.")
    if now > due_at:
        return SlaState("OVERDUE", overdue_by=now - due_at)
    if due_at - now <= DUE_SOON_WINDOW:
        return SlaState("DUE_SOON")
    return SlaState("ON_TRACK")


def require_owner(owner_id: str) -> str:
    owner = (owner_id or "").strip()
    if not owner:
        raise WorkflowRuleError("A responsible owner is required.")
    return owner


def require_reason(reason: str, action: str) -> str:
    text = (reason or "").strip()
    if not text:
        raise WorkflowRuleError(f"A reason is required to {action}.")
    return text


def check_reassignment(current_owner: str, new_owner: str, status: str, reason: str) -> str:
    """Return the cleaned new owner, or raise WorkflowRuleError."""
    if status in CLOSED_STATES:
        raise WorkflowRuleError("A closed task cannot be reassigned.")
    new = require_owner(new_owner)
    if new.casefold() == (current_owner or "").strip().casefold():
        raise WorkflowRuleError("The task is already assigned to that owner.")
    require_reason(reason, "reassign a task")
    return new


def check_close(status: str) -> None:
    if status in CLOSED_STATES:
        raise WorkflowRuleError("This task is already closed.")


def check_escalation(current_level: int, status: str, escalated_to: str, reason: str) -> tuple[int, str]:
    """Return (new_level, cleaned_target). Escalation moves exactly one level up."""
    if status in CLOSED_STATES:
        raise WorkflowRuleError("A closed task cannot be escalated.")
    target = require_owner(escalated_to)
    require_reason(reason, "escalate a task")
    return current_level + 1, target
