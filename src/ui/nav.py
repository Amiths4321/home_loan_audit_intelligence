"""The ten navigation sections (blueprint 08, section 2) and who may see each one.

Pure logic: no Streamlit. The app asks which sections a user's roles can see, then
renders one tab per section. Role names are normalised here so the app's demo roles and
the identity-provider role names reach the same section rules.
"""
from __future__ import annotations

from dataclasses import dataclass

# Normalised roles. Identity-provider names map onto these.
ROLE_ALIASES = {
    "admin": "admin",
    "administrator": "admin",
    "auditor": "auditor",
    "audit-user": "maker",
    "maker": "maker",
    "checker": "checker",
    "auditor_approver": "checker",
    "audit-approver": "checker",
    "viewer": "viewer",
}


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    roles: frozenset[str]


SECTIONS: tuple[Section, ...] = (
    Section("executive", "Executive overview", frozenset({"admin", "auditor"})),
    Section("portfolio", "Loan portfolio", frozenset({"admin", "auditor", "maker", "checker", "viewer"})),
    Section("documents", "Document intelligence", frozenset({"admin", "auditor", "maker"})),
    Section("findings", "Audit findings", frozenset({"admin", "auditor", "maker", "checker", "viewer"})),
    Section("risk", "Risk monitoring", frozenset({"admin", "auditor"})),
    Section("tasks", "Workflow tasks", frozenset({"admin", "auditor", "maker", "checker"})),
    Section("maker_checker", "Maker-checker queue", frozenset({"admin", "auditor", "maker", "checker"})),
    Section("identity", "Identity and security", frozenset({"admin"})),
    Section("reports", "Reports", frozenset({"admin", "auditor", "viewer"})),
    Section("administration", "Administration", frozenset({"admin"})),
)


def normalise_roles(raw_roles) -> frozenset[str]:
    """Map raw role names (any case, any alias) to normalised roles. Unknown names are dropped."""
    out = set()
    for role in raw_roles or []:
        key = str(role).strip().strip("/").lower()
        if key in ROLE_ALIASES:
            out.add(ROLE_ALIASES[key])
    return frozenset(out)


def visible_sections(raw_roles) -> list[Section]:
    """Sections this user may see, in blueprint order. No roles means no sections (fail closed)."""
    roles = normalise_roles(raw_roles)
    return [s for s in SECTIONS if roles & s.roles]


def section_keys(raw_roles) -> list[str]:
    return [s.key for s in visible_sections(raw_roles)]
