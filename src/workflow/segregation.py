"""Maker-checker segregation rules (Stage 3, pure logic).

The database already has check constraints that stop a reviewer from being the
creator of a finding (see src/db/models.py). This module expresses the same rule
for the workflow layer, so the API can refuse an approval before it reaches the
database, and the rule can be unit-tested without a database.
"""
from __future__ import annotations

from dataclasses import dataclass

DECIDER_ROLES = frozenset({"AUDIT_CHECKER", "ZONAL_AUDITOR", "REGIONAL_AUDITOR", "NATIONAL_ADMIN"})


class SegregationError(PermissionError):
    """Raised when an approval breaks maker-checker separation or role rules."""


@dataclass(frozen=True)
class Decision:
    item_id: str
    maker_id: str
    decider_id: str
    decider_role: str
    decision: str
    reason: str = ""


def check_decision(d: Decision) -> None:
    """Raise SegregationError unless the decision is allowed.

    Rules:
    - The decider must not be the maker (case-insensitive, whitespace-trimmed identity).
    - The decider's role must be permitted to decide.
    - A rejection or return must carry a reason.
    """
    maker = (d.maker_id or "").strip().casefold()
    decider = (d.decider_id or "").strip().casefold()
    if not decider:
        raise SegregationError("A decider identity is required.")
    if maker and maker == decider:
        raise SegregationError("The maker cannot decide their own item.")
    if d.decider_role not in DECIDER_ROLES:
        raise SegregationError(f"Role {d.decider_role!r} is not permitted to decide.")
    if d.decision.upper() in {"REJECTED", "NEEDS_MORE_EVIDENCE", "RETURNED"} and not d.reason.strip():
        raise SegregationError("A reason is required when returning or rejecting an item.")


def can_decide(d: Decision) -> bool:
    try:
        check_decision(d)
    except SegregationError:
        return False
    return True
