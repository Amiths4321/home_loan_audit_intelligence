"""Permission-aware database query services."""
from sqlalchemy import select
from sqlalchemy.orm import Session
from src.db.models import Branch, LoanRecord
from src.security.rbac import (
    Principal, UserRole, Permission, assert_permission
)

def scoped_loan_statement(principal: Principal):
    """Build a fail-closed query using branch hierarchy stored in DB."""
    if principal.role == UserRole.NATIONAL_ADMIN:
        assert_permission(principal, Permission.VIEW_NATIONAL)
        return select(LoanRecord)

    if principal.role == UserRole.ZONAL_AUDITOR:
        assert_permission(principal, Permission.VIEW_ZONE)
        return (
            select(LoanRecord)
            .join(Branch, LoanRecord.branch_id == Branch.branch_id)
            .where(Branch.zone_id == principal.org_unit_id)
        )

    if principal.role == UserRole.REGIONAL_AUDITOR:
        assert_permission(principal, Permission.VIEW_REGION)
        return (
            select(LoanRecord)
            .join(Branch, LoanRecord.branch_id == Branch.branch_id)
            .where(Branch.region_id == principal.org_unit_id)
        )

    if principal.role in {UserRole.BRANCH_MAKER, UserRole.AUDIT_CHECKER}:
        assert_permission(principal, Permission.VIEW_BRANCH)
        return select(LoanRecord).where(LoanRecord.branch_id == principal.org_unit_id)

    # Explicit deny for any future role until its query policy is defined.
    raise PermissionError("No database scope policy configured for this role")

def list_authorized_loans(db: Session, principal: Principal, limit: int = 100, offset: int = 0):
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    if offset < 0:
        raise ValueError("offset cannot be negative")
    stmt = scoped_loan_statement(principal).order_by(LoanRecord.loan_id).offset(offset).limit(limit)
    return list(db.scalars(stmt).all())
