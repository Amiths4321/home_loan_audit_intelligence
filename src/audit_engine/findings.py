"""Audit finding record: the 13 mandatory fields, severity, and human-only decisions.

A finding is created by software as PENDING_HUMAN_REVIEW. Only a named human
checker, different from the maker, can accept/reject it or close it; software
actors are refused. Records are immutable: every transition returns a new record
with the previous state appended to its history, and nothing is deleted.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal

from src.audit_engine.loan_calc import (
    DISCREPANCY, NOT_VERIFIABLE, Verification, to_decimal,
)

SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")
REVIEW_STATUSES = ("PENDING_HUMAN_REVIEW", "ACCEPTED", "REJECTED", "NEEDS_MORE_EVIDENCE")
CLOSURE_STATUSES = ("OPEN", "CLOSED")
TERMINAL_REVIEW_STATUSES = ("ACCEPTED", "REJECTED")
_NAMESPACE = uuid.UUID("6f1d0c1e-2f55-4c1e-9a64-5d2b0c4a7e11")

# PROPOSED defaults (share of loan principal). They are NOT approved business thresholds.
DEFAULT_IMPACT_THRESHOLDS = (Decimal("5"), Decimal("1"), Decimal("0.1"))  # Critical, High, Medium cut-offs in %


class FindingError(ValueError):
    pass


@dataclass(frozen=True)
class Finding:
    finding_id: str
    loan_reference: str
    description: str
    severity: str
    financial_impact: Decimal | None
    audit_rule: str
    source_document: str
    page: int
    evidence: str
    confidence: float
    limitations: str
    corrective_action: str
    maker: str
    review_status: str = "PENDING_HUMAN_REVIEW"
    closure_status: str = "OPEN"
    reviewer: str = ""
    review_comment: str = ""
    history: tuple[tuple[str, str, str, str], ...] = field(default_factory=tuple)  # (when, actor, change, comment)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def severity_for_impact(impact: Decimal | None, principal, thresholds=DEFAULT_IMPACT_THRESHOLDS) -> str:
    """Map a financial impact to a severity (proposed thresholds; configurable)."""
    if impact is None:
        return "Medium"
    p = to_decimal(principal, "principal")
    if p <= 0:
        raise FindingError("principal must be positive to size an impact")
    share = abs(impact) / p * 100
    crit, high, med = thresholds
    return "Critical" if share >= crit else "High" if share >= high else "Medium" if share >= med else "Low"


def create_finding(*, loan_reference, description, severity, audit_rule, source_document, page, evidence,
                   confidence, limitations, corrective_action, maker, financial_impact=None) -> Finding:
    """Validate and create a finding. Missing mandatory content is rejected, not defaulted."""
    required = {
        "loan_reference": loan_reference, "description": description, "audit_rule": audit_rule,
        "source_document": source_document, "evidence": evidence, "limitations": limitations,
        "corrective_action": corrective_action, "maker": maker,
    }
    missing = [k for k, v in required.items() if not str(v or "").strip()]
    if missing:
        raise FindingError("missing mandatory field(s): " + ", ".join(missing))
    if severity not in SEVERITIES:
        raise FindingError(f"severity must be one of {SEVERITIES}")
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise FindingError("page must be a positive integer")
    if not 0 <= float(confidence) <= 1:
        raise FindingError("confidence must be between 0 and 1")
    impact = None if financial_impact is None else to_decimal(financial_impact, "financial impact")
    fid = str(uuid.uuid5(_NAMESPACE, f"{loan_reference}|{audit_rule}|{source_document}|{page}|{description}"))
    return Finding(fid, str(loan_reference).strip(), description.strip(), severity, impact, audit_rule.strip(),
                   source_document, page, evidence, float(confidence), limitations.strip(),
                   corrective_action.strip(), maker.strip(), history=((_now(), maker, "created", ""),))


def from_verification(v: Verification, *, loan_reference, principal, audit_rule, source_document, page,
                      maker, corrective_action="Obtain the lender's calculation and explain the difference.",
                      confidence=0.8) -> Finding | None:
    """Turn a verification into a finding. Acceptable differences give no finding (None);
    DISCREPANCY and NOT_VERIFIABLE always do (unreadable evidence is never a pass)."""
    if v.result == DISCREPANCY:
        impact = abs(v.difference)
        return create_finding(
            loan_reference=loan_reference, severity=severity_for_impact(impact, principal),
            description=f"{v.field}: extracted {v.extracted} differs from calculated {v.calculated} by {v.difference}",
            audit_rule=audit_rule, source_document=source_document, page=page,
            evidence=f"{v.evidence or ''} method={v.method}; tolerance={v.tolerance}",
            confidence=confidence, financial_impact=impact, maker=maker, corrective_action=corrective_action,
            limitations="Independent calculation assumes monthly reducing balance without day-count; "
                        "tolerances are proposed, not approved.",
        )
    if v.result == NOT_VERIFIABLE:
        return create_finding(
            loan_reference=loan_reference, severity="Medium",
            description=f"{v.field} could not be verified: {v.note or 'insufficient evidence'}",
            audit_rule=audit_rule, source_document=source_document, page=page,
            evidence=f"{v.evidence or ''} method={v.method}", confidence=0.5, maker=maker,
            corrective_action="Obtain a readable source document or the missing inputs and repeat the check.",
            limitations="Not verified - this is not a pass.",
        )
    return None


def review(finding: Finding, *, actor: str, actor_type: str, decision: str, comment: str) -> Finding:
    """Human checker decision. Software actors and the maker are refused."""
    if actor_type != "HUMAN":
        raise FindingError("only a human reviewer may decide a finding")
    if decision not in REVIEW_STATUSES or decision == "PENDING_HUMAN_REVIEW":
        raise FindingError("decision must be ACCEPTED, REJECTED or NEEDS_MORE_EVIDENCE")
    if not actor.strip() or actor.strip() == finding.maker:
        raise FindingError("maker-checker: the reviewer must be a different person from the maker")
    if not comment.strip():
        raise FindingError("a review comment is required")
    if finding.closure_status == "CLOSED":
        raise FindingError("a closed finding cannot be re-reviewed")
    if finding.review_status in TERMINAL_REVIEW_STATUSES:
        raise FindingError(
            f"a {finding.review_status} finding is final; corrections need a new superseding finding"
        )
    return replace(finding, review_status=decision, reviewer=actor.strip(), review_comment=comment.strip(),
                   history=finding.history + ((_now(), actor.strip(), f"review:{decision}", comment.strip()),))


def close(finding: Finding, *, actor: str, actor_type: str, comment: str) -> Finding:
    """Close an ACCEPTED finding (corrective action completed), by a human other than the maker."""
    if actor_type != "HUMAN":
        raise FindingError("only a human may close a finding")
    if finding.review_status != "ACCEPTED":
        raise FindingError("only an accepted finding can be closed")
    if actor.strip() == finding.maker:
        raise FindingError("maker-checker: the maker cannot close their own finding")
    if not comment.strip():
        raise FindingError("a closure comment is required")
    return replace(finding, closure_status="CLOSED",
                   history=finding.history + ((_now(), actor.strip(), "closed", comment.strip()),))


def resubmit(finding: Finding, *, actor: str, comment: str) -> Finding:
    """The maker returns a NEEDS_MORE_EVIDENCE finding for review once evidence is added."""
    if finding.review_status != "NEEDS_MORE_EVIDENCE":
        raise FindingError("only a finding that needs more evidence can be resubmitted")
    if actor.strip() != finding.maker:
        raise FindingError("only the maker may resubmit a finding")
    if not comment.strip():
        raise FindingError("a resubmission comment is required")
    return replace(finding, review_status="PENDING_HUMAN_REVIEW", reviewer="", review_comment="",
                   history=finding.history + ((_now(), actor.strip(), "resubmitted", comment.strip()),))
