"""Database-backed, fail-closed MIS queries.

All organizational scope predicates are applied in SQL before rows are returned.
Never pass untrusted organization identifiers as a substitute for Principal scope.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from src.db.models import AuditCase, AuditFinding, Branch
from src.findings.access import actor_from_principal
from src.security.rbac import (
    Principal, UserRole, Permission, assert_permission
)


def scoped_finding_statement(principal: Principal):
    """Return a finding query constrained by the trusted Principal.

    Branch is an OUTER join: a finding without a loan link has no branch, so it can never
    match a zone/region/branch predicate. Such loan-less findings are returned only to
    global roles and to the owner (maker / assignee) of the finding's audit case; there is
    no zonal/regional fallback for them.
    """
    stmt = (select(AuditFinding, Branch)
            .join(AuditCase, AuditCase.case_id == AuditFinding.audit_case_id)
            .outerjoin(Branch, AuditFinding.branch_id == Branch.branch_id))

    if principal.role == UserRole.HERON_DEVELOPER:
        assert_permission(principal, Permission.VIEW_ALL_DATA)
        return stmt

    if principal.role == UserRole.NATIONAL_ADMIN:
        assert_permission(principal, Permission.VIEW_NATIONAL)
        return stmt

    if principal.role == UserRole.ZONAL_AUDITOR:
        assert_permission(principal, Permission.VIEW_ZONE)
        in_scope = Branch.zone_id == principal.org_unit_id
    elif principal.role == UserRole.REGIONAL_AUDITOR:
        assert_permission(principal, Permission.VIEW_REGION)
        in_scope = Branch.region_id == principal.org_unit_id
    elif principal.role in {UserRole.BRANCH_MAKER, UserRole.AUDIT_CHECKER}:
        assert_permission(principal, Permission.VIEW_BRANCH)
        in_scope = Branch.branch_id == principal.org_unit_id
    else:
        raise PermissionError("No MIS scope policy configured for this role")

    names = sorted(actor_from_principal(principal).names)
    owner = false() if not names else or_(
        func.lower(func.btrim(func.coalesce(AuditCase.maker, ""))).in_(names),
        func.lower(func.btrim(func.coalesce(AuditCase.assigned_to, ""))).in_(names),
    )
    return stmt.where(or_(and_(AuditFinding.branch_id.is_not(None), in_scope),
                          and_(AuditFinding.branch_id.is_(None), owner)))


def fetch_authorized_findings(
    db: Session,
    principal: Principal,
    *,
    branch_id: str | None = None,
    region_id: str | None = None,
    zone_id: str | None = None,
    status: str | None = None,
    outcome: str | None = None,
    severity: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    """Fetch only authorized findings, applying optional narrowing filters."""
    if not 1 <= limit <= 20000:
        raise ValueError("limit must be between 1 and 20000")
    if created_from and created_to and created_from > created_to:
        raise ValueError("created_from cannot be after created_to")

    stmt = scoped_finding_statement(principal)

    # These are narrowing filters; the mandatory principal scope is already in SQL.
    if branch_id:
        stmt = stmt.where(Branch.branch_id == branch_id)
    if region_id:
        stmt = stmt.where(Branch.region_id == region_id)
    if zone_id:
        stmt = stmt.where(Branch.zone_id == zone_id)
    if status:
        stmt = stmt.where(AuditFinding.status == status)
    if outcome:
        stmt = stmt.where(AuditFinding.outcome == outcome)
    if severity:
        stmt = stmt.where(AuditFinding.severity == severity)
    if created_from:
        start = datetime.combine(created_from, time.min)
        stmt = stmt.where(AuditFinding.created_at >= start)
    if created_to:
        # Exclusive next-day bound includes all times on the selected end date.
        end = datetime.combine(created_to + timedelta(days=1), time.min)
        stmt = stmt.where(AuditFinding.created_at < end)

    stmt = stmt.order_by(AuditFinding.created_at.desc(), AuditFinding.finding_id).limit(limit)
    results = db.execute(stmt).all()
    rows = []
    for finding, branch in results:
        rows.append({
            "finding_id": finding.finding_id,
            "loan_id": finding.loan_id,
            "branch_id": finding.branch_id,
            "audit_case_id": finding.audit_case_id,
            "branch_name": branch.branch_name if branch else None,
            "state": branch.state if branch else None,
            "region_id": branch.region_id if branch else None,
            "zone_id": branch.zone_id if branch else None,
            "rule_id": finding.rule_id,
            "outcome": finding.outcome,
            "severity": finding.severity,
            "status": finding.status,
            "review_status": finding.review_status,
            "observation": finding.observation,
            "requires_human_signoff": finding.requires_human_signoff,
            "created_at": finding.created_at.isoformat() if finding.created_at else None,
        })
    return rows


def authorized_filter_values(db: Session, principal: Principal) -> dict[str, list[str]]:
    """Return only hierarchy values visible to this principal."""
    stmt = scoped_finding_statement(principal).with_only_columns(
        Branch.branch_id, Branch.region_id, Branch.zone_id
    ).distinct()
    rows = db.execute(stmt).all()
    return {
        "branches": sorted({r[0] for r in rows if r[0]}),
        "regions": sorted({r[1] for r in rows if r[1]}),
        "zones": sorted({r[2] for r in rows if r[2]}),
    }
