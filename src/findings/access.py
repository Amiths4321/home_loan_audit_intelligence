"""Authorization for findings: permissions plus case-level and branch-level visibility.

Rules (fail closed):
  * Global roles (HERON_DEVELOPER, NATIONAL_ADMIN) see every finding.
  * If the finding has a branch (it was linked to a loan record), the caller must be
    within that branch's organisational scope (branch / region / zone). Owning the case
    does NOT bypass the branch check.
  * If the finding has no branch (loan-less), only the case maker or assignee can see
    it. Zonal, regional and branch-level scope never applies to a loan-less finding.
  * Callers without an organisational Principal (the Streamlit UI) are entitled only
    through the existing case-level rule, supplied as `case_entitlement`.
  * Out-of-scope and non-existent findings look identical (the service raises
    FindingNotFound for both).
No query ever returns rows first and filters afterwards: SQL predicates are applied.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import and_, false, func, or_, select

from src.db.models import AuditCase, AuditFinding, Branch
from src.findings.errors import AccessDenied
from src.security.rbac import (
    OrgLevel, Permission, Principal, ROLE_PERMISSIONS, UserRole, is_within_scope,
)

GLOBAL_ROLES = frozenset({UserRole.HERON_DEVELOPER, UserRole.NATIONAL_ADMIN})
VIEW_PERMISSIONS = frozenset({Permission.VIEW_ALL_DATA, Permission.VIEW_NATIONAL, Permission.VIEW_ZONE,
                              Permission.VIEW_REGION, Permission.VIEW_BRANCH})


@dataclass(frozen=True)
class FindingActor:
    user_id: str
    permissions: frozenset
    role: str = ""                                   # role name, used by lifecycle validators
    actor_type: str = "HUMAN"                        # HUMAN | SOFTWARE
    principal: Principal | None = None               # organisational scope (API callers)
    names: frozenset = frozenset()                   # case-folded identifiers matched to case maker/assignee
    case_entitlement: Callable[[str], bool] | None = None  # UI callers: existing can_view_case

    @property
    def is_global(self) -> bool:
        return self.principal is not None and self.principal.role in GLOBAL_ROLES

    @property
    def is_human(self) -> bool:
        return self.actor_type == "HUMAN"


def _names(*values) -> frozenset:
    return frozenset(str(v).strip().casefold() for v in values if v and str(v).strip())


def actor_from_principal(principal: Principal) -> FindingActor:
    return FindingActor(
        user_id=principal.user_id,
        permissions=ROLE_PERMISSIONS.get(principal.role, frozenset()),
        role=principal.role.value,
        principal=principal,
        names=_names(principal.user_id, principal.username),
    )


def ui_actor(user_id: str, *, can_make: bool, can_check: bool, case_entitlement: Callable[[str], bool]) -> FindingActor:
    """Actor for the Streamlit UI. Entitlement comes from the existing can_view_case rule."""
    perms = {Permission.VIEW_BRANCH}
    role = ""
    if can_make:
        perms.update({Permission.RESPOND_TO_FINDING, Permission.UPLOAD_DOCUMENT})
        role = UserRole.BRANCH_MAKER.value
    if can_check:
        perms.update({Permission.REVIEW_FINDING, Permission.CLOSE_FINDING, Permission.CREATE_FINDING})
        role = UserRole.AUDIT_CHECKER.value
    return FindingActor(user_id=user_id, permissions=frozenset(perms), role=role,
                        names=_names(user_id), case_entitlement=case_entitlement)


def system_actor(name: str = "system:rule-engine") -> FindingActor:
    """Internal software creator. It can only create findings; it can never review,
    respond or close, and it is not reachable through any HTTP route."""
    return FindingActor(user_id=name, permissions=frozenset({Permission.CREATE_FINDING}),
                        role="SYSTEM", actor_type="SOFTWARE", names=_names(name))


def require(actor: FindingActor, permission: Permission) -> None:
    if permission not in actor.permissions:
        raise AccessDenied("Insufficient permission")


def require_human(actor: FindingActor, what: str) -> None:
    if not actor.is_human:
        raise AccessDenied(f"Only a human may {what}")


def can_view_permission(actor: FindingActor) -> bool:
    return bool(actor.permissions & VIEW_PERMISSIONS)


def is_case_owner(actor: FindingActor, case) -> bool:
    return bool(actor.names & _names(case.maker, case.assigned_to))


def branch_in_scope(actor: FindingActor, branch) -> bool:
    if actor.principal is None or branch is None:
        return False
    return is_within_scope(actor.principal, branch_id=branch.branch_id,
                           region_id=branch.region_id, zone_id=branch.zone_id)


def can_view(actor: FindingActor, *, case, branch) -> bool:
    """Visibility of a finding in `case` whose linked loan sits in `branch` (or None)."""
    if not can_view_permission(actor):
        return False
    if actor.is_global:
        return True
    if actor.principal is None:                      # UI: existing case-level rule only
        return bool(actor.case_entitlement and actor.case_entitlement(case.case_id))
    if branch is not None:                           # branch known: scope always applies
        return branch_in_scope(actor, branch)
    return is_case_owner(actor, case)                # loan-less: case ownership only


def scoped_findings_statement(actor: FindingActor):
    """SELECT AuditFinding restricted in SQL to what `actor` may see. Principal callers only;
    UI callers are checked per case with `case_entitlement` before any query by case."""
    if not can_view_permission(actor):
        raise AccessDenied("Finding access not permitted")
    stmt = (select(AuditFinding)
            .join(AuditCase, AuditCase.case_id == AuditFinding.audit_case_id)
            .outerjoin(Branch, Branch.branch_id == AuditFinding.branch_id))
    if actor.is_global:
        return stmt
    p = actor.principal
    if p is None:
        raise AccessDenied("Organisational scope is required for this query")
    if p.org_level == OrgLevel.ZONAL_OFFICE:
        in_scope = Branch.zone_id == p.org_unit_id
    elif p.org_level == OrgLevel.REGIONAL_OFFICE:
        in_scope = Branch.region_id == p.org_unit_id
    elif p.org_level == OrgLevel.BRANCH:
        in_scope = Branch.branch_id == p.org_unit_id
    else:
        in_scope = false()
    names = sorted(actor.names)
    owner = false() if not names else or_(
        func.lower(func.btrim(func.coalesce(AuditCase.maker, ""))).in_(names),
        func.lower(func.btrim(func.coalesce(AuditCase.assigned_to, ""))).in_(names),
    )
    return stmt.where(or_(
        and_(AuditFinding.branch_id.is_not(None), in_scope),
        and_(AuditFinding.branch_id.is_(None), owner),
    ))
