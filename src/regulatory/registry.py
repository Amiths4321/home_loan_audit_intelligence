"""Regulatory rule registry: loads and validates config/regulatory_rules.json.

Rules are data, not code. A rule may confirm a violation only when its status is ACTIVE, an approver
is recorded, a verification date is recorded, and the rule is in effect on the audit date. Every other
case is reported as VERIFY (external status) with an internal reason code.

Dates must come from the source. A rule with no verified effective date is never in effect, and a
verification date must be a real date that is on or after publication and not in the future.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / "config" / "regulatory_rules.json"
STATUSES = ("ACTIVE", "DRAFT", "VERIFY", "SUPERSEDED")
KINDS = ("REGULATORY", "POLICY_CONSISTENCY")
REQUIRED = ("rule_id", "name", "document_ref", "official_source_url", "clause", "publication_date",
            "lender_categories", "borrower_categories", "loan_types", "status", "version",
            "severity", "evidence_requirements")


class RegistryError(ValueError):
    """The registry file is malformed or a rule is inconsistent."""


@dataclass(frozen=True)
class Rule:
    rule_id: str
    name: str
    document_ref: str
    official_source_url: str
    clause: str
    kind: str
    publication_date: date
    effective_date: Optional[date]          # None = not verified from the source
    supersession_date: Optional[date]
    lender_categories: tuple
    borrower_categories: tuple
    loan_types: tuple
    purpose_conditions: str
    status: str
    version: str
    severity: str
    evidence_requirements: tuple
    last_verification_date: Optional[date]  # None = no reviewer has checked the primary source
    source_text_examined: str
    approved_by: Optional[str]
    approved_on: Optional[date]

    def in_effect(self, on: date) -> bool:
        if self.effective_date is None or on < self.effective_date:
            return False
        return self.supersession_date is None or on < self.supersession_date

    def may_confirm_violation(self, on: date) -> bool:
        """True only for an ACTIVE, approved, verified, in-effect REGULATORY rule."""
        return (self.kind == "REGULATORY" and self.status == "ACTIVE" and bool(self.approved_by)
                and self.last_verification_date is not None and self.in_effect(on))


def _d(value, field, rule_id) -> Optional[date]:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise RegistryError(f"{rule_id}: {field} is not an ISO date: {value!r}")


def _rule(raw: dict, today: date) -> Rule:
    rid = raw.get("rule_id", "<missing id>")
    missing = [k for k in REQUIRED if k not in raw]
    if missing:
        raise RegistryError(f"{rid}: missing fields {missing}")
    if raw["status"] not in STATUSES:
        raise RegistryError(f"{rid}: status {raw['status']!r} is not one of {STATUSES}")
    kind = raw.get("kind", "REGULATORY")
    if kind not in KINDS:
        raise RegistryError(f"{rid}: kind {kind!r} is not one of {KINDS}")
    publication = _d(raw["publication_date"], "publication_date", rid)
    effective = _d(raw.get("effective_date"), "effective_date", rid)
    supersession = _d(raw.get("supersession_date"), "supersession_date", rid)
    if supersession is not None and effective is not None and supersession <= effective:
        raise RegistryError(f"{rid}: supersession_date must be after effective_date")
    verified = _d(raw.get("last_verification_date"), "last_verification_date", rid)
    if verified is not None:
        if verified < publication:
            raise RegistryError(f"{rid}: last_verification_date is before publication_date (fabricated?)")
        if verified > today:
            raise RegistryError(f"{rid}: last_verification_date is in the future (fabricated?)")
    approved_by = raw.get("approved_by")
    if raw["status"] == "ACTIVE":
        if not approved_by:
            raise RegistryError(f"{rid}: ACTIVE status needs approved_by (human approval)")
        if verified is None:
            raise RegistryError(f"{rid}: ACTIVE status needs a verified last_verification_date")
        if effective is None:
            raise RegistryError(f"{rid}: ACTIVE status needs a verified effective_date")
    return Rule(
        rule_id=rid, name=raw["name"], document_ref=raw["document_ref"],
        official_source_url=raw["official_source_url"], clause=raw["clause"], kind=kind,
        publication_date=publication, effective_date=effective, supersession_date=supersession,
        lender_categories=tuple(raw["lender_categories"]), borrower_categories=tuple(raw["borrower_categories"]),
        loan_types=tuple(raw["loan_types"]), purpose_conditions=raw.get("purpose_conditions", "None"),
        status=raw["status"], version=str(raw["version"]), severity=raw["severity"],
        evidence_requirements=tuple(raw["evidence_requirements"]),
        last_verification_date=verified, source_text_examined=raw.get("source_text_examined", ""),
        approved_by=approved_by, approved_on=_d(raw.get("approved_on"), "approved_on", rid),
    )


class Registry:
    def __init__(self, rules: dict[str, Rule]):
        self._rules = rules

    def get(self, rule_id: str) -> Rule:
        try:
            return self._rules[rule_id]
        except KeyError:
            raise RegistryError(f"unknown rule {rule_id}")

    def ids(self) -> list[str]:
        return sorted(self._rules)

    def all(self) -> list[Rule]:
        return [self._rules[k] for k in self.ids()]


def load_registry(path: Path | str = DEFAULT_PATH, today: Optional[date] = None) -> Registry:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    checked_on = today or date.today()
    rules = [_rule(r, checked_on) for r in raw.get("rules", [])]
    ids = [r.rule_id for r in rules]
    if len(ids) != len(set(ids)):
        raise RegistryError("duplicate rule_id in registry")
    return Registry({r.rule_id: r for r in rules})
