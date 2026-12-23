"""Rate-reset, spread, repo-rate and credit-report rules (pure logic, registry-driven).

Every rule returns the same RuleResult as the prepayment rules. Status rules:
* A breach is VIOLATION only if the registry allows it (ACTIVE, approved, verified, in effect).
  Every rule here is VERIFY or DRAFT in config/regulatory_rules.json, so none produces a violation.
* DRAFT rules (spread freeze, reset cap) report OBSERVATION only, and only when switched on in config.
* Missing or invalid inputs report VERIFY with INSUFFICIENT_EVIDENCE. Nothing is guessed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

from src.audit_engine.loan_calc import calculate_emi
from src.regulatory.prepayment import RuleResult

ROOT = Path(__file__).resolve().parents[2]
REPO_RATE_PATH = ROOT / "config" / "repo_rate.json"
DRAFT_SWITCHES_PATH = ROOT / "config" / "draft_rule_switches.json"
SOURCE_ID = "RBI draft Interest Rates on Loans and Advances Directions, 2026 (draft)"
EMI_TOLERANCE = Decimal("1")
CREDIT_STALE_DAYS = 90
WEEKLY_REPORTING_FROM = date(2026, 7, 1)


def _r(rule_id, status, clause, text, reason=None, kind="REGULATORY", rule_status=None, unresolved=()):
    if rule_status is None:
        rule_status = "DRAFT" if rule_id.startswith("DR") else "VERIFY"
    return RuleResult(rule_id, status, clause, text, reason_code=reason, kind=kind, rule_status=rule_status,
                      rule_version="1.0-draft", source_id="RBI/2025-26/64 and related (see registry)",
                      unresolved=tuple(unresolved), needs_human_review=status in ("VERIFY", "OBSERVATION"))


# ---- repo rate (loaded from config, never hard-coded) -------------------------

@dataclass(frozen=True)
class RepoRate:
    rate_pct: Optional[Decimal]
    effective_date: Optional[date]
    load_error: Optional[str] = None   # set when the file is missing, malformed or incomplete


REPO_RATE_MAX_PCT = Decimal("30")   # sanity bound; anything above is treated as malformed


def load_repo_rate(path: Path = REPO_RATE_PATH) -> RepoRate:
    """Load the repo rate. Never raises: problems are returned in load_error (-> VERIFY)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return RepoRate(None, None, "repo rate file is missing")
    except (OSError, ValueError):
        return RepoRate(None, None, "repo rate file is malformed (not valid JSON)")
    if not isinstance(data, dict):
        return RepoRate(None, None, "repo rate file is malformed (not an object)")
    raw_rate, raw_date = data.get("rate_pct"), data.get("effective_date")
    if raw_rate is None or raw_date in (None, ""):
        return RepoRate(None, None, "repo rate value or effective date is missing")
    try:
        rate = Decimal(str(raw_rate))
        if not rate.is_finite() or rate <= 0 or rate > REPO_RATE_MAX_PCT:
            raise ValueError
    except (InvalidOperation, ValueError):
        return RepoRate(None, None, "repo rate value is malformed")
    try:
        eff = date.fromisoformat(str(raw_date))
    except ValueError:
        return RepoRate(None, None, "repo rate effective date is malformed")
    return RepoRate(rate, eff)


def repo_rate_check(repo: RepoRate, reset_date: date) -> RuleResult:
    if repo.load_error:
        return _r("RR-05", "VERIFY", "benchmark source",
                  f"Repo rate not usable: {repo.load_error}. No benchmark comparison made.",
                  "INSUFFICIENT_EVIDENCE", unresolved=(repo.load_error,))
    if repo.rate_pct is None or repo.effective_date is None:
        return _r("RR-05", "VERIFY", "benchmark source", "Repo rate is not configured; no benchmark comparison made.",
                  "INSUFFICIENT_EVIDENCE", unresolved=("repo rate not configured",))
    if repo.effective_date < reset_date:
        return _r("RR-05", "VERIFY", "benchmark source",
                  f"Repo rate {repo.rate_pct}% is effective from {repo.effective_date}, before the reset date {reset_date}: stale.",
                  "STALE_REFERENCE", unresolved=("repo rate stale",))
    return _r("RR-05", "PASS", "benchmark source",
              f"Repo rate {repo.rate_pct}% effective from {repo.effective_date} covers the reset date.")


