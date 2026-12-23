"""Workflow task API: assignment, reassignment, due dates, SLA queue and escalation.

Business rules live in src.workflow.tasks; the database writes live in
src.workflow.task_service. This module authenticates, checks permissions, runs the
service on the request's session and maps errors to HTTP status codes.

Permissions: changing tasks (create, reassign, escalate) needs REVIEW_FINDING, the
permission auditors and checkers already hold. Any role with branch view can read
its own queue; reading another owner's queue also needs REVIEW_FINDING.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security import demo_auth
from src.security.demo_roles import owner_check_from_users
from src.security.rbac import Permission, Principal, has_permission, is_within_scope
from src.workflow import task_service as svc
from src.workflow import tasks as rules

router = APIRouter(prefix="/api/v1/workflow/tasks", tags=["Workflow"])


class CreateTaskBody(BaseModel):
    audit_case_id: str = Field(min_length=1, max_length=128)
    stage: str = Field(min_length=1, max_length=40)
    owner_id: str = Field(min_length=1, max_length=120)
    due_at: datetime | None = None


class ReassignBody(BaseModel):
    new_owner: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=5000)


class EscalateBody(BaseModel):
    escalated_to: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=5000)


def _require_change_rights(principal: Principal) -> None:
    if not has_permission(principal, Permission.REVIEW_FINDING):
        raise HTTPException(status_code=403, detail="Insufficient permission")


def _scope(principal: Principal):
    """Organisational scope for this caller, using the same rule as the rest of the API."""
    return lambda branch_id, region_id, zone_id: is_within_scope(
        principal, branch_id=branch_id, region_id=region_id, zone_id=zone_id)


def _owner_check():
    """New owners must be known demo users whose own scope covers the case (demo stopgap)."""
    return owner_check_from_users(demo_auth.load_users())


def _raw(db: Session):
    """The psycopg connection behind the request session, so both share one transaction."""
    return db.connection().connection.dbapi_connection


def _run(db: Session, fn):
    try:
        result = fn()
        db.commit()
        return result
    except rules.TaskNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except svc.TaskAccessDenied as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc))
    except rules.WorkflowRuleError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except psycopg.errors.CheckViolation:
        db.rollback()
        raise HTTPException(status_code=422, detail="The change breaks a workflow rule.")


@router.post("", status_code=201)
def create_task(body: CreateTaskBody, principal: Principal = Depends(get_current_principal),
                db: Session = Depends(get_db)):
    _require_change_rights(principal)
    due = body.due_at
    if due is not None and due.tzinfo is None:
        raise HTTPException(status_code=422, detail="Due dates must include a timezone.")
    task_id = _run(db, lambda: svc.create_task(
        _raw(db), case_id=body.audit_case_id, stage=body.stage, owner_id=body.owner_id,
        actor_id=principal.user_id, scope=_scope(principal), owner_check=_owner_check(), due_at=due))
    return {"task_id": task_id, "owner_id": body.owner_id, "status": "OPEN"}


@router.get("/queue")
def task_queue(owner_id: str | None = None, include_closed: bool = False,
               principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    target = owner_id or principal.user_id
    if target != principal.user_id and not has_permission(principal, Permission.REVIEW_FINDING):
        raise HTTPException(status_code=403, detail="Insufficient permission")
    now = datetime.now(timezone.utc)
    try:
        items = svc.list_queue(_raw(db), owner_id=target, now=now, include_closed=include_closed,
                               viewer_id=principal.user_id, scope=_scope(principal))
    except rules.WorkflowRuleError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    db.rollback()  # read-only: release the transaction
    return {"owner_id": target, "as_of": now.isoformat(), "tasks": [_out(t) for t in items]}


@router.post("/{task_id}/reassign")
def reassign_task(task_id: str, body: ReassignBody, principal: Principal = Depends(get_current_principal),
                  db: Session = Depends(get_db)):
    _require_change_rights(principal)
    _run(db, lambda: svc.reassign_task(_raw(db), task_id=task_id, new_owner=body.new_owner,
                                       actor_id=principal.user_id, reason=body.reason,
                                       scope=_scope(principal), owner_check=_owner_check()))
    return {"task_id": task_id, "owner_id": body.new_owner.strip()}


@router.post("/{task_id}/escalate")
def escalate_task(task_id: str, body: EscalateBody, principal: Principal = Depends(get_current_principal),
                  db: Session = Depends(get_db)):
    _require_change_rights(principal)
    level = _run(db, lambda: svc.escalate_task(_raw(db), task_id=task_id, escalated_to=body.escalated_to,
                                               actor_id=principal.user_id, reason=body.reason,
                                               scope=_scope(principal), owner_check=_owner_check()))
    return {"task_id": task_id, "escalation_level": level, "owner_id": body.escalated_to.strip(),
            "status": "ESCALATED"}


@router.post("/{task_id}/close")
def close_task(task_id: str, principal: Principal = Depends(get_current_principal),
               db: Session = Depends(get_db)):
    _require_change_rights(principal)
    _run(db, lambda: svc.close_task(_raw(db), task_id=task_id, actor_id=principal.user_id,
                                    scope=_scope(principal)))
    return {"task_id": task_id, "status": "DONE"}


def _out(t: dict) -> dict:
    return {**t, "due_at": t["due_at"].isoformat() if t["due_at"] else None,
            "created_at": t["created_at"].isoformat() if t["created_at"] else None}
