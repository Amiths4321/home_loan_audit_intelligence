"""Finding maker-checker API routes.

Workflow history is stored as AuditEvent rows. The existing AuditFinding schema is
used without destructive changes. Production deployments should migrate to a
dedicated immutable workflow-history store under bank change control.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import AuditEvent, AuditFinding, Branch, LoanRecord
from src.db.repository import scoped_loan_statement
from src.db.session import get_db
from src.security.auth import get_current_principal
from src.security.rbac import Permission, Principal, UserRole, assert_permission
from src.audit_workflow.lifecycle import (
    WorkflowActor, validate_checker_decision, validate_maker_response,
)

router = APIRouter(prefix="/api/v1/findings", tags=["Finding Workflow"])

class MakerResponseBody(BaseModel):
    response: str = Field(min_length=1, max_length=10000)

class CheckerDecisionBody(BaseModel):
    decision: Literal["RETURN", "CLOSE", "REOPEN"]
    remarks: str = Field(min_length=1, max_length=5000)

def _finding_and_scope(db: Session, finding_id: str, principal: Principal):
    stmt = (
        select(AuditFinding, LoanRecord, Branch)
        .join(LoanRecord, AuditFinding.loan_id == LoanRecord.loan_id)
        .join(Branch, LoanRecord.branch_id == Branch.branch_id)
        .where(AuditFinding.finding_id == finding_id)
    )
    row = db.execute(stmt).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    finding, loan, branch = row
    try:
        scoped_loan_statement(principal).where(LoanRecord.loan_id == loan.loan_id)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Insufficient permission")
    scoped = db.scalar(
        scoped_loan_statement(principal).where(LoanRecord.loan_id == loan.loan_id)
    )
    if scoped is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    return finding, loan, branch

def _events(db: Session, finding_id: str, action: str | None = None):
    stmt = select(AuditEvent).where(
        AuditEvent.resource_type == "FINDING",
        AuditEvent.resource_id == finding_id,
    ).order_by(AuditEvent.created_at.asc(), AuditEvent.event_id.asc())
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    return list(db.scalars(stmt).all())

def _record(db: Session, principal: Principal, finding_id: str, action: str,
            outcome: str, details: dict, correlation_id: str | None):
    db.add(AuditEvent(
        event_id=str(uuid4()), actor_id=principal.user_id, action=action,
        resource_type="FINDING", resource_id=finding_id, outcome=outcome,
        correlation_id=correlation_id, details=details,
        created_at=datetime.now(timezone.utc),
    ))

@router.post("/{finding_id}/responses", status_code=201)
def submit_finding_response(
    finding_id: str, body: MakerResponseBody, request: Request,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    try:
        assert_permission(principal, Permission.RESPOND_TO_FINDING)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Finding response not permitted")
    finding, _, _ = _finding_and_scope(db, finding_id, principal)
    try:
        new_status = validate_maker_response(
            finding.status, WorkflowActor(principal.user_id, principal.role.value), body.response
        )
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=403 if isinstance(exc, PermissionError) else 409, detail=str(exc))
    finding.status = new_status
    _record(db, principal, finding_id, "FINDING_RESPONSE", "SUBMITTED",
            {"response": body.response.strip()}, request.headers.get("X-Correlation-ID"))
    db.commit()
    return {"finding_id": finding_id, "status": finding.status, "message": "Response submitted for independent checker review"}

@router.post("/{finding_id}/review")
def review_finding(
    finding_id: str, body: CheckerDecisionBody, request: Request,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    try:
        assert_permission(principal, Permission.REVIEW_FINDING)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Finding review not permitted")
    finding, _, _ = _finding_and_scope(db, finding_id, principal)
    responses = _events(db, finding_id, "FINDING_RESPONSE")
    last_maker_id = responses[-1].actor_id if responses else None
    try:
        new_status = validate_checker_decision(
            finding.status, WorkflowActor(principal.user_id, principal.role.value),
            body.decision, last_maker_id=last_maker_id,
        )
        if body.decision == "CLOSE":
            assert_permission(principal, Permission.CLOSE_FINDING)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    previous_status = finding.status
    finding.status = new_status
    _record(db, principal, finding_id, "FINDING_REVIEW", body.decision,
            {"remarks": body.remarks.strip(), "previous_status": previous_status,
             "new_status": new_status}, request.headers.get("X-Correlation-ID"))
    db.commit()
    return {"finding_id": finding_id, "status": new_status, "decision": body.decision}

@router.get("/{finding_id}/history")
def get_finding_history(
    finding_id: str,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    try:
        assert_permission(principal, Permission.VIEW_BRANCH)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Finding history not permitted")
    _finding_and_scope(db, finding_id, principal)
    return {
        "finding_id": finding_id,
        "events": [
            {"actor_id": event.actor_id, "action": event.action, "outcome": event.outcome,
             "details": event.details, "created_at": event.created_at.isoformat()}
            for event in _events(db, finding_id)
        ],
    }
