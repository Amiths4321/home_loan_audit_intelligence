"""Findings API: creation, review (triage), branch response, checker decisions, evidence,
supersession, history and integrity verification.

All business rules live in src.findings.service (state machine, maker-checker separation,
case locking, access policy); this module only authenticates, validates payload shape,
calls the service and maps service errors to HTTP status codes. Errors never echo
internal detail beyond the service's own safe messages.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.db.session import get_db
from src.findings import service as svc
from src.findings.access import actor_from_principal
from src.findings.errors import (
    AccessDenied, CaseLocked, ConcurrentModification, FindingNotFound, FindingServiceError,
    IntegrityFailure, InvalidTransition, ValidationFailure,
)
from src.security.auth import get_current_principal
from src.security.rbac import Principal

router = APIRouter(prefix="/api/v1/findings", tags=["Finding Workflow"])

_STATUS = {FindingNotFound: 404, AccessDenied: 403, InvalidTransition: 409, CaseLocked: 409,
           ConcurrentModification: 409, ValidationFailure: 422, IntegrityFailure: 500}


def _http(exc: FindingServiceError) -> HTTPException:
    code = next((c for t, c in _STATUS.items() if isinstance(exc, t)), 400)
    detail = "Finding integrity check failed" if isinstance(exc, IntegrityFailure) else str(exc)
    return HTTPException(status_code=code, detail=detail)


def _run(db: Session, fn):
    """Run a service call, commit with deferred-constraint translation, map errors."""
    try:
        result = fn()
        svc.commit(db)
        return result
    except FindingServiceError as exc:
        db.rollback()
        raise _http(exc)


def _read(db: Session, fn):
    try:
        return fn()
    except FindingServiceError as exc:
        db.rollback()
        raise _http(exc)


def _cid(request: Request) -> str | None:
    value = request.headers.get("X-Correlation-ID")
    return value[:128] if value else None


# ----------------------------------------------------------------------------- bodies
class MakerResponseBody(BaseModel):
    response: str = Field(min_length=1, max_length=10000)


class CheckerDecisionBody(BaseModel):
    decision: Literal["RETURN", "CLOSE", "REOPEN"]
    remarks: str = Field(min_length=1, max_length=5000)


class TriageBody(BaseModel):
    decision: Literal["ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE"]
    comment: str = Field(min_length=1, max_length=5000)


class CommentBody(BaseModel):
    comment: str = Field(min_length=1, max_length=5000)


class CalculationBody(BaseModel):
    method: str = Field(min_length=1, max_length=200)
    difference: Decimal
    extracted: Decimal | None = None
    calculated: Decimal | None = None
    tolerance: Decimal | None = None


class NewFindingBody(BaseModel):
    audit_case_id: str = Field(min_length=1, max_length=128)
    rule_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=5000)
    severity: Literal["Critical", "High", "Medium", "Low", "Informational",
                      "CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL"]
    source_document_name: str = Field(min_length=1, max_length=500)
    source_page: int = Field(ge=1, le=100000)
    evidence: str = Field(min_length=1, max_length=5000)
    confidence: Decimal = Field(ge=0, le=1, decimal_places=3)
    limitations: str = Field(min_length=1, max_length=5000)
    corrective_action: str = Field(min_length=1, max_length=5000)
    loan_record_id: str | None = Field(default=None, max_length=128)
    source_document_id: str | None = Field(default=None, max_length=128)
    field_name: str | None = Field(default=None, max_length=200)
    extracted_value: str | None = Field(default=None, max_length=2000)
    extraction_method: str | None = Field(default=None, max_length=200)
    calculation: CalculationBody | None = None

    def to_service(self) -> svc.NewFinding:
        data = self.model_dump()
        calc = data.pop("calculation")
        return svc.NewFinding(**data, calculation=svc.CalculationEvidence(**calc) if calc else None)


class SupersedeBody(BaseModel):
    reason: str = Field(min_length=1, max_length=5000)
    finding: NewFindingBody


class EvidenceBody(BaseModel):
    excerpt: str = Field(min_length=1, max_length=5000)
    document_id: str | None = Field(default=None, max_length=128)
    page: int | None = Field(default=None, ge=1, le=100000)
    field_name: str | None = Field(default=None, max_length=200)
    extracted_value: str | None = Field(default=None, max_length=2000)
    extraction_method: str | None = Field(default=None, max_length=200)


# ----------------------------------------------------------------------------- output
def _iso(value):
    return value.isoformat() if value is not None else None


def _dec(value):
    return str(value) if value is not None else None


def _evidence_out(e) -> dict:
    return {"evidence_id": e.evidence_id, "kind": e.kind, "document_id": e.document_id, "page": e.page,
            "field_name": e.field_name, "excerpt": e.excerpt, "extracted_value": e.extracted_value,
            "extraction_method": e.extraction_method, "calculation_method": e.calculation_method,
            "unrounded_extracted": _dec(e.unrounded_extracted), "unrounded_calculated": _dec(e.unrounded_calculated),
            "unrounded_difference": _dec(e.unrounded_difference), "rounding_mode": e.rounding_mode,
            "rounding_scale": e.rounding_scale, "tolerance": _dec(e.tolerance),
            "created_by": e.created_by, "created_at": _iso(e.created_at)}


def _finding_out(view: svc.FindingView) -> dict:
    f = view.finding
    return {
        "finding_id": f.finding_id, "audit_case_id": f.audit_case_id, "loan_record_id": f.loan_record_id,
        "loan_reference": f.loan_reference, "rule_id": f.rule_id, "description": f.observation,
        "severity": f.severity, "review_status": f.review_status, "status": f.status,
        "closure_status": f.closure_status, "source_document_name": f.source_document_name,
        "source_page": f.source_page, "evidence": f.evidence, "confidence": _dec(f.confidence),
        "limitations": f.limitations, "corrective_action": f.corrective_action,
        "financial_impact": _dec(f.financial_impact), "created_by_id": f.created_by_id,
        "created_by_type": f.created_by_type, "created_at": _iso(f.created_at),
        "reviewer_id": f.reviewer_id, "review_comment": f.review_comment, "reviewed_at": _iso(f.reviewed_at),
        "closed_by_id": f.closed_by_id, "closed_at": _iso(f.closed_at), "supersedes_finding_id": f.supersedes_finding_id,
        "content_sha256": f.content_sha256, "lifecycle_version": f.lifecycle_version,
        "integrity_verified": view.integrity_verified, "evidence_items": [_evidence_out(e) for e in view.evidence],
    }


# ----------------------------------------------------------------------------- routes
@router.post("", status_code=201)
def create_finding(body: NewFindingBody, request: Request,
                   principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    def go():
        result = svc.create_finding(db, actor, body.to_service(), correlation_id=_cid(request))
        svc.commit(db)
        return svc.get_finding(db, actor, result.finding.finding_id), result.created
    try:
        view, created = go()
    except FindingServiceError as exc:
        db.rollback()
        raise _http(exc)
    return {"created": created, **_finding_out(view)}


@router.get("")
def list_findings(audit_case_id: str | None = None, limit: int = 100, offset: int = 0,
                  principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    views = _read(db, lambda: svc.list_findings(db, actor, audit_case_id=audit_case_id, limit=limit, offset=offset))
    return {"findings": [_finding_out(v) for v in views]}


@router.get("/{finding_id}")
def get_finding(finding_id: str, principal: Principal = Depends(get_current_principal),
                db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    return _finding_out(_read(db, lambda: svc.get_finding(db, actor, finding_id)))


@router.post("/{finding_id}/triage")
def triage_finding(finding_id: str, body: TriageBody, request: Request,
                   principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    f = _run(db, lambda: svc.triage(db, actor, finding_id, body.decision, body.comment, correlation_id=_cid(request)))
    return {"finding_id": finding_id, "review_status": f.review_status, "decision": body.decision}


@router.post("/{finding_id}/resubmit")
def resubmit_finding(finding_id: str, body: CommentBody, request: Request,
                     principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    f = _run(db, lambda: svc.resubmit(db, actor, finding_id, body.comment, correlation_id=_cid(request)))
    return {"finding_id": finding_id, "review_status": f.review_status}


@router.post("/{finding_id}/evidence", status_code=201)
def add_finding_evidence(finding_id: str, body: EvidenceBody, request: Request,
                         principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    row = _run(db, lambda: svc.add_evidence(db, actor, finding_id, svc.EvidenceInput(**body.model_dump()),
                                            correlation_id=_cid(request)))
    return {"finding_id": finding_id, "evidence_id": row.evidence_id}


@router.post("/{finding_id}/supersede", status_code=201)
def supersede(finding_id: str, body: SupersedeBody, request: Request,
              principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    def go():
        result = svc.supersede_finding(db, actor, finding_id, body.finding.to_service(), reason=body.reason,
                                       correlation_id=_cid(request))
        svc.commit(db)
        return svc.get_finding(db, actor, result.finding.finding_id)
    try:
        view = go()
    except FindingServiceError as exc:
        db.rollback()
        raise _http(exc)
    return _finding_out(view)


@router.post("/{finding_id}/responses", status_code=201)
def submit_finding_response(finding_id: str, body: MakerResponseBody, request: Request,
                            principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    f = _run(db, lambda: svc.respond(db, actor, finding_id, body.response, correlation_id=_cid(request)))
    return {"finding_id": finding_id, "status": f.status,
            "message": "Response submitted for independent checker review"}


@router.post("/{finding_id}/review")
def review_finding(finding_id: str, body: CheckerDecisionBody, request: Request,
                   principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    f = _run(db, lambda: svc.checker_decision(db, actor, finding_id, body.decision, body.remarks,
                                              correlation_id=_cid(request)))
    return {"finding_id": finding_id, "status": f.status, "decision": body.decision}


@router.get("/{finding_id}/history")
def get_finding_history(finding_id: str, principal: Principal = Depends(get_current_principal),
                        db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    events = _read(db, lambda: svc.history(db, actor, finding_id))
    return {"finding_id": finding_id,
            "events": [{"actor_id": e.actor_id, "action": e.action, "outcome": e.outcome,
                        "details": e.details, "created_at": e.created_at.isoformat()} for e in events]}


@router.get("/{finding_id}/integrity")
def verify_finding_integrity(finding_id: str, principal: Principal = Depends(get_current_principal),
                             db: Session = Depends(get_db)):
    actor = actor_from_principal(principal)
    return _read(db, lambda: svc.verify_integrity(db, actor, finding_id))
