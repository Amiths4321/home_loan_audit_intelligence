"""Rate-reset, repo-rate, draft-switch, spread-lock and credit rules. Synthetic data only."""
from datetime import date
from decimal import Decimal

from src.audit_engine.loan_calc import calculate_emi
from src.regulatory.rate_and_credit import (
    RepoRate, Reset, check_credit, check_draft_spread_and_cap, check_reset, draft_switches, load_repo_rate,
    repo_rate_check, spread_lock_conflict,
)


def _reset(**over):
    base = dict(reset_date=date(2027, 4, 1), old_rate_pct=Decimal("8.50"), new_rate_pct=Decimal("8.50"),
                principal_outstanding=Decimal("4000000"), remaining_months=180, recorded_emi=None,
                recorded_months=180, borrower_notified=True, benchmark_name="Synthetic benchmark")
    base.update(over)
    return Reset(**base)


def _by(results, rid):
    return next(r for r in results if r.rule_id == rid)


def test_benchmark_linked_reset_passes_and_unlinked_reset_is_verify():
    assert _by(check_reset(_reset()), "RR-01").status == "PASS"
    assert _by(check_reset(_reset(benchmark_name=None)), "RR-01").status == "VERIFY"


def test_recorded_emi_matching_recalculation_passes():
    emi = calculate_emi(Decimal("4000000"), Decimal("8.50"), 180)
    assert _by(check_reset(_reset(recorded_emi=emi)), "RR-02").status == "PASS"


def test_recorded_emi_off_by_more_than_tolerance_is_verify_not_violation():
    results = check_reset(_reset(recorded_emi=Decimal("30000")))
    rr02 = _by(results, "RR-02")
    assert rr02.status == "VERIFY"
    assert all(r.status != "VIOLATION" for r in results)


def test_rate_increase_without_notice_is_verify():
    results = check_reset(_reset(old_rate_pct=Decimal("8.50"), new_rate_pct=Decimal("9.25"),
                                 recorded_emi=Decimal("1"), borrower_notified=False))
    assert _by(results, "RR-03").status == "VERIFY"


def test_rate_increase_with_notice_passes_rr03():
    results = check_reset(_reset(old_rate_pct=Decimal("8.50"), new_rate_pct=Decimal("9.25"),
                                 recorded_emi=Decimal("1"), borrower_notified=True))
    assert _by(results, "RR-03").status == "PASS"


def test_tenor_extension_without_notice_is_verify():
    results = check_reset(_reset(recorded_months=200, remaining_months=180, borrower_notified=False))
    assert _by(results, "RR-04").status == "VERIFY"


def test_missing_benchmark_and_emi_never_produce_a_violation():
    results = check_reset(_reset(benchmark_name=None, recorded_emi=None, borrower_notified=None))
    assert all(r.status != "VIOLATION" for r in results)


def test_repo_rate_is_not_configured_by_default_and_never_guessed():
    repo = load_repo_rate()
    assert repo.rate_pct is None
    assert repo_rate_check(repo, date(2027, 4, 1)).reason_code == "INSUFFICIENT_EVIDENCE"


def test_repo_rate_older_than_reset_is_stale():
    r = repo_rate_check(RepoRate(Decimal("6.50"), date(2026, 12, 1)), date(2027, 4, 1))
    assert r.status == "VERIFY" and r.reason_code == "STALE_REFERENCE"


def test_repo_rate_covering_reset_passes():
    r = repo_rate_check(RepoRate(Decimal("6.50"), date(2027, 4, 1)), date(2027, 4, 1))
    assert r.status == "PASS"
    assert repo_rate_check(RepoRate(Decimal("6.50"), date(2027, 3, 31)), date(2027, 4, 1)).status == "VERIFY"


def test_draft_rules_are_off_by_default_and_report_only_observation_when_switched_on():
    assert draft_switches() == {"spread_freeze_3y": False, "reset_cap_3m": False}
    assert check_draft_spread_and_cap(date(2027, 1, 1), date(2027, 6, 1), 12, {"spread_freeze_3y": False, "reset_cap_3m": False}) == []
    on = check_draft_spread_and_cap(date(2027, 1, 1), date(2027, 6, 1), 12, {"spread_freeze_3y": True, "reset_cap_3m": True})
    statuses = {r.rule_id: r.status for r in on}
    assert statuses == {"DR-01": "OBSERVATION", "DR-02": "OBSERVATION"}
    assert all(r.rule_status == "DRAFT" for r in on)


def test_three_year_window_boundary_for_spread_freeze():
    sw = {"spread_freeze_3y": True}
    inside = check_draft_spread_and_cap(date(2024, 1, 1), date(2026, 12, 31), None, sw)[0]
    assert inside.status == "OBSERVATION"
    outside = check_draft_spread_and_cap(date(2024, 1, 1), date(2027, 1, 1), None, sw)[0]
    assert outside.status == "PASS"


def test_spread_lock_shows_both_readings_as_verify():
    r = spread_lock_conflict()
    assert r.status == "VERIFY" and r.reason_code == "SOURCE_CONFLICT"
    assert "Reading A" in r.explanation and "Reading B" in r.explanation


def test_stale_credit_report_is_verify_not_breach():
    results = check_credit(date(2026, 1, 1), date(2026, 1, 1), date(2026, 12, 23), True)
    cr01 = _by(results, "CR-01")
    assert cr01.status == "VERIFY" and "not a reporting breach" in cr01.explanation


def test_weekly_reporting_only_after_1_july_2026_and_verify_when_scope_unknown():
    before = _by(check_credit(date(2026, 12, 1), date(2026, 12, 1), date(2026, 6, 30), None), "CR-03")
    assert before.status == "NOT_APPLICABLE"
    after = _by(check_credit(date(2026, 12, 1), date(2026, 12, 1), date(2026, 7, 1), None), "CR-03")
    assert after.status == "VERIFY" and after.reason_code == "INSUFFICIENT_EVIDENCE"


def test_registry_lists_every_new_rule_as_verify_or_draft():
    from src.regulatory.registry import load_registry
    reg = load_registry(today=date(2026, 12, 23))
    for rid in ("RR-01", "RR-02", "RR-03", "RR-04", "RR-05", "DR-01", "DR-02", "SL-01", "CR-01", "CR-02", "CR-03"):
        assert reg.get(rid).status in ("VERIFY", "DRAFT")
        assert reg.get(rid).may_confirm_violation(date(2027, 1, 1)) is False
