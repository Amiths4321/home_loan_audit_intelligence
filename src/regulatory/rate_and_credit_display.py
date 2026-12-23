"""Display labels and summary for rate and credit results. Pure logic, no UI.

No rule is ACTIVE, so no result here is a firm result. Every label says so.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from src.regulatory.prepayment import RuleResult
from src.regulatory.rate_and_credit import _r

RATE_CREDIT_IDS = ("RR-01", "RR-02", "RR-03", "RR-04", "RR-05", "SL-01", "CR-01", "CR-02", "CR-03",
                   "DR-01", "DR-02")
DRAFT_IDS = ("DR-01", "DR-02")

LABEL_PENDING = "Pending verification"
LABEL_DRAFT = "Draft rule, not enforced"
LABEL_COMPUTED = "Computed; rule pending verification"


def not_run_results() -> list[RuleResult]:
    """One result per rate/credit rule, for when no inputs were supplied."""
    out = []
    for rid in RATE_CREDIT_IDS:
        reason = "switched off" if rid in DRAFT_IDS else "inputs not supplied"
        out.append(_r(rid, "VERIFY", f"{rid} (rate and credit)",
                      f"Not run: {reason}. No outcome is implied.", "INSUFFICIENT_EVIDENCE",
                      unresolved=(reason,)))
    return out


def is_draft(r: RuleResult) -> bool:
    return r.rule_id in DRAFT_IDS or r.rule_status == "DRAFT"


def display_label(r: RuleResult) -> str:
    if is_draft(r):
        if r.status == "OBSERVATION":
            return LABEL_DRAFT + " (observation only)"
        return LABEL_DRAFT
    if r.status == "VERIFY":
        return LABEL_PENDING
    return LABEL_COMPUTED


ALLOWLIST_PATH = Path(__file__).resolve().parents[2] / "config" / "active_rule_allowlist.json"


def allowed_active_ids(path: Path = ALLOWLIST_PATH) -> frozenset:
    """Rule ids permitted to be ACTIVE. Missing or unreadable file -> empty (nothing is firm)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return frozenset(str(x) for x in data.get("allowed_active", []))
    except (OSError, ValueError, AttributeError):
        return frozenset()


def is_firm(r: RuleResult, allowed=None) -> bool:
    """Firm only when the rule is ACTIVE, is on the allow-list, is not a DRAFT rule, and gives PASS or VIOLATION."""
    allowed = allowed_active_ids() if allowed is None else allowed
    return (r.rule_status == "ACTIVE" and r.rule_id in allowed and r.status in ("PASS", "VIOLATION")
            and not is_draft(r))


def summary_line(results) -> str:
    pending = draft = firm = 0
    allowed = allowed_active_ids()
    for r in results:
        if is_firm(r, allowed):
            firm += 1
        elif is_draft(r):
            draft += 1
        else:
            pending += 1
    return f"Rate and credit checks: {pending} pending verification, {draft} draft, {firm} firm results."


def rows(results) -> list[dict]:
    return [{"rule_id": r.rule_id, "status": r.status, "label": display_label(r),
             "reason": r.explanation} for r in results]
