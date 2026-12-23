"""Workflow task service (PostgreSQL).

Every change locks the task row (SELECT ... FOR UPDATE), checks the caller's scope
over the task's audit case, applies the rules in src/workflow/tasks.py, and writes
its history row in the same transaction. The caller commits or rolls back; nothing
here commits.

Scope: `scope` is a callable (branch_id, region_id, zone_id) -> bool, normally built
from the caller's Principal with src.security.rbac.is_within_scope. A task's case is
in scope when its linked loan sits in a branch the caller may see. A case with no
linked loan is out of scope for everyone except a global role (fail closed).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Callable

from src.workflow import tasks as rules

Scope = Callable[[str | None, str | None, str | None], bool]
# (owner, branch_id, region_id, zone_id) -> bool: may this owner be given work on that branch?
OwnerCheck = Callable[[str, str | None, str | None, str | None], bool]

_TASK_COLUMNS = ("task_id, audit_case_id, stage, owner_id, status, due_at, "
                 "escalation_level, assigned_by, created_at")


class TaskAccessDenied(PermissionError):
    """The caller's organisational scope does not cover the task's audit case."""


def _row_to_dict(row: tuple, now: datetime) -> dict[str, Any]:
    (task_id, case_id, stage, owner_id, status, due_at, level, assigned_by, created_at) = row
    sla = rules.sla_state(status, due_at, now)
    return {
        "task_id": task_id, "audit_case_id": case_id, "stage": stage, "owner_id": owner_id,
        "status": status, "due_at": due_at, "escalation_level": level,
        "assigned_by": assigned_by, "created_at": created_at,
        "sla_state": sla.state,
    }


def _lock_task(cur, task_id: str) -> tuple:
    cur.execute(f"SELECT {_TASK_COLUMNS} FROM workflow_tasks WHERE task_id = %s FOR UPDATE", (task_id,))
    row = cur.fetchone()
    if row is None:
        raise rules.TaskNotFound("Task not found.")
    return row


def _case_branch(cur, case_id: str) -> tuple | None:
    """(branch_id, region_id, zone_id) of the branch behind the case's linked loan, or None."""
    cur.execute(
        "SELECT b.branch_id, b.region_id, b.zone_id FROM audit_cases c "
        "JOIN loan_records l ON l.loan_id = c.loan_reference "
        "JOIN branches b ON b.branch_id = l.branch_id WHERE c.case_id = %s",
        (case_id,),
    )
    return cur.fetchone()


def _require_case_scope(cur, case_id: str, scope: Scope | None) -> tuple:
    """Check the caller's scope over the case; return the case's branch (id, region, zone)."""
    if scope is None:
        raise TaskAccessDenied("No organisational scope for this caller.")
    branch = _case_branch(cur, case_id)
    if branch is None or not scope(*branch):
        raise TaskAccessDenied("This audit case is outside your scope.")
    return branch


def _require_owner_in_scope(branch: tuple, owner: str, owner_check: OwnerCheck | None) -> None:
    """Work may only go to an owner whose own scope covers the case's branch."""
    if owner_check is None or not owner_check(owner, *branch):
        raise TaskAccessDenied("The new owner is outside this audit case's scope.")


def create_task(conn, *, case_id: str, stage: str, owner_id: str, actor_id: str,
                scope: Scope | None, owner_check: OwnerCheck | None, due_at: datetime | None = None) -> str:
    owner = rules.require_owner(owner_id)
    actor = rules.require_owner(actor_id)
    if due_at is not None and due_at.tzinfo is None:
        raise rules.WorkflowRuleError("Due dates must be timezone-aware.")
    task_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        branch = _require_case_scope(cur, case_id, scope)
        _require_owner_in_scope(branch, owner, owner_check)
        cur.execute(
            "INSERT INTO workflow_tasks (task_id, audit_case_id, stage, owner_id, status, due_at, "
            "escalation_level, assigned_by) VALUES (%s, %s, %s, %s, 'OPEN', %s, 0, %s)",
            (task_id, case_id, stage, owner, due_at, actor),
        )
        cur.execute(
            "INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason, at) "
            "VALUES (%s, %s, 'NEW', 'OPEN', %s, '', clock_timestamp())",
            (str(uuid.uuid4()), task_id, actor),
        )
    return task_id


