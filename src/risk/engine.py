"""Transparent, rule-based risk indicators (Stage 4 logic, in memory).

Design rules:
- No threshold is invented. A numeric threshold of ``None`` means the indicator is
  *not configured*; it is reported as such and never triggers.
- Every result carries the inputs and an explanation, so a reviewer can see why.
- The engine records and explains. It never approves or rejects an application.
- An override is only accepted with a written reason, and it is kept alongside the
  original result (the result itself is never changed).

Persistence (alerts, history, approvals of thresholds) needs new tables and is
deliberately not implemented here; see docs/enterprise_blueprint/11_Implementation_Plan.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


@dataclass(frozen=True)
class RiskResult:
    code: str
    name: str
    severity: str
    configured: bool
    triggered: bool
    explanation: str
    evidence: tuple[str, ...] = ()
    inputs: Mapping[str, Any] = field(default_factory=dict)
    human_review_required: bool = True


@dataclass(frozen=True)
class Indicator:
    code: str
    name: str
    severity: str
    evaluate: Callable[[Mapping[str, Any], Mapping[str, Any]], RiskResult]
    threshold_name: Optional[str] = None  # configuration key, if the indicator needs one


def _cfg(config: Mapping[str, Any], key: Optional[str]) -> Optional[float]:
    if key is None:
        return None
    value = config.get(key)
    return None if value is None else float(value)


def missing_documents(inputs: Mapping[str, Any], config: Mapping[str, Any]) -> RiskResult:
    """Required document types that are absent. Needs the required list from configuration."""
    required = list(inputs.get("required_types") or [])
    present = set(inputs.get("present_types") or [])
    if not required:
        return RiskResult("DOC-MISSING", "Missing required documents", "HIGH", False, False,
                          "Required document list is not configured for this product.",
                          inputs={"present_types": sorted(present)})
    missing = [t for t in required if t not in present]
    return RiskResult("DOC-MISSING", "Missing required documents", "HIGH", True, bool(missing),
                      f"{len(missing)} required document type(s) absent." if missing
                      else "All required document types are present.",
                      evidence=tuple(f"absent: {t}" for t in missing),
                      inputs={"required": required, "present": sorted(present)})


def value_mismatch(inputs: Mapping[str, Any], config: Mapping[str, Any]) -> RiskResult:
    """Same field reported with different values in two documents (for example tenure)."""
    a, b = inputs.get("value_a"), inputs.get("value_b")
    label = str(inputs.get("field", "field"))
    if a is None or b is None:
        return RiskResult("DATA-MISMATCH", f"Discrepancy: {label}", "HIGH", True, False,
                          f"{label} not available in both documents; no comparison made.",
                          inputs={"value_a": a, "value_b": b})
    mismatch = str(a).strip().casefold() != str(b).strip().casefold()
    return RiskResult("DATA-MISMATCH", f"Discrepancy: {label}", "HIGH", True, mismatch,
                      f"{label} differs between documents." if mismatch else f"{label} agrees.",
                      evidence=tuple(inputs.get("sources", ())),
                      inputs={"value_a": a, "value_b": b})


def income_discrepancy(inputs: Mapping[str, Any], config: Mapping[str, Any]) -> RiskResult:
    """Declared against documented income. Triggers only above a configured percentage."""
    threshold = _cfg(config, "income_discrepancy_pct")
    declared, documented = inputs.get("declared_income"), inputs.get("documented_income")
    if threshold is None:
        return RiskResult("INC-DISC", "Income discrepancy", "HIGH", False, False,
                          "Threshold 'income_discrepancy_pct' not configured; not evaluated.",
                          inputs={"declared_income": declared, "documented_income": documented})
    if not declared or documented is None:
        return RiskResult("INC-DISC", "Income discrepancy", "HIGH", True, False,
                          "Declared or documented income missing; not evaluated.",
                          inputs={"declared_income": declared, "documented_income": documented})
    gap_pct = abs(float(declared) - float(documented)) / float(declared) * 100.0
    trig = gap_pct > threshold
    return RiskResult("INC-DISC", "Income discrepancy", "HIGH", True, trig,
                      f"Gap of {gap_pct:.1f}% against configured limit of {threshold:.1f}%.",
                      evidence=tuple(inputs.get("sources", ())),
                      inputs={"declared_income": declared, "documented_income": documented,
                              "threshold_pct": threshold})


def affordability_ratio(inputs: Mapping[str, Any], config: Mapping[str, Any]) -> RiskResult:
    """Obligation ratio against a configured limit. The limit itself must be approved by the bank."""
    limit = _cfg(config, "max_obligation_ratio_pct")
    ratio = inputs.get("obligation_ratio_pct")
    if limit is None:
        return RiskResult("AFF-RATIO", "Affordability (obligation ratio)", "HIGH", False, False,
                          "Limit 'max_obligation_ratio_pct' not configured; not evaluated.",
                          inputs={"obligation_ratio_pct": ratio})
    if ratio is None:
        return RiskResult("AFF-RATIO", "Affordability (obligation ratio)", "HIGH", True, False,
                          "Obligation ratio not available; not evaluated.", inputs={})
    trig = float(ratio) > limit
    return RiskResult("AFF-RATIO", "Affordability (obligation ratio)", "HIGH", True, trig,
                      f"Ratio {float(ratio):.1f}% against configured limit {limit:.1f}%.",
                      inputs={"obligation_ratio_pct": float(ratio), "limit_pct": limit})


INDICATORS: tuple[Indicator, ...] = (
    Indicator("DOC-MISSING", "Missing required documents", "HIGH", missing_documents),
    Indicator("DATA-MISMATCH", "Discrepancy between documents", "HIGH", value_mismatch),
    Indicator("INC-DISC", "Income discrepancy", "HIGH", income_discrepancy, "income_discrepancy_pct"),
    Indicator("AFF-RATIO", "Affordability (obligation ratio)", "HIGH", affordability_ratio,
              "max_obligation_ratio_pct"),
)


def evaluate_all(inputs: Mapping[str, Any], config: Mapping[str, Any]) -> list[RiskResult]:
    """Run every indicator. Indicators needing an unset threshold report 'not configured'."""
    return [ind.evaluate(inputs, config) for ind in INDICATORS]


@dataclass(frozen=True)
class Override:
    code: str
    actor: str
    reason: str


def apply_override(result: RiskResult, override: Override) -> dict[str, Any]:
    """Pair a result with a reviewer override. The reason is mandatory and the result is unchanged."""
    if not override.reason or not override.reason.strip():
        raise ValueError("A written reason is required for an override.")
    if override.code != result.code:
        raise ValueError("Override does not match the indicator it is applied to.")
    if not override.actor or not override.actor.strip():
        raise ValueError("An override must name the reviewer.")
    return {"result": result, "override": {"actor": override.actor, "reason": override.reason.strip()}}
