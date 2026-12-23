"""Demo role -> organisational scope mapping (DEMO ONLY).

Single source for the API, the work-queue screen and the task owner check. Each demo
role maps to one fixed organisational unit. Not an enterprise identity model.
"""
from __future__ import annotations

from typing import Any, Callable

from src.security.rbac import OrgLevel, Principal, UserRole, is_within_scope

DEMO_ROLE_MAP = {
    "admin": (UserRole.NATIONAL_ADMIN, OrgLevel.HEAD_OFFICE, "HO"),
    "auditor": (UserRole.ZONAL_AUDITOR, OrgLevel.ZONAL_OFFICE, "Z1"),
    "maker": (UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "B01"),
    "checker": (UserRole.AUDIT_CHECKER, OrgLevel.BRANCH, "B01"),
    "viewer": (UserRole.VIEWER, OrgLevel.BRANCH, "B01"),
}


def principal_for(username: str, roles: list[str]) -> Principal | None:
    """The first mapped demo role as a Principal, or None if no role maps."""
    name = (username or "").strip()
    for role in roles or []:
        if role in DEMO_ROLE_MAP and name:
            r, level, unit = DEMO_ROLE_MAP[role]
            return Principal(user_id=name, role=r, org_level=level, org_unit_id=unit, username=name)
    return None


def owner_check_from_users(users: dict[str, dict[str, Any]]) -> Callable[..., bool]:
    """Owner check for the task service: (owner, branch_id, region_id, zone_id) -> bool.

    The owner must be a known demo user with a mapped role whose scope covers the branch.
    Unknown owners are refused.
    """
    def check(owner: str, branch_id, region_id, zone_id) -> bool:
        record = users.get((owner or "").strip())
        if not record:
            return False
        p = principal_for(owner, record.get("roles", []))
        return p is not None and is_within_scope(p, branch_id=branch_id, region_id=region_id, zone_id=zone_id)
    return check
