"""RBI (Pre-payment Charges on Loans) Directions, 2025: audit rules, driven by the rule registry.

Source: RBI/2025-26/64 (2 July 2025), held as historical source material. Its current status is
unresolved (the uploaded copy carries a "Withdrawn" watermark), so every rule is VERIFY in
config/regulatory_rules.json.

Reporting:
* External status is one of PASS, VIOLATION, OBSERVATION, VERIFY, NOT_APPLICABLE.
* Missing or unverifiable inputs are reported as VERIFY with an internal reason code
  (INSUFFICIENT_EVIDENCE). They are never violations.
* A breach is VIOLATION only when the registry allows it (ACTIVE, approved, verified, in effect).
  Otherwise it is VERIFY and the result lists what is unresolved.
* PP-11 is a policy-consistency check. It is reported as OBSERVATION and never as a violation.

Lender subtype is required and must come from SUPPORTED_SUBTYPES or UNVERIFIED_SUBTYPES. Anything
else is rejected. HFC is an unverified subtype: scope is VERIFY, never enforced.
Pure logic: no database, no UI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from src.regulatory.registry import Registry, load_registry

SOURCE_ID = "RBI/2025-26/64"
RATE_TYPES = ("FIXED", "FLOATING", "DUAL")
EFFECTIVE_FROM = date(2026, 1, 1)           # para 3(ii)
LOAN_SANCTION_CAP = Decimal("5000000")      # Rs 50 lakh, para 5(ii)(b)

# Explicit subtypes. Each maps to a scope and to the business-loan limit it falls under.
#   "NO_CHARGE": para 5(ii)(a) named lenders
#   "LIMITED":  para 5(ii)(b) named lenders, Rs 50 lakh cap
#   "POLICY":   in scope for para 5(i), business loans follow approved policy
#   "UNVERIFIED_SCOPE": scope or business treatment not verified: VERIFY
SUPPORTED_SUBTYPES = {
    "COMMERCIAL_BANK": "NO_CHARGE",
    "NBFC_UL": "NO_CHARGE",
    "AIFI": "NO_CHARGE",
    "CO_OP_TIER4_UCB": "NO_CHARGE",
    "SMALL_FINANCE_BANK": "LIMITED",
    "REGIONAL_RURAL_BANK": "LIMITED",
    "CO_OP_TIER3_UCB": "LIMITED",
    "STATE_CCB": "LIMITED",
    "CENTRAL_CCB": "LIMITED",
    "NBFC_ML": "LIMITED",
    "NBFC_BASE": "POLICY",
}
UNVERIFIED_SUBTYPES = {
    "HFC": "UNVERIFIED_SCOPE",            # HFC directions not obtained; not enforceable
    "LOCAL_AREA_BANK": "UNVERIFIED_SCOPE",  # named in para 5(ii)(a) exclusions only; treatment not verified
}


class FactsError(ValueError):
    """An input is invalid or an unsupported classification was given."""


@dataclass(frozen=True)
class LoanFacts:
    sanction_date: Optional[date]
    renewal_date: Optional[date]
    lender_subtype: Optional[str]                  # required; see SUPPORTED_SUBTYPES / UNVERIFIED_SUBTYPES
    borrower_individual: Optional[bool]
    business_purpose: Optional[bool]
    mse_borrower: Optional[bool]
    mse_evidence_ref: Optional[str]                # documented MSE evidence (for non-individual business loans)
    rate_type: Optional[str]
    floating_at_prepayment: Optional[bool]
    sanctioned_amount: Optional[Decimal]
    prepayment_charge: Optional[Decimal]
    charge_disclosed_in_sanction_or_agreement: Optional[bool]
    charge_waived_earlier_by_lender: Optional[bool]
    prepayment_at_lender_instance: Optional[bool]
    prepayment_date: Optional[date] = None
    lock_in_months: Optional[int] = None
    charge_added_after_sanction: Optional[bool] = None
    sanctioned_charge_pct: Optional[Decimal] = None
    charged_pct: Optional[Decimal] = None

    def __post_init__(self):
        if self.lender_subtype is not None:
            if self.lender_subtype not in SUPPORTED_SUBTYPES and self.lender_subtype not in UNVERIFIED_SUBTYPES:
                raise FactsError(f"unsupported lender subtype {self.lender_subtype!r}; use an explicit subtype")
        if self.prepayment_charge is not None and self.prepayment_charge < 0:
            raise FactsError("prepayment_charge cannot be negative")
        if self.sanctioned_amount is not None and self.sanctioned_amount <= 0:
            raise FactsError("sanctioned_amount must be positive")
        if self.rate_type is not None and self.rate_type not in RATE_TYPES:
            raise FactsError(f"rate_type must be one of {RATE_TYPES}")
        if self.lock_in_months is not None and self.lock_in_months < 0:
            raise FactsError("lock_in_months cannot be negative")
        for name in ("sanction_date", "renewal_date", "prepayment_date"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, date):
                raise FactsError(f"{name} must be a date")
        if self.renewal_date and self.sanction_date and self.renewal_date < self.sanction_date:
            raise FactsError("renewal_date cannot be before sanction_date")
        if self.prepayment_date and self.sanction_date and self.prepayment_date < self.sanction_date:
            raise FactsError("prepayment_date cannot be before sanction_date")
        for name in ("sanctioned_charge_pct", "charged_pct"):
            value = getattr(self, name)
            if value is not None and not (Decimal("0") <= value <= Decimal("100")):
                raise FactsError(f"{name} must be between 0 and 100")


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    status: str                 # external: PASS, VIOLATION, OBSERVATION, VERIFY, NOT_APPLICABLE
    clause: str
    explanation: str
    reason_code: Optional[str] = None      # internal: e.g. INSUFFICIENT_EVIDENCE, UNVERIFIED_SCOPE
    kind: str = "REGULATORY"               # or POLICY_CONSISTENCY
    rule_status: Optional[str] = None
    rule_version: Optional[str] = None
    source_id: str = SOURCE_ID
    missing_inputs: tuple = field(default_factory=tuple)
    unresolved: tuple = field(default_factory=tuple)
    needs_human_review: bool = False

    @property
    def enforceable(self) -> bool:
        return self.status == "VIOLATION" and self.kind == "REGULATORY" and not self.unresolved


def _missing(facts: LoanFacts, names) -> tuple:
    return tuple(n for n in names if getattr(facts, n) is None)


class _Ctx:
    def __init__(self, registry: Registry, audit_date: date):
        self.registry = registry
        self.audit_date = audit_date

    def meta(self, rule_id):
        try:
            return self.registry.get(rule_id)
        except Exception:  # noqa: BLE001  (input-check rules without a registry entry)
            return None

    def _fields(self, rule_id):
        rule = self.meta(rule_id)
        if rule is None:
            return None, None, "REGULATORY"
        return rule.status, rule.version, rule.kind

    def breach(self, rule_id, clause, text):
        rule = self.meta(rule_id)
        status, version, kind = self._fields(rule_id)
        if rule is None:
            return RuleResult(rule_id, "VERIFY", clause, text + " Rule not in registry.",
                              reason_code="RULE_NOT_IN_REGISTRY", unresolved=("rule not in registry",),
                              needs_human_review=True)
        if rule.kind == "POLICY_CONSISTENCY":
            return RuleResult(rule_id, "OBSERVATION", clause,
                              text + " Policy-consistency check only; not an RBI finding.",
                              reason_code="POLICY_CONSISTENCY", kind=kind, rule_status=status,
                              rule_version=version, needs_human_review=True)
        if rule.may_confirm_violation(self.audit_date):
            return RuleResult(rule_id, "VIOLATION", clause, text, kind=kind, rule_status=status,
                              rule_version=version, needs_human_review=True)
        unresolved = [f"registry status {rule.status}"]
        if not rule.approved_by:
            unresolved.append("no human approval recorded")
        if rule.last_verification_date is None:
            unresolved.append("primary source not verified by a reviewer")
        if rule.effective_date is None:
            unresolved.append("effective date not verified from source")
        elif not rule.in_effect(self.audit_date):
            unresolved.append(f"rule not in effect on {self.audit_date}")
        return RuleResult(rule_id, "VERIFY", clause,
                          text + " Not confirmed: " + "; ".join(unresolved) + ".",
                          reason_code="UNRESOLVED_SOURCE", kind=kind, rule_status=status,
                          rule_version=version, unresolved=tuple(unresolved), needs_human_review=True)

    def ok(self, rule_id, clause, text, status="PASS"):
        status_, version, kind = self._fields(rule_id)
        return RuleResult(rule_id, status, clause, text, kind=kind, rule_status=status_, rule_version=version)

    def na(self, rule_id, clause, text):
        return self.ok(rule_id, clause, text, status="NOT_APPLICABLE")

    def insufficient(self, rule_id, clause, text, missing):
        status_, version, kind = self._fields(rule_id)
        return RuleResult(rule_id, "VERIFY", clause, text + " Internal code: INSUFFICIENT_EVIDENCE.",
                          reason_code="INSUFFICIENT_EVIDENCE", kind=kind, rule_status=status_,
                          rule_version=version, missing_inputs=tuple(missing), needs_human_review=True)

    def verify_scope(self, rule_id, clause, text, reason):
        status_, version, kind = self._fields(rule_id)
        return RuleResult(rule_id, "VERIFY", clause, text, reason_code=reason, kind=kind,
                          rule_status=status_, rule_version=version,
                          unresolved=("lender scope not verified",), needs_human_review=True)


def evaluate(facts: LoanFacts, registry: Optional[Registry] = None,
             audit_date: Optional[date] = None) -> list[RuleResult]:
    reg = registry or load_registry()
    dates = [d for d in (facts.sanction_date, facts.renewal_date) if d is not None]
    on = audit_date or facts.prepayment_date or (max(dates) if dates else date.today())
    ctx = _Ctx(reg, on)
    results: list[RuleResult] = []

    # PP-01 applicability, para 3(ii).
    if not dates:
        results.append(ctx.insufficient("PP-01", "para 3(ii)", "No sanction or renewal date recorded.",
                                        ("sanction_date",)))
        return results
    latest = max(dates)
    if latest < EFFECTIVE_FROM:
        results.append(ctx.na("PP-01", "para 3(ii)", f"Latest sanction or renewal {latest} is before {EFFECTIVE_FROM}."))
        if facts.prepayment_charge and facts.prepayment_charge > 0:
            if facts.charge_added_after_sanction is None:
                results.append(ctx.insufficient("PP-10", "para 3(ii); para 11",
                                                "Pre-2026 loan with a charge: whether it was added after sanction is not recorded.",
                                                ("charge_added_after_sanction",)))
            elif facts.charge_added_after_sanction:
                results.append(ctx.breach("PP-10", "para 3(ii); para 11",
                                          "A charge was added after sanction on a loan sanctioned before 1 January 2026. "
                                          "The earlier instruction that applied must be checked; it is not in the registry."))
            else:
                results.append(ctx.ok("PP-10", "para 3(ii); para 11",
                                      "Charge was in the contract at sanction; earlier instructions still need checking.",
                                      status="VERIFY"))
        else:
            results.append(ctx.na("PP-10", "para 3(ii); para 11", "No prepayment charge on a pre-2026 loan."))
        return results
    results.append(ctx.ok("PP-01", "para 3(ii)", f"Sanction or renewal {latest} is on or after {EFFECTIVE_FROM}."))

    # PP-02 lender subtype, para 4 and para 5(ii). Subtype is required (no generic 'NBFC' or 'bank').
    if facts.lender_subtype is None:
        results.append(ctx.insufficient("PP-02", "para 4", "Lender subtype not recorded.", ("lender_subtype",)))
        return results
    if facts.lender_subtype in UNVERIFIED_SUBTYPES:
        results.append(ctx.verify_scope("PP-02", "para 4",
                                        f"Lender subtype {facts.lender_subtype}: applicable instrument not yet verified.",
                                        "UNVERIFIED_SCOPE"))
        return results
    treatment = SUPPORTED_SUBTYPES[facts.lender_subtype]
    results.append(ctx.ok("PP-02", "para 4", f"Lender subtype {facts.lender_subtype} is in scope ({treatment})."))

    charge = facts.prepayment_charge
    if charge is None:
        results.append(ctx.insufficient("PP-03", "para 5", "Prepayment charge not recorded.", ("prepayment_charge",)))
        return results

    # PP-04 lender-initiated prepayment, para 8.
    if facts.prepayment_at_lender_instance is None:
        results.append(ctx.insufficient("PP-04", "para 8",
                                        "Whether the prepayment was at the lender's instance is not recorded.",
                                        ("prepayment_at_lender_instance",)))
    elif facts.prepayment_at_lender_instance:
        if charge > 0:
            results.append(ctx.breach("PP-04", "para 8",
                                      "A charge was levied on a prepayment made at the lender's instance."))
        else:
            results.append(ctx.ok("PP-04", "para 8", "No charge on lender-initiated prepayment."))

    # Rate phase on the actual prepayment date (para 5(iv)).
    if facts.rate_type is None or facts.borrower_individual is None or facts.business_purpose is None:
        results.append(ctx.insufficient("PP-05", "para 5(i)", "Rate type, borrower type or purpose not recorded.",
                                        _missing(facts, ("rate_type", "borrower_individual", "business_purpose"))))
        return results
    if facts.rate_type == "DUAL" and facts.floating_at_prepayment is None:
        results.append(ctx.insufficient("PP-05", "para 5(iv)",
                                        "Dual-rate loan: floating status at the prepayment date is not recorded.",
                                        ("floating_at_prepayment",)))
        return results
    floating = facts.rate_type == "FLOATING" or (facts.rate_type == "DUAL" and facts.floating_at_prepayment is True)
    eligible_individual = bool(facts.borrower_individual) and not facts.business_purpose and floating

    if eligible_individual:
        if charge > 0:
            results.append(ctx.breach("PP-05", "para 5(i)",
                                      f"A charge of Rs {charge} was levied on a floating-rate, non-business loan to an individual."))
            # PP-09 lock-in: the benefit has no minimum lock-in (para 5(iii)).
            if facts.lock_in_months is None:
                results.append(ctx.insufficient("PP-09", "para 5(iii)", "Lock-in period not recorded.", ("lock_in_months",)))
            elif facts.lock_in_months == 0:
                results.append(ctx.ok("PP-09", "para 5(iii)", "No lock-in on this loan."))
            elif facts.prepayment_date is None:
                # A lock-in exists but the date needed to test it is absent: never a pass.
                results.append(ctx.insufficient("PP-09", "para 5(iii)",
                                                f"A {facts.lock_in_months}-month lock-in is recorded but the prepayment date is not.",
                                                ("prepayment_date",)))
            else:
                months_elapsed = (facts.prepayment_date.year - facts.sanction_date.year) * 12 \
                    + (facts.prepayment_date.month - facts.sanction_date.month)
                if months_elapsed < facts.lock_in_months:
                    results.append(ctx.breach("PP-09", "para 5(iii)",
                                              f"A {facts.lock_in_months}-month lock-in is in force at prepayment; "
                                              "no lock-in applies to this benefit."))
                else:
                    results.append(ctx.ok("PP-09", "para 5(iii)", "Lock-in period had ended at prepayment."))
        else:
            results.append(ctx.ok("PP-05", "para 5(i)", "No charge on an eligible loan."))
    elif facts.rate_type == "FIXED" or (facts.rate_type == "DUAL" and facts.floating_at_prepayment is False):
        results.append(ctx.na("PP-05", "para 5(iv)", "Fixed-rate phase at prepayment: the floating-rate rule does not apply."))
        # PP-11 is a policy-consistency check (para 6 leaves fixed-rate charges to the approved policy).
        if charge > 0 and facts.sanctioned_charge_pct is not None and facts.charged_pct is not None:
            if facts.charged_pct > facts.sanctioned_charge_pct:
                results.append(ctx.breach("PP-11", "para 6; para 9",
                                          f"Charged {facts.charged_pct}% exceeds the sanctioned {facts.sanctioned_charge_pct}%."))
            else:
                results.append(ctx.ok("PP-11", "para 6; para 9",
                                      "Charge does not exceed the sanctioned percentage.", status="PASS"))
        elif charge > 0:
            results.append(ctx.insufficient("PP-11", "para 6; para 9",
                                            "Sanctioned and charged percentages are needed to compare a fixed-rate charge.",
                                            _missing(facts, ("sanctioned_charge_pct", "charged_pct"))))
        else:
            results.append(ctx.ok("PP-11", "para 6", "No charge on a fixed-rate loan in this prepayment.", status="PASS"))
    else:
        results.append(ctx.na("PP-05", "para 5(i)", "Not a floating-rate, non-business loan to an individual."))

    # PP-06 business loans to individuals and MSEs, para 5(ii).
    if facts.business_purpose:
        if facts.borrower_individual:
            mse_needed = False
        else:
            # Non-individual business borrower: MSE status decides whether para 5(ii) applies.
            if facts.mse_borrower is None:
                results.append(ctx.insufficient("PP-06", "para 5(ii)",
                                                "Non-individual business loan: MSE status is not recorded.",
                                                ("mse_borrower",)))
                mse_needed = None
            elif facts.mse_borrower and not facts.mse_evidence_ref:
                results.append(ctx.insufficient("PP-06", "para 5(ii)",
                                                "MSE status is recorded but no documented MSE evidence is referenced.",
                                                ("mse_evidence_ref",)))
                mse_needed = None
            else:
                mse_needed = facts.mse_borrower
        if facts.borrower_individual or mse_needed:
            if facts.sanctioned_amount is None:
                results.append(ctx.insufficient("PP-06", "para 5(ii)", "Sanctioned amount not recorded.",
                                                ("sanctioned_amount",)))
            elif charge > 0:
                if treatment == "NO_CHARGE":
                    results.append(ctx.breach("PP-06", "para 5(ii)(a)",
                                              f"Lender subtype {facts.lender_subtype} is named as not charging on business "
                                              "loans to individuals and MSEs."))
                elif treatment == "LIMITED" and facts.sanctioned_amount <= LOAN_SANCTION_CAP:
                    results.append(ctx.breach("PP-06", "para 5(ii)(b)",
                                              f"Sanctioned amount Rs {facts.sanctioned_amount} is within the Rs 50 lakh "
                                              "limit for this lender subtype."))
                else:
                    results.append(ctx.ok("PP-06", "para 5(ii)",
                                          "Business charge permitted for this subtype and amount; check the approved policy (para 6).",
                                          status="OBSERVATION"))
            else:
                results.append(ctx.ok("PP-06", "para 5(ii)", "No charge on business loan."))
        elif mse_needed is False:
            results.append(ctx.na("PP-06", "para 5(ii)", "Non-individual, non-MSE business loan: para 5(ii) does not apply."))

    # PP-07 disclosure, para 9.
    if charge > 0:
        if facts.charge_disclosed_in_sanction_or_agreement is None:
            results.append(ctx.insufficient("PP-07", "para 9", "Disclosure in sanction letter or agreement not recorded.",
                                            ("charge_disclosed_in_sanction_or_agreement",)))
        elif not facts.charge_disclosed_in_sanction_or_agreement:
            results.append(ctx.breach("PP-07", "para 9",
                                      "A prepayment charge was levied without disclosure in the sanction letter or loan agreement."))
        else:
            results.append(ctx.ok("PP-07", "para 9", "Charge disclosed in sanction letter or agreement."))

    # PP-08 earlier waiver, para 10.
    if charge > 0:
        if facts.charge_waived_earlier_by_lender is None:
            results.append(ctx.insufficient("PP-08", "para 10", "Earlier waiver status not recorded.",
                                            ("charge_waived_earlier_by_lender",)))
        elif facts.charge_waived_earlier_by_lender:
            results.append(ctx.breach("PP-08", "para 10",
                                      "A charge was levied at prepayment for a fee the lender had waived earlier."))

    return results