def reassign_task(conn, *, task_id: str, new_owner: str, actor_id: str, reason: str,
                  scope: Scope | None, owner_check: OwnerCheck | None) -> None:
    actor = rules.require_owner(actor_id)
    with conn.cursor() as cur:
        row = _lock_task(cur, task_id)
        branch = _require_case_scope(cur, row[1], scope)
        status, owner = row[4], row[3]
        target = rules.check_reassignment(owner, new_owner, status, reason)
        _require_owner_in_scope(branch, target, owner_check)
        cur.execute(
            "UPDATE workflow_tasks SET owner_id = %s, assigned_by = %s WHERE task_id = %s",
            (target, actor, task_id),
        )
        cur.execute(
            "INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason, at) "
            "VALUES (%s, %s, %s, 'REASSIGNED', %s, %s, clock_timestamp())",
            (str(uuid.uuid4()), task_id, status, actor, f"{owner} -> {target}: {reason.strip()}"),
        )


def escalate_task(conn, *, task_id: str, escalated_to: str, actor_id: str, reason: str,
                  scope: Scope | None, owner_check: OwnerCheck | None) -> int:
    actor = rules.require_owner(actor_id)
    with conn.cursor() as cur:
        row = _lock_task(cur, task_id)
        branch = _require_case_scope(cur, row[1], scope)
        status, level = row[4], row[6]
        new_level, target = rules.check_escalation(level, status, escalated_to, reason)
        _require_owner_in_scope(branch, target, owner_check)
        cur.execute(
            "INSERT INTO workflow_escalations (escalation_id, task_id, from_level, to_level, "
            "escalated_to, reason, actor_id, at) VALUES (%s, %s, %s, %s, %s, %s, %s, clock_timestamp())",
            (str(uuid.uuid4()), task_id, level, new_level, target, reason.strip(), actor),
        )
        cur.execute(
            "UPDATE workflow_tasks SET escalation_level = %s, status = 'ESCALATED', owner_id = %s, "
            "assigned_by = %s WHERE task_id = %s",
            (new_level, target, actor, task_id),
        )
        cur.execute(
            "INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason, at) "
            "VALUES (%s, %s, %s, 'ESCALATED', %s, %s, clock_timestamp())",
            (str(uuid.uuid4()), task_id, status, actor, reason.strip()),
        )
    return new_level


def close_task(conn, *, task_id: str, actor_id: str, scope: Scope | None) -> None:
    """Mark a task DONE. The task row stays; the transition is recorded."""
    actor = rules.require_owner(actor_id)
    with conn.cursor() as cur:
        row = _lock_task(cur, task_id)
        _require_case_scope(cur, row[1], scope)
        status = row[4]
        rules.check_close(status)
        cur.execute("UPDATE workflow_tasks SET status = 'DONE' WHERE task_id = %s", (task_id,))
        cur.execute(
            "INSERT INTO workflow_transitions (transition_id, task_id, from_state, to_state, actor_id, reason, at) "
            "VALUES (%s, %s, %s, 'DONE', %s, '', clock_timestamp())",
            (str(uuid.uuid4()), task_id, status, actor),
        )


def list_queue(conn, *, owner_id: str, now: datetime, include_closed: bool = False,
               viewer_id: str | None = None, scope: Scope | None = None) -> list[dict[str, Any]]:
    """Tasks for one owner, most overdue first, with their SLA state.

    When the viewer is not the owner, only tasks whose case is in the viewer's scope
    are returned. Owners always see their own tasks.
    """
    owner = rules.require_owner(owner_id)
    sql = f"SELECT {_TASK_COLUMNS} FROM workflow_tasks WHERE owner_id = %s"
    if not include_closed:
        sql += " AND status NOT IN ('DONE', 'CANCELLED')"
    sql += " ORDER BY due_at NULLS LAST, created_at"
    other_viewer = viewer_id is not None and viewer_id.strip().casefold() != owner.casefold()
    with conn.cursor() as cur:
        cur.execute(sql, (owner,))
        rows = cur.fetchall()
        if other_viewer:
            if scope is None:
                return []
            kept = []
            for r in rows:
                branch = _case_branch(cur, r[1])
                if branch is not None and scope(*branch):
                    kept.append(r)
            rows = kept
        items = [_row_to_dict(r, now) for r in rows]
    order = {"OVERDUE": 0, "DUE_SOON": 1, "ON_TRACK": 2, "NO_DUE_DATE": 3, "CLOSED": 4}
    items.sort(key=lambda t: order[t["sla_state"]])
    return items