# ---- rate resets (RR-01 to RR-04) ----------------------------------------------

@dataclass(frozen=True)
class Reset:
    reset_date: date
    old_rate_pct: Decimal
    new_rate_pct: Decimal
    principal_outstanding: Decimal
    remaining_months: int
    recorded_emi: Optional[Decimal]
    recorded_months: Optional[int]
    borrower_notified: Optional[bool]
    benchmark_name: Optional[str]


def check_reset(rs: Reset) -> list[RuleResult]:
    out = []
    # RR-01: floating rate linked to an external benchmark.
    if rs.benchmark_name:
        out.append(_r("RR-01", "PASS", "benchmark linkage", f"Reset linked to benchmark '{rs.benchmark_name}'."))
    else:
        out.append(_r("RR-01", "VERIFY", "benchmark linkage",
                      "Floating-rate reset without a recorded external benchmark.", "INSUFFICIENT_EVIDENCE",
                      unresolved=("benchmark not recorded",)))
    # RR-02: recalculate EMI after the reset and compare with the recorded EMI.
    if rs.recorded_emi is None or rs.remaining_months <= 0:
        out.append(_r("RR-02", "VERIFY", "EMI recalculation",
                      "Recorded EMI or remaining months missing; cannot recalculate.", "INSUFFICIENT_EVIDENCE"))
    else:
        expected = calculate_emi(rs.principal_outstanding, rs.new_rate_pct, rs.remaining_months)
        diff = abs(Decimal(rs.recorded_emi) - expected)
        if diff <= EMI_TOLERANCE:
            out.append(_r("RR-02", "PASS", "EMI recalculation",
                          f"Recorded EMI matches recalculated EMI {expected} within Rs {EMI_TOLERANCE}."))
        else:
            out.append(_r("RR-02", "VERIFY", "EMI recalculation",
                          f"Recorded EMI {rs.recorded_emi} differs from recalculated {expected} by Rs {diff:.2f}."))
    # RR-03: EMI increased without borrower notice.
    if rs.recorded_emi is not None and rs.new_rate_pct > rs.old_rate_pct:
        if rs.borrower_notified is None:
            out.append(_r("RR-03", "VERIFY", "borrower notice",
                          "Rate increased; whether the borrower was notified is not recorded.", "INSUFFICIENT_EVIDENCE"))
        elif not rs.borrower_notified:
            out.append(_r("RR-03", "VERIFY", "borrower notice",
                          "Rate increased without a recorded borrower notice."))
        else:
            out.append(_r("RR-03", "PASS", "borrower notice", "Borrower notice recorded for the rate increase."))
    else:
        out.append(_r("RR-03", "NOT_APPLICABLE", "borrower notice", "No rate increase at this reset."))
    # RR-04: tenor extended without notice.
    if rs.recorded_months is not None and rs.recorded_months > rs.remaining_months and not rs.borrower_notified:
        out.append(_r("RR-04", "VERIFY", "tenor extension",
                      "Tenor extended at reset without a recorded borrower notice."))
    elif rs.recorded_months is None:
        out.append(_r("RR-04", "VERIFY", "tenor extension", "Recorded tenor not available.", "INSUFFICIENT_EVIDENCE"))
    else:
        out.append(_r("RR-04", "PASS", "tenor extension", "No unnotified tenor extension at this reset."))
    return out


# ---- DRAFT spread freeze and reset cap (OBSERVATION only, switchable) ----------

