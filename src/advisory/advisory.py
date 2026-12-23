"""Advisory analytics (Step 4). Never changes a rule result.

* Anomaly flags on fee, rate-reset and repayment histories: robust (median / MAD) outliers and
  EMI jumps. These are statistical flags for a reviewer to look at, not findings of breach.
* Risk score: a transparent weighted score with declared weights, labelled ADVISORY. It is a separate
  type from a rule result and carries model version and training description.
* Fairness check: flag rates per permitted group. Protected characteristics are refused by name.

Training data for the demo is a small synthetic set. No real borrower data is used or retained here.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Optional, Sequence

MODEL_VERSION = "advisory-stats-1.0"
TRAINED_ON = "synthetic demo set; no borrower data"
TRAINED_ON_DATE = date(2026, 12, 23)
PROTECTED_ATTRIBUTES = frozenset({"religion", "caste", "gender", "sex", "race", "ethnicity", "community",
                                  "marital_status", "disability", "age"})


class AdvisoryError(ValueError):
    pass


def robust_outliers(values: Sequence[float], threshold: float = 3.5) -> list[int]:
    """Indices whose modified z-score exceeds threshold. Empty when the spread is zero or too few values."""
    if len(values) < 4:
        return []
    med = statistics.median(values)
    mad = statistics.median([abs(v - med) for v in values])
    if mad == 0:
        return []
    return [i for i, v in enumerate(values) if abs(0.6745 * (v - med) / mad) > threshold]


def emi_jumps(emis: Sequence[float], pct: float = 20.0) -> list[int]:
    """Indices where an EMI rises by more than pct over the previous instalment."""
    out = []
    for i in range(1, len(emis)):
        prev = emis[i - 1]
        if prev > 0 and (emis[i] - prev) / prev * 100 > pct:
            out.append(i)
    return out


@dataclass(frozen=True)
class AdvisoryFlag:
    kind: str
    index: int
    value: float
    reason: str
    status: str = "ADVISORY"


def fee_anomalies(charges: Sequence[float]) -> list[AdvisoryFlag]:
    return [AdvisoryFlag("FEE_OUTLIER", i, charges[i], "unusually large against the other charges on this ledger")
            for i in robust_outliers(charges)]


def emi_anomalies(emis: Sequence[float], pct: float = 20.0) -> list[AdvisoryFlag]:
    return [AdvisoryFlag("EMI_JUMP", i, emis[i], f"EMI rose more than {pct}% from the previous instalment")
            for i in emi_jumps(emis, pct)]


# ---- risk score (declared weights, advisory only) ---------------------------------

WEIGHTS = {"foir_pct": 0.4, "ltv_pct": 0.3, "open_flags": 0.3}   # declared; not learned from real data
FOIR_CAP, LTV_CAP, FLAG_CAP = 100.0, 100.0, 10.0


@dataclass(frozen=True)
class RiskScore:
    value: float            # 0..100
    status: str             # always ADVISORY
    model_version: str
    trained_on: str
    trained_on_date: date
    weights: dict
    note: str


def risk_score(foir_pct: float, ltv_pct: float, open_flags: int) -> RiskScore:
    for name, v in (("foir_pct", foir_pct), ("ltv_pct", ltv_pct)):
        if v < 0:
            raise AdvisoryError(f"{name} cannot be negative")
    if open_flags < 0:
        raise AdvisoryError("open_flags cannot be negative")
    parts = (WEIGHTS["foir_pct"] * min(foir_pct, FOIR_CAP) / FOIR_CAP
             + WEIGHTS["ltv_pct"] * min(ltv_pct, LTV_CAP) / LTV_CAP
             + WEIGHTS["open_flags"] * min(open_flags, FLAG_CAP) / FLAG_CAP)
    return RiskScore(value=round(100 * parts, 1), status="ADVISORY", model_version=MODEL_VERSION,
                     trained_on=TRAINED_ON, trained_on_date=TRAINED_ON_DATE, weights=dict(WEIGHTS),
                     note="Advisory prioritisation only. Does not change any rule result.")


# ---- fairness ----------------------------------------------------------------

@dataclass(frozen=True)
class GroupRate:
    group: str
    count: int
    flagged: int
    rate: float


def fairness_report(records: Iterable[dict], group_key: str, flag_key: str,
                    permitted_groups: Optional[Iterable[str]] = None) -> list[GroupRate]:
    if group_key.lower() in PROTECTED_ATTRIBUTES:
        raise AdvisoryError(f"'{group_key}' is a protected characteristic and may not be analysed")
    permitted = set(permitted_groups) if permitted_groups is not None else None
    counts: dict[str, list] = {}
    for rec in records:
        g = str(rec.get(group_key, "UNKNOWN"))
        if permitted is not None and g not in permitted:
            continue
        counts.setdefault(g, [0, 0])
        counts[g][0] += 1
        counts[g][1] += 1 if rec.get(flag_key) else 0
    return [GroupRate(g, n, f, round(f / n, 3) if n else 0.0) for g, (n, f) in sorted(counts.items())]
