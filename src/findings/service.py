"""Findings persistence service (SQLAlchemy). The only supported way to change findings.

Every mutation, in one transaction:
  1. lock the audit case (FOR SHARE) and the finding (FOR UPDATE), re-checking the
     caller's visibility under the lock;
  2. verify the stored content hash (fail closed on tampering);
  3. check permission, identity separation and the state machine;
  4. UPDATE ... WHERE lifecycle_version = :seen (compare-and-set);
  5. INSERT the matching audit_events row.
The caller commits. Database triggers repeat the key rules, and a deferred trigger
refuses to commit a lifecycle change that has no matching audit event.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Sequence

from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.audit_engine.loan_calc import LoanInputError, money, to_decimal
from src.audit_workflow import lifecycle
from src.db.models import (
    SEVERITY_VALUES, AuditCase, AuditEvent, AuditFinding, FindingEvidence, LoanDocument, LoanRecord, Branch,
)
from src.findings import access, integrity, state_machine as sm
from src.findings.access import FindingActor
from src.findings.errors import (
    AccessDenied, CaseLocked, ConcurrentModification, FindingNotFound, IntegrityFailure,
    InvalidTransition, ValidationFailure,
)
from src.security.rbac import Permission

LOCKED_CASE_STATUSES = frozenset({"Approved", "Under Review", "Submitted for Checker"})
_NAMESPACE = uuid.UUID("6f1d0c1e-2f55-4c1e-9a64-5d2b0c4a7e11")
LOCK_TIMEOUT = "5s"
_LIMITS = {"rule_id": 80, "description": 10000, "source_document_name": 255, "evidence": 20000,
           "limitations": 5000, "corrective_action": 5000, "comment": 5000}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class CalculationEvidence:
    """How a financial impact was calculated. impact = round_half_up(abs(difference), 2);
    the unrounded figures are preserved verbatim in an immutable evidence row."""
    method: str
    difference: Decimal                  # signed, unrounded: extracted - calculated
    extracted: Decimal | None = None
    calculated: Decimal | None = None
    tolerance: Decimal | None = None


@dataclass(frozen=True)
class NewFinding:
    audit_case_id: str
    rule_id: str
    description: str
    severity: str                        # "Critical" or "CRITICAL" (case-insensitive)
    source_document_name: str
    source_page: int
    evidence: str
    confidence: Any                      # 0..1, at most 3 decimals
    limitations: str
    corrective_action: str
    loan_record_id: str | None = None
    loan_reference: str | None = None    # defaults to the case's loan_reference
    source_document_id: str | None = None
    outcome: str = "EXCEPTION"
    requires_human_signoff: bool = True
    field_name: str | None = None
    extracted_value: str | None = None
    extraction_method: str | None = None
    calculation: CalculationEvidence | None = None


@dataclass(frozen=True)
class EvidenceInput:
    excerpt: str
    document_id: str | None = None
    page: int | None = None
    field_name: str | None = None
    extracted_value: str | None = None
    extraction_method: str | None = None


@dataclass
class FindingView:
    finding: AuditFinding
    evidence: list = field(default_factory=list)
    integrity_verified: bool = True
    integrity_problems: list = field(default_factory=list)


@dataclass
class CreateResult:
    finding: AuditFinding
    created: bool


# --------------------------------------------------------------------------- helpers
def translate_db_error(exc: DBAPIError) -> Exception:
    """Map a database error to a service error without leaking schema detail."""
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    message = getattr(getattr(orig, "diag", None), "message_primary", None) or str(orig)
    if code == "55P03":
        return ConcurrentModification("The finding is being changed by another request; retry")
    if code == "P0001":
        if "Case is locked" in message:
            return CaseLocked("Cannot add findings to a locked case")
        return InvalidTransition(message)
    if code in ("23514", "23503", "23505", "23502"):
        return ValidationFailure("Rejected by database integrity rules")
    return exc


def commit(session: Session) -> None:
    """Commit and translate deferred-constraint failures (e.g. missing audit event)."""
    try:
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        raise translate_db_error(exc)


def _flush(session: Session) -> None:
    try:
        session.flush()
    except DBAPIError as exc:
        raise translate_db_error(exc)


def _text(value, name: str, *, required=True, limit: int | None = None) -> str:
    s = "" if value is None else str(value).strip()
    if required and not s:
        raise ValidationFailure(f"{name} is required")
    if limit and len(s) > limit:
        raise ValidationFailure(f"{name} is too long (maximum {limit} characters)")
    return s


def _severity(value) -> str:
    s = str(value or "").strip().upper()
    if s not in SEVERITY_VALUES:
        raise ValidationFailure(f"severity must be one of {', '.join(SEVERITY_VALUES)}")
    return s


def _decimal(value, name: str) -> Decimal:
    try:
        return to_decimal(value, name)
    except (LoanInputError, InvalidOperation) as exc:
        raise ValidationFailure(str(exc))


def _set_lock_timeout(session: Session) -> None:
    session.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))


def _event(session: Session, actor: FindingActor, finding_id: str, action: str, outcome: str,
           details: dict, *, version: int | None = None, correlation_id: str | None = None) -> None:
    body = {**details, "actor_type": actor.actor_type, "actor_role": actor.role}
    if version is not None:
        body["lifecycle_version"] = version
    session.add(AuditEvent(
        event_id=str(uuid.uuid4()), actor_id=actor.user_id, action=action, resource_type="FINDING",
        resource_id=finding_id, outcome=outcome, correlation_id=correlation_id, details=body,
        created_at=_now(),
    ))


# --------------------------------------------------------------------------- loading
def _case(session: Session, case_id: str, *, share_lock=False) -> AuditCase | None:
    stmt = select(AuditCase).where(AuditCase.case_id == case_id)
    if share_lock:
        stmt = stmt.with_for_update(read=True)
    return session.scalar(stmt)


def _visible(session: Session, actor: FindingActor, finding_id: str, *, lock=False) -> AuditFinding | None:
    if not access.can_view_permission(actor):
        raise AccessDenied("Finding access not permitted")
    if actor.principal is None:                                  # UI: case-level entitlement
        stmt = select(AuditFinding).where(AuditFinding.finding_id == finding_id)
        if lock:
            stmt = stmt.with_for_update()
        finding = session.scalar(stmt.execution_options(populate_existing=True))
        if finding is None:
            return None
        case = _case(session, finding.audit_case_id)
        return finding if case is not None and access.can_view(actor, case=case, branch=None) else None
    stmt = access.scoped_findings_statement(actor).where(AuditFinding.finding_id == finding_id)
    if lock:
        stmt = stmt.with_for_update(of=AuditFinding)
    return session.scalar(stmt.execution_options(populate_existing=True))


def _lock_and_load(session: Session, actor: FindingActor, finding_id: str) -> AuditFinding:
    """Case FOR SHARE, then finding FOR UPDATE; visibility and integrity re-checked under the lock."""
    _set_lock_timeout(session)
    try:
        probe = _visible(session, actor, finding_id)
        if probe is None:
            raise FindingNotFound("Finding not found")
        _case(session, probe.audit_case_id, share_lock=True)
        finding = _visible(session, actor, finding_id, lock=True)
    except DBAPIError as exc:
        raise translate_db_error(exc)
    if finding is None:
        raise FindingNotFound("Finding not found")
    if not integrity.finding_is_intact(finding):
        raise IntegrityFailure("Stored finding no longer matches its integrity hash")
    return finding


def _cas_update(session: Session, finding: AuditFinding, values: dict) -> int:
    new_version = finding.lifecycle_version + 1
    try:
        result = session.execute(
            update(AuditFinding)
            .where(AuditFinding.finding_id == finding.finding_id,
                   AuditFinding.lifecycle_version == finding.lifecycle_version)
            .values(**values, lifecycle_version=new_version)
            .execution_options(synchronize_session=False)
        )
    except DBAPIError as exc:
        raise translate_db_error(exc)
    if result.rowcount != 1:
        raise ConcurrentModification("The finding was changed by another request; reload and retry")
    return new_version


def _view(session: Session, finding: AuditFinding) -> FindingView:
    items = list(session.scalars(
        select(FindingEvidence).where(FindingEvidence.finding_id == finding.finding_id)
        .order_by(FindingEvidence.created_at, FindingEvidence.evidence_id)))
    problems = []
    if not integrity.finding_is_intact(finding):
        problems.append("finding content hash mismatch")
    problems += [f"evidence {i.evidence_id} hash mismatch" for i in items if not integrity.evidence_is_intact(i)]
    return FindingView(finding, items, not problems, problems)


# --------------------------------------------------------------------------- reads
def get_finding(session: Session, actor: FindingActor, finding_id: str) -> FindingView:
    finding = _visible(session, actor, finding_id)
    if finding is None:
        raise FindingNotFound("Finding not found")
    return _view(session, finding)


def list_findings(session: Session, actor: FindingActor, *, audit_case_id: str | None = None,
                  limit: int = 100, offset: int = 0) -> list[FindingView]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValidationFailure("limit must be between 1 and 500")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValidationFailure("offset cannot be negative")
    if not access.can_view_permission(actor):
        raise AccessDenied("Finding access not permitted")
    if actor.principal is None:                                  # UI: must name a case it may see
        if not audit_case_id:
            raise ValidationFailure("audit_case_id is required")
        case = _case(session, audit_case_id)
        if case is None or not access.can_view(actor, case=case, branch=None):
            return []
        stmt = select(AuditFinding).where(AuditFinding.audit_case_id == audit_case_id)
    else:
        stmt = access.scoped_findings_statement(actor)
        if audit_case_id:
            stmt = stmt.where(AuditFinding.audit_case_id == audit_case_id)
    stmt = stmt.order_by(AuditFinding.created_at.desc(), AuditFinding.finding_id).limit(limit).offset(offset)
    return [_view(session, f) for f in session.scalars(stmt)]


def history(session: Session, actor: FindingActor, finding_id: str) -> list[AuditEvent]:
    if _visible(session, actor, finding_id) is None:
        raise FindingNotFound("Finding not found")
    return list(session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "FINDING", AuditEvent.resource_id == finding_id)
        .order_by(AuditEvent.created_at.asc(), AuditEvent.event_id.asc())))


def verify_integrity(session: Session, actor: FindingActor, finding_id: str) -> dict:
    view = get_finding(session, actor, finding_id)
    return {"finding_id": finding_id, "verified": view.integrity_verified, "problems": view.integrity_problems}


# --------------------------------------------------------------------------- create
def _evidence_row(finding_id: str, kind: str, created_by: str, **values) -> dict:
    row = {"evidence_id": str(uuid.uuid4()), "finding_id": finding_id, "kind": kind, "created_by": created_by,
           "created_at": _now(), "document_id": None, "document_sha256": None, "page": None, "field_name": None,
           "extracted_value": None, "excerpt": None, "extraction_method": None, "extraction_confidence": None,
           "calculation_method": None, "unrounded_extracted": None, "unrounded_calculated": None,
           "unrounded_difference": None, "rounding_mode": None, "rounding_scale": None, "tolerance": None}
    row.update(values)
    row["row_sha256"] = integrity.evidence_hash(row)
    return row


def _create(session: Session, actor: FindingActor, new: NewFinding, *,
            supersedes: str | None = None, supersede_reason: str | None = None,
            correlation_id: str | None = None) -> CreateResult:
    access.require(actor, Permission.CREATE_FINDING)
    _set_lock_timeout(session)
    case_id = _text(new.audit_case_id, "audit_case_id")
    try:
        case = _case(session, case_id, share_lock=True)
    except DBAPIError as exc:
        raise translate_db_error(exc)
    if case is None:
        raise FindingNotFound("Audit case not found")

    # Resolve the optional loan link first: its branch decides visibility.
    loan = branch = None
    if new.loan_record_id:
        loan = session.get(LoanRecord, new.loan_record_id)
        if loan is None:
            raise ValidationFailure("Loan record not found")
        if (case.loan_reference or "").strip().casefold() != loan.loan_id.strip().casefold():
            raise ValidationFailure("Loan record does not belong to this audit case")
        branch = session.get(Branch, loan.branch_id)
    # Software (rule engine) is authorised by CREATE_FINDING alone and has no view rights; humans
    # must also be entitled to see the case/branch they are filing against.
    if actor.actor_type != "SOFTWARE" and not access.can_view(actor, case=case, branch=branch):
        raise FindingNotFound("Audit case not found")           # no existence leak
    if case.status in LOCKED_CASE_STATUSES:
        raise CaseLocked("Cannot add findings to a locked case")

    loan_reference = _text(new.loan_reference or case.loan_reference, "loan_reference", limit=80)
    if loan is not None:
        loan_reference = loan.loan_id
    description = _text(new.description, "description", limit=_LIMITS["description"])
    rule_id = _text(new.rule_id, "rule_id", limit=_LIMITS["rule_id"])
    doc_name = _text(new.source_document_name, "source_document_name", limit=_LIMITS["source_document_name"])
    evidence_text = _text(new.evidence, "evidence", limit=_LIMITS["evidence"])
    limitations = _text(new.limitations, "limitations", limit=_LIMITS["limitations"])
    corrective = _text(new.corrective_action, "corrective_action", limit=_LIMITS["corrective_action"])
    page = new.source_page
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValidationFailure("source_page must be a positive integer")
    confidence = _decimal(new.confidence, "confidence")
    if not Decimal(0) <= confidence <= Decimal(1) or confidence != confidence.quantize(Decimal("0.001")):
        raise ValidationFailure("confidence must be between 0 and 1 with at most 3 decimals")
    severity = _severity(new.severity)

    document_sha = None
    if new.source_document_id:
        document = session.get(LoanDocument, new.source_document_id)
        if document is None:
            raise ValidationFailure("Source document not found")
        if loan is not None and document.loan_id != loan.loan_id:
            raise ValidationFailure("Source document belongs to a different loan")
        document_sha = document.sha256

    impact = None
    if new.calculation is not None:
        calc = new.calculation
        _text(calc.method, "calculation method", limit=200)
        difference = _decimal(calc.difference, "calculation difference")
        impact = money(abs(difference))                          # ROUND_HALF_UP to paise

    finding_id = str(uuid.uuid5(_NAMESPACE, "|".join(
        [case_id, loan_reference, rule_id, doc_name, str(page), description])))
    row = {
        "finding_id": finding_id, "audit_case_id": case_id, "loan_id": loan.loan_id if loan else None,
        "branch_id": loan.branch_id if loan else None, "loan_record_id": loan.loan_id if loan else None,
        "loan_reference": loan_reference, "rule_id": rule_id, "outcome": _text(new.outcome, "outcome", limit=30),
        "severity": severity, "observation": description,
        "requires_human_signoff": bool(new.requires_human_signoff), "source_document_id": new.source_document_id,
        "source_document_name": doc_name, "source_page": page, "evidence": evidence_text,
        "confidence": confidence, "limitations": limitations, "corrective_action": corrective,
        "financial_impact": impact, "created_by_id": actor.user_id, "created_by_type": actor.actor_type,
        "supersedes_finding_id": supersedes, "supersede_reason": supersede_reason,
    }
    sha = integrity.content_hash(row)
    stored = {**row, "content_sha256": sha, "review_status": "PENDING_HUMAN_REVIEW", "status": "OPEN",
              "closure_status": "OPEN", "lifecycle_version": 0, "created_at": _now()}
    try:
        inserted = session.execute(
            pg_insert(AuditFinding.__table__).values(**stored)
            .on_conflict_do_nothing(index_elements=["finding_id"]).returning(AuditFinding.finding_id)
        ).first()
    except DBAPIError as exc:
        raise translate_db_error(exc)
    if inserted is None:                                         # idempotent re-run, never an overwrite
        existing = session.scalar(select(AuditFinding).where(AuditFinding.finding_id == finding_id)
                                  .execution_options(populate_existing=True))
        if existing is None or existing.content_sha256 != sha:
            raise ValidationFailure("A finding with this identity already exists with different content")
        return CreateResult(existing, False)

    evidence_rows = [_evidence_row(
        finding_id, "EXTRACTION", actor.user_id, document_id=new.source_document_id, document_sha256=document_sha,
        page=page, field_name=new.field_name, extracted_value=new.extracted_value, excerpt=evidence_text,
        extraction_method=new.extraction_method or ("rule-engine" if not actor.is_human else "manual"))]
    if new.calculation is not None:
        c = new.calculation
        evidence_rows.append(_evidence_row(
            finding_id, "CALCULATION", actor.user_id, calculation_method=c.method.strip(),
            unrounded_extracted=c.extracted, unrounded_calculated=c.calculated, unrounded_difference=c.difference,
            rounding_mode="ROUND_HALF_UP", rounding_scale=2, tolerance=c.tolerance))
    try:
        session.execute(insert(FindingEvidence), evidence_rows)
    except DBAPIError as exc:
        raise translate_db_error(exc)
    _event(session, actor, finding_id, "FINDING_CREATED", "CREATED",
           {"audit_case_id": case_id, "rule_id": rule_id, "severity": severity, "content_sha256": sha,
            "loan_record_id": row["loan_record_id"], "supersedes": supersedes}, version=0,
           correlation_id=correlation_id)
    _flush(session)
    return CreateResult(session.scalar(select(AuditFinding).where(AuditFinding.finding_id == finding_id)
                                       .execution_options(populate_existing=True)), True)


def create_finding(session: Session, actor: FindingActor, new: NewFinding, *,
                   correlation_id: str | None = None) -> CreateResult:
    return _create(session, actor, new, correlation_id=correlation_id)


def supersede_finding(session: Session, actor: FindingActor, original_id: str, new: NewFinding, *,
                      reason: str, correlation_id: str | None = None) -> CreateResult:
    """Record a correction as a NEW finding linked to the (untouched) original."""
    access.require(actor, Permission.CREATE_FINDING)
    access.require_human(actor, "supersede a finding")
    reason = _text(reason, "supersede reason", limit=_LIMITS["comment"])
    original = _lock_and_load(session, actor, original_id)
    if original.review_status not in sm.TERMINAL_REVIEW:
        raise InvalidTransition("Only a reviewed (accepted or rejected) finding can be superseded")
    if new.audit_case_id != original.audit_case_id:
        raise ValidationFailure("A superseding finding must belong to the same audit case")
    result = _create(session, actor, new, supersedes=original.finding_id, supersede_reason=reason,
                     correlation_id=correlation_id)
    if result.created:
        _event(session, actor, original.finding_id, "FINDING_SUPERSEDED", "RECORDED",
               {"superseded_by": result.finding.finding_id, "reason": reason}, correlation_id=correlation_id)
        _flush(session)
    return result


# --------------------------------------------------------------------------- evidence
def add_evidence(session: Session, actor: FindingActor, finding_id: str, item: EvidenceInput, *,
                 correlation_id: str | None = None) -> FindingEvidence:
    """Append evidence (never edits existing rows). Only the creator, only while the finding
    awaits review or more evidence."""
    finding = _lock_and_load(session, actor, finding_id)
    access.require(actor, Permission.CREATE_FINDING)
    if actor.user_id != finding.created_by_id:
        raise AccessDenied("Only the creator may add evidence to a finding")
    if finding.closure_status == "CLOSED" or finding.review_status not in ("PENDING_HUMAN_REVIEW", "NEEDS_MORE_EVIDENCE"):
        raise InvalidTransition("Evidence can only be added while a finding awaits review or more evidence")
    document_sha = None
    if item.document_id:
        document = session.get(LoanDocument, item.document_id)
        if document is None:
            raise ValidationFailure("Source document not found")
        document_sha = document.sha256
    if item.page is not None and (isinstance(item.page, bool) or not isinstance(item.page, int) or item.page < 1):
        raise ValidationFailure("page must be a positive integer")
    row = _evidence_row(finding_id, "EXTRACTION", actor.user_id, document_id=item.document_id,
                        document_sha256=document_sha, page=item.page, field_name=item.field_name,
                        extracted_value=item.extracted_value,
                        excerpt=_text(item.excerpt, "excerpt", limit=_LIMITS["evidence"]),
                        extraction_method=item.extraction_method or "manual")
    try:
        session.execute(insert(FindingEvidence), [row])
    except DBAPIError as exc:
        raise translate_db_error(exc)
    _event(session, actor, finding_id, "FINDING_EVIDENCE_ADDED", "ADDED",
           {"evidence_id": row["evidence_id"], "row_sha256": row["row_sha256"]}, correlation_id=correlation_id)
    _flush(session)
    return session.get(FindingEvidence, row["evidence_id"])


# --------------------------------------------------------------------------- review dimension
def triage(session: Session, actor: FindingActor, finding_id: str, decision: str, comment: str, *,
           correlation_id: str | None = None) -> AuditFinding:
    """Human reviewer decision: ACCEPTED, REJECTED or NEEDS_MORE_EVIDENCE."""
    access.require(actor, Permission.REVIEW_FINDING)
    access.require_human(actor, "review a finding")
    comment = _text(comment, "review comment", limit=_LIMITS["comment"])
    finding = _lock_and_load(session, actor, finding_id)
    if actor.user_id == finding.created_by_id:
        raise AccessDenied("Maker-checker: the reviewer must be a different person from the creator")
    target = sm.next_review_status(finding.review_status, finding.closure_status, decision)
    now = _now()
    version = _cas_update(session, finding, {"review_status": target, "reviewer_id": actor.user_id,
                                             "review_comment": comment, "reviewed_at": now})
    _event(session, actor, finding_id, "FINDING_TRIAGE", target,
           {"previous_review_status": finding.review_status, "new_review_status": target, "comment": comment},
           version=version, correlation_id=correlation_id)
    _flush(session)
    session.refresh(finding)
    return finding


def resubmit(session: Session, actor: FindingActor, finding_id: str, comment: str, *,
             correlation_id: str | None = None) -> AuditFinding:
    """The creator returns a NEEDS_MORE_EVIDENCE finding for review after adding evidence."""
    access.require(actor, Permission.CREATE_FINDING)
    comment = _text(comment, "resubmission comment", limit=_LIMITS["comment"])
    finding = _lock_and_load(session, actor, finding_id)
    if actor.user_id != finding.created_by_id:
        raise AccessDenied("Only the creator may resubmit a finding")
    target = sm.next_review_status(finding.review_status, finding.closure_status, "RESUBMIT")
    newer = session.scalar(select(FindingEvidence.evidence_id).where(
        FindingEvidence.finding_id == finding_id, FindingEvidence.created_at > finding.reviewed_at).limit(1))
    if newer is None:
        raise InvalidTransition("Add new evidence before resubmitting the finding")
    previous = {"reviewer_id": finding.reviewer_id, "review_comment": finding.review_comment}
    version = _cas_update(session, finding, {"review_status": target, "reviewer_id": None,
                                             "review_comment": None, "reviewed_at": None})
    _event(session, actor, finding_id, "FINDING_RESUBMITTED", target,
           {"previous_review_status": finding.review_status, "new_review_status": target, "comment": comment,
            "previous_review": previous}, version=version, correlation_id=correlation_id)
    _flush(session)
    session.refresh(finding)
    return finding


# --------------------------------------------------------------------------- workflow dimension
def respond(session: Session, actor: FindingActor, finding_id: str, response: str, *,
            correlation_id: str | None = None) -> AuditFinding:
    """Branch response (ACCEPTED findings only). A response never closes a finding."""
    access.require(actor, Permission.RESPOND_TO_FINDING)
    access.require_human(actor, "respond to a finding")
    response = _text(response, "response", limit=10000)
    finding = _lock_and_load(session, actor, finding_id)
    target = sm.next_workflow_status(finding.review_status, finding.status, "RESPOND")
    try:
        lifecycle.validate_maker_response(finding.status, lifecycle.WorkflowActor(actor.user_id, actor.role), response)
    except PermissionError as exc:
        raise AccessDenied(str(exc))
    except ValueError as exc:
        raise InvalidTransition(str(exc))
    version = _cas_update(session, finding, {"status": target, "last_responder_id": actor.user_id})
    _event(session, actor, finding_id, "FINDING_RESPONSE", "SUBMITTED",
           {"response": response, "previous_status": finding.status, "new_status": target},
           version=version, correlation_id=correlation_id)
    _flush(session)
    session.refresh(finding)
    return finding


def checker_decision(session: Session, actor: FindingActor, finding_id: str, decision: str, remarks: str, *,
                     correlation_id: str | None = None) -> AuditFinding:
    """Checker action on a responded finding: RETURN, CLOSE or REOPEN."""
    if decision not in sm.WORKFLOW_ACTIONS or decision == "RESPOND":
        raise InvalidTransition("Unsupported finding decision")
    access.require(actor, Permission.REVIEW_FINDING)
    if decision == "CLOSE":
        access.require(actor, Permission.CLOSE_FINDING)
    access.require_human(actor, "decide on a finding")
    remarks = _text(remarks, "remarks", limit=_LIMITS["comment"])
    finding = _lock_and_load(session, actor, finding_id)
    target = sm.next_workflow_status(finding.review_status, finding.status, decision)
    try:
        lifecycle.validate_checker_decision(finding.status, lifecycle.WorkflowActor(actor.user_id, actor.role),
                                            decision, last_maker_id=finding.last_responder_id)
    except PermissionError as exc:
        raise AccessDenied(str(exc))
    except ValueError as exc:
        raise InvalidTransition(str(exc))
    if decision in ("CLOSE", "REOPEN") and actor.user_id == finding.created_by_id:
        raise AccessDenied("Maker-checker: the creator of a finding cannot close or reopen it")
    now = _now()
    if decision == "CLOSE":
        values = {"status": target, "closure_status": "CLOSED", "closed_by_id": actor.user_id,
                  "closed_at": now, "closure_comment": remarks}
    elif decision == "REOPEN":
        values = {"status": target, "closure_status": "OPEN", "closed_by_id": None, "closed_at": None,
                  "closure_comment": None}
    else:
        values = {"status": target}
    version = _cas_update(session, finding, values)
    _event(session, actor, finding_id, "FINDING_REVIEW", decision,
           {"remarks": remarks, "previous_status": finding.status, "new_status": target},
           version=version, correlation_id=correlation_id)
    _flush(session)
    session.refresh(finding)
    return finding