def draft_switches(path: Path = DRAFT_SWITCHES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")).get("switches", {})


def check_draft_spread_and_cap(spread_changed_on: Optional[date], reset_date: date, periodicity_months: Optional[int],
                               switches: dict) -> list[RuleResult]:
    out = []
    if switches.get("spread_freeze_3y", False):
        if spread_changed_on is None:
            out.append(_r("DR-01", "VERIFY", "draft: spread freeze",
                          "Spread change date not recorded.", "INSUFFICIENT_EVIDENCE", kind="REGULATORY",
                          rule_status="DRAFT"))
        elif reset_date < date(spread_changed_on.year + 3, spread_changed_on.month, spread_changed_on.day):
            out.append(_r("DR-01", "OBSERVATION", "draft: spread freeze",
                          "Non-CRP spread component changed within three years (draft rule, not binding).",
                          kind="REGULATORY", rule_status="DRAFT"))
        else:
            out.append(_r("DR-01", "PASS", "draft: spread freeze", "No spread change inside the draft three-year window.",
                          kind="REGULATORY", rule_status="DRAFT"))
    if switches.get("reset_cap_3m", False):
        if periodicity_months is None:
            out.append(_r("DR-02", "VERIFY", "draft: reset cap", "Reset periodicity not recorded.",
                          "INSUFFICIENT_EVIDENCE", kind="REGULATORY", rule_status="DRAFT"))
        elif periodicity_months > 3:
            out.append(_r("DR-02", "OBSERVATION", "draft: reset cap",
                          f"Reset every {periodicity_months} months exceeds the draft three-month cap (not binding).",
                          kind="REGULATORY", rule_status="DRAFT"))
        else:
            out.append(_r("DR-02", "PASS", "draft: reset cap", "Reset periodicity within the draft cap.",
                          kind="REGULATORY", rule_status="DRAFT"))
    return out


# ---- spread-lock conflict (both readings shown, neither chosen) ---------------

def spread_lock_conflict() -> RuleResult:
    return _r("SL-01", "VERIFY", "spread lock (2025 status)",
              "Sources disagree on whether a three-year spread lock was removed in 2025. Reading A: removed. "
              "Reading B: still in force. Neither is applied; a reviewer must resolve it.",
              "SOURCE_CONFLICT", unresolved=("conflicting sources",))


# ---- credit reporting (CR-01 to CR-03) -----------------------------------------

def check_credit(report_date: Optional[date], score_date: Optional[date], audit_date: date,
                 report_frequency_weekly: Optional[bool]) -> list[RuleResult]:
    out = []
    if report_date is None:
        out.append(_r("CR-01", "VERIFY", "credit report date", "Credit report date not recorded.", "INSUFFICIENT_EVIDENCE"))
    elif (audit_date - report_date).days > CREDIT_STALE_DAYS:
        out.append(_r("CR-01", "VERIFY", "credit report date",
                      f"Credit report dated {report_date} is older than {CREDIT_STALE_DAYS} days: stale audit evidence, not a reporting breach."))
    else:
        out.append(_r("CR-01", "PASS", "credit report date", f"Credit report dated {report_date} is current."))
    if score_date is None:
        out.append(_r("CR-02", "VERIFY", "score date", "Score date used in the audit not recorded.", "INSUFFICIENT_EVIDENCE"))
    else:
        out.append(_r("CR-02", "PASS", "score date", f"Score used dated {score_date}."))
    if audit_date >= WEEKLY_REPORTING_FROM:
        if report_frequency_weekly is None:
            out.append(_r("CR-03", "VERIFY", "weekly reporting",
                          "Weekly reporting applies from 1 July 2026 by the brief; the source and scope are not verified.",
                          "INSUFFICIENT_EVIDENCE"))
        elif not report_frequency_weekly:
            out.append(_r("CR-03", "VERIFY", "weekly reporting",
                          "Reporting frequency is not weekly; requirement scope not verified, so not a confirmed breach."))
        else:
            out.append(_r("CR-03", "PASS", "weekly reporting", "Weekly reporting recorded."))
    else:
        out.append(_r("CR-03", "NOT_APPLICABLE", "weekly reporting", "Before 1 July 2026."))
    return out
