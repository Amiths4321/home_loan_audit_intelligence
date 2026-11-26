"""Hierarchical role-based access control for HeronIDP."""
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Optional


class OrgLevel(str, Enum):
    HEAD_OFFICE = "HEAD_OFFICE"
    ZONAL_OFFICE = "ZONAL_OFFICE"
    REGIONAL_OFFICE = "REGIONAL_OFFICE"
    BRANCH = "BRANCH"


class UserRole(str, Enum):
    NATIONAL_ADMIN = "NATIONAL_ADMIN"
    ZONAL_AUDITOR = "ZONAL_AUDITOR"
    REGIONAL_AUDITOR = "REGIONAL_AUDITOR"
    BRANCH_MAKER = "BRANCH_MAKER"
    AUDIT_CHECKER = "AUDIT_CHECKER"


class Permission(str, Enum):
    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    VIEW_NATIONAL = "VIEW_NATIONAL"
    VIEW_ZONE = "VIEW_ZONE"
    VIEW_REGION = "VIEW_REGION"
    VIEW_BRANCH = "VIEW_BRANCH"
    UPLOAD_DOCUMENT = "UPLOAD_DOCUMENT"
    RESPOND_TO_FINDING = "RESPOND_TO_FINDING"
    REVIEW_FINDING = "REVIEW_FINDING"
    CLOSE_FINDING = "CLOSE_FINDING"
    MANAGE_RULES = "MANAGE_RULES"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.NATIONAL_ADMIN: frozenset(Permission),
    UserRole.ZONAL_AUDITOR: frozenset({
        Permission.VIEW_ZONE,
        Permission.VIEW_REGION,
        Permission.VIEW_BRANCH,
        Permission.REVIEW_FINDING,
        Permission.CLOSE_FINDING,
    }),
    UserRole.REGIONAL_AUDITOR: frozenset({
        Permission.VIEW_REGION,
        Permission.VIEW_BRANCH,
        Permission.REVIEW_FINDING,
        Permission.CLOSE_FINDING,
    }),
    UserRole.BRANCH_MAKER: frozenset({
        Permission.VIEW_BRANCH,
        Permission.UPLOAD_DOCUMENT,
        Permission.RESPOND_TO_FINDING,
    }),
    UserRole.AUDIT_CHECKER: frozenset({
        Permission.VIEW_BRANCH,
        Permission.REVIEW_FINDING,
        Permission.CLOSE_FINDING,
    }),
}

# A role may only be assigned at its authorised organisational level.
ROLE_ORG_LEVELS: dict[UserRole, OrgLevel] = {
    UserRole.NATIONAL_ADMIN: OrgLevel.HEAD_OFFICE,
    UserRole.ZONAL_AUDITOR: OrgLevel.ZONAL_OFFICE,
    UserRole.REGIONAL_AUDITOR: OrgLevel.REGIONAL_OFFICE,
    UserRole.BRANCH_MAKER: OrgLevel.BRANCH,
    UserRole.AUDIT_CHECKER: OrgLevel.BRANCH,
}


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: UserRole
    org_level: OrgLevel
    org_unit_id: str

    def __post_init__(self):
        if not isinstance(self.role, UserRole):
            raise ValueError("Invalid user role")
        if not isinstance(self.org_level, OrgLevel):
            raise ValueError("Invalid organisational level")
        if not self.user_id or not self.user_id.strip():
            raise ValueError("user_id is required")
        if not self.org_unit_id or not self.org_unit_id.strip():
            raise ValueError("org_unit_id is required")

        expected_level = ROLE_ORG_LEVELS[self.role]
        if self.org_level != expected_level:
            raise ValueError(
                f"{self.role.value} must be scoped to {expected_level.value}"
            )


def has_permission(principal: Principal, permission: Permission) -> bool:
    if not isinstance(permission, Permission):
        return False
    return permission in ROLE_PERMISSIONS.get(principal.role, frozenset())


def assert_permission(principal: Principal, permission: Permission) -> None:
    if not has_permission(principal, permission):
        raise PermissionError(
            f"Role {principal.role.value} lacks {permission.value}"
        )


def is_within_scope(
    principal: Principal,
    *,
    branch_id: Optional[str] = None,
    region_id: Optional[str] = None,
    zone_id: Optional[str] = None,
) -> bool:
    """Fail-closed scope check using trusted hierarchy identifiers."""

    if principal.role == UserRole.NATIONAL_ADMIN:
        return principal.org_level == OrgLevel.HEAD_OFFICE

    if principal.org_level == OrgLevel.ZONAL_OFFICE:
        return bool(zone_id) and zone_id == principal.org_unit_id

    if principal.org_level == OrgLevel.REGIONAL_OFFICE:
        return bool(region_id) and region_id == principal.org_unit_id

    if principal.org_level == OrgLevel.BRANCH:
        return bool(branch_id) and branch_id == principal.org_unit_id

    return False


def filter_authorized_records(
    principal: Principal,
    records: Iterable[dict],
    required_permission: Optional[Permission] = None,
) -> list[dict]:
    """Return only records inside the principal's scope.

    Callers must populate hierarchy identifiers from trusted branch-master
    data, not from untrusted request parameters or uploaded documents.
    """
    if required_permission is not None:
        assert_permission(principal, required_permission)

    return [
        row for row in records
        if isinstance(row, dict) and is_within_scope(
            principal,
            branch_id=row.get("branch_id"),
            region_id=row.get("region_id"),
            zone_id=row.get("zone_id"),
        )
    ]
