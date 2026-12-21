"""Tests for the independent loan calculation engine. All data is fictional."""
from datetime import date
from decimal import Decimal as D

import pytest

from src.audit_engine import loan_calc as lc

P, RATE, N = D("6000000"), D("8.5"), 240  # fictional: 60 lakh, 8.5%, 20 years


# ---------------------------------------------------------------- EMI
def test_emi_regression_value_and_independent_check():
    emi = lc.calculate_emi(P, RATE, N)
    assert emi == D("52069.39")
    # independent re-derivation with floats (tolerance 1 paisa)
    r = 8.5 / 1200
    ref = 6_000_000 * r * (1 + r) ** 240 / ((1 + r) ** 240 - 1)
    assert abs(float(emi) - ref) < 0.01


def test_emi_zero_rate_is_straight_division():
    assert lc.calculate_emi(1200000, 0, 120) == D("10000.00")


def test_emi_accepts_currency_strings_and_rejects_bad_input():
    assert lc.calculate_emi("INR 6,000,000", "8.50", "240") == D("52069.39")
    for bad in [(0, 8, 12), (-5, 8, 12), (1000, -1, 12), (1000, 101, 12), (1000, 8, 0),
                (1000, 8, 601), (1000, 8, 12.5), ("abc", 8, 12), (None, 8, 12), (float("nan"), 8, 12),
                (True, 8, 12)]:
        with pytest.raises(lc.LoanInputError):
            lc.calculate_emi(*bad)


def test_emi_boundaries():
    assert lc.calculate_emi(1000, 8, 1) == D("1006.67")  # one instalment: principal + one month
    assert lc.calculate_emi(1000, 100, 600) > 0
    assert lc.calculate_emi(D("0.01"), 0, 1) == D("0.01")


# ---------------------------------------------------------------- schedule
def test_schedule_closes_exactly_and_sums_consistently():
    s = lc.build_schedule(P, RATE, N)
    assert len(s) == N and s[-1].closing == 0
    assert sum(r.principal for r in s) == P  # principal repaid exactly
    for a, b in zip(s, s[1:]):
        assert a.closing == b.opening
    for r in s:
        assert r.interest + r.principal == r.payment
        assert r.interest == (r.opening * D("8.5") / 1200).quantize(D("0.01"), rounding="ROUND_HALF_UP")
    # final instalment differs from EMI only by accumulated rounding
    assert abs(s[-1].payment - lc.calculate_emi(P, RATE, N)) < D("5")


def test_schedule_total_interest_matches_total_paid():
    s = lc.build_schedule(P, RATE, N)
    assert lc.total_paid(s) == P + lc.total_interest(s)


def test_schedule_dates_clamp_month_end():
    s = lc.build_schedule(100000, 9, 4, first_due=date(2026, 1, 31))
    assert [r.due_date for r in s] == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]


def test_instalment_helpers_and_outstanding():
    s = lc.build_schedule(P, RATE, N)
    assert lc.outstanding_after(s, 0) == P
    assert lc.outstanding_after(s, 1) == D("5990430.61")
    assert lc.outstanding_after(s, N) == 0
    assert lc.interest_for_instalment(P, RATE, N, 1) == D("42500.00")
    assert lc.principal_for_instalment(P, RATE, N, 1) == D("9569.39")
    with pytest.raises(lc.LoanInputError):
        lc.outstanding_after(s, N + 1)


def test_negative_amortisation_rejected():
    with pytest.raises(lc.LoanInputError):
        lc.build_schedule(1_000_000, 12, 120, emi=5000)  # interest alone is 10,000


def test_input_not_mutated():
    pp, rr = {3: "1000"}, {5: "9"}
    lc.build_schedule(100000, 8, 12, part_payments=pp, rate_resets=rr)
    assert pp == {3: "1000"} and rr == {5: "9"}


# ---------------------------------------------------------------- prepayment / part payment
def test_prepayment_reduce_tenure_saves_interest_and_months():
    imp = lc.prepayment_impact(P, RATE, N, 12, 500000)
    assert imp.interest_saved > 0 and imp.months_saved > 0 and imp.revised_months < N
    base = lc.build_schedule(P, RATE, N)
    rev = lc.build_schedule(P, RATE, N, part_payments={12: 500000})
    assert rev[11].prepayment == D("500000") and rev[11].closing == base[11].closing - D("500000")
    assert rev[-1].closing == 0


def test_prepayment_reduce_emi_keeps_tenure_lowers_emi():
    rev = lc.build_schedule(P, RATE, N, part_payments={12: 500000}, prepay_mode="reduce_emi")
    assert len(rev) == N and rev[12].payment < rev[0].payment and rev[-1].closing == 0
    imp = lc.prepayment_impact(P, RATE, N, 12, 500000, "reduce_emi")
    assert imp.months_saved == 0 and imp.interest_saved > 0 and imp.revised_emi == rev[12].payment


def test_part_payment_larger_than_balance_clears_loan():
    rev = lc.build_schedule(100000, 8, 12, part_payments={3: 10_000_000})
    assert len(rev) == 3 and rev[-1].closing == 0 and rev[-1].prepayment < D("10000000")


@pytest.mark.parametrize("bad", [{0: 1000}, {12: 1000}, {13: 1000}, {3: 0}, {3: -5}, {3: "x"}])
def test_invalid_part_payments_rejected(bad):
    with pytest.raises(lc.LoanInputError):
        lc.build_schedule(100000, 8, 12, part_payments=bad)


def test_foreclosure_amount():
    s = lc.build_schedule(P, RATE, N)
    assert lc.foreclosure_amount(s, 12, "0") == lc.outstanding_after(s, 12)
    assert lc.foreclosure_amount(s, 12, "2") == lc.money(lc.outstanding_after(s, 12) * D("1.02"))
    with pytest.raises(lc.LoanInputError):
        lc.foreclosure_amount(s, 12, "-1")


# ---------------------------------------------------------------- rate reset
def test_rate_reset_keep_tenure_recomputes_emi():
    s = lc.build_schedule(P, RATE, N, rate_resets={25: "9.5"})
    assert len(s) == N and s[-1].closing == 0
    assert s[23].rate == D("8.5") and s[24].rate == D("9.5")
    assert s[24].payment > s[23].payment


def test_rate_reset_keep_emi_extends_tenure_when_rate_rises():
    s = lc.build_schedule(P, RATE, N, rate_resets={25: "10"}, reset_mode="keep_emi")
    assert len(s) > N and s[-1].closing == 0
    assert s[24].payment == s[0].payment


def test_rate_reset_keep_emi_shortens_when_rate_falls():
    s = lc.build_schedule(P, RATE, N, rate_resets={25: "7"}, reset_mode="keep_emi")
    assert len(s) < N and s[-1].closing == 0


def test_invalid_reset_rejected():
    for bad in ({1: 9}, {N + 1: 9}, {5: -1}, {5: 101}):
        with pytest.raises(lc.LoanInputError):
            lc.build_schedule(P, RATE, N, rate_resets=bad)
    with pytest.raises(lc.LoanInputError):
        lc.build_schedule(P, RATE, N, reset_mode="bogus")


# ---------------------------------------------------------------- LTV and fees
def test_ltv():
    assert lc.loan_to_value(6000000, 8000000) == D("75.00")
    assert lc.loan_to_value(1, 3) == D("33.33")
    assert lc.loan_to_value(0, 100) == D("0.00")
    for bad in ((100, 0), (100, -1), (-1, 100)):
        with pytest.raises(lc.LoanInputError):
            lc.loan_to_value(*bad)


def test_processing_fee_bounds_and_gst():
    assert lc.processing_fee(6000000, "0.5") == D("30000.00")
    assert lc.processing_fee(6000000, "0.5", gst_percent="18") == D("35400.00")
    assert lc.processing_fee(100000, "0.5", minimum=1000) == D("1000.00")
    assert lc.processing_fee(6000000, "0.5", maximum=25000) == D("25000.00")
    with pytest.raises(lc.LoanInputError):
        lc.processing_fee(0, 1)


# ---------------------------------------------------------------- verification
def test_verify_match_rounding_tolerance_discrepancy():
    ev = {"document": "Sanction letter", "page": 2}
    assert lc.verify_value("emi", "52069.39", "52069.39", "m", evidence=ev).result == lc.MATCH
    assert lc.verify_value("emi", "52069.40", "52069.39", "m").result == lc.ROUNDING
    assert lc.verify_value("emi", "52069", "52069.39", "m").result == lc.WITHIN
    v = lc.verify_value("emi", "52500", "52069.39", "m", evidence=ev)
    assert v.result == lc.DISCREPANCY and v.difference == D("430.61") and v.needs_review
    assert v.evidence == ev and v.extracted == D("52500") and v.calculated == D("52069.39")


def test_boundary_exactly_at_tolerance_is_not_a_discrepancy():
    assert lc.verify_value("x", "101.00", "100.00", "m", tolerance="1.00").result == lc.WITHIN
    assert lc.verify_value("x", "101.01", "100.00", "m", tolerance="1.00").result == lc.DISCREPANCY


def test_unreadable_or_missing_is_not_a_pass():
    assert lc.verify_value("emi", "n/a", "100", "m").result == lc.NOT_VERIFIABLE
    assert lc.verify_value("emi", None, "100", "m").needs_review
    assert lc.verify_value("emi", "100", None, "m").result == lc.NOT_VERIFIABLE


def test_invalid_tolerances_rejected():
    with pytest.raises(lc.LoanInputError):
        lc.verify_value("x", 1, 1, "m", tolerance="-1")
    with pytest.raises(lc.LoanInputError):
        lc.verify_value("x", 1, 1, "m", tolerance="0.5", rounding_tolerance="1")


def test_verify_loan_terms_emi_ltv_fee():
    extracted = {"principal": "6000000", "annual_rate": "8.5", "tenure_months": 240, "emi": "52,069",
                 "property_value": "8000000", "ltv_percent": "75", "processing_fee": "30000",
                 "processing_fee_percent": "0.5"}
    ev = {"emi": {"document": "Agreement", "page": 3}}
    out = {v.field: v for v in lc.verify_loan_terms(extracted, evidence=ev)}
    assert out["emi"].result == lc.WITHIN and out["emi"].evidence["page"] == 3
    assert out["ltv_percent"].result == lc.MATCH
    assert out["processing_fee"].result == lc.MATCH
    assert extracted["emi"] == "52,069"  # input untouched


def test_verify_loan_terms_wrong_emi_flagged_and_missing_inputs_not_verifiable():
    bad = lc.verify_loan_terms({"principal": 6000000, "annual_rate": 8.5, "tenure_months": 240, "emi": 60000})
    assert bad[0].result == lc.DISCREPANCY
    missing = lc.verify_loan_terms({"emi": 60000})
    assert missing[0].result == lc.NOT_VERIFIABLE and "unusable" in missing[0].note


def test_compare_schedule_detects_tampered_missing_duplicate_and_extra_rows():
    comp = lc.build_schedule(100000, 9, 6)
    rows = [{"number": r.number, "interest": r.interest, "principal": r.principal, "closing": r.closing} for r in comp]
    assert all(v.result == lc.MATCH for v in lc.compare_schedule(rows, comp))
    rows[1]["interest"] = D("999.00")          # tampered
    rows.append({"number": 3, "principal": "1"})  # duplicate
    rows.append({"number": 99, "principal": "1"})  # outside
    del rows[4]                                   # row 5 missing
    out = lc.compare_schedule(rows, comp)
    bad = {(v.field, v.note) for v in out if v.result == lc.DISCREPANCY}
    assert ("row 2 interest", "") in bad
    assert ("row 3", "duplicate instalment number") in bad
    assert ("row 99", "instalment outside calculated schedule") in bad
    assert ("row 5", "instalment missing from extracted schedule") in bad


# ---------------------------------------------------------------- repayment reconciliation
def test_reconcile_payments_states():
    s = lc.build_schedule(100000, 9, 12, first_due=date(2026, 1, 5))
    emi = s[0].payment
    asof = date(2026, 3, 31)  # instalments 1-3 due
    ok = lc.reconcile_payments(s, [(date(2026, 1, 5), emi), (date(2026, 2, 5), emi), (date(2026, 3, 5), emi)], asof)
    assert ok.result == "UP_TO_DATE" and ok.instalments_due == 3
    short = lc.reconcile_payments(s, [(date(2026, 1, 5), emi)], asof)
    assert short.result == "ARREARS" and short.difference == -(emi * 2)
    extra = lc.reconcile_payments(s, [(date(2026, 1, 5), emi * 5)], asof)
    assert extra.result == "EXCESS_PAID"
    late = lc.reconcile_payments(s, [(date(2026, 4, 5), emi)], asof)
    assert late.amount_paid == 0 and late.notes


def test_reconcile_payments_rejects_bad_input():
    s = lc.build_schedule(100000, 9, 12, first_due=date(2026, 1, 5))
    with pytest.raises(lc.LoanInputError):
        lc.reconcile_payments(s, [(date(2026, 1, 5), -5)], date(2026, 2, 1))
    with pytest.raises(lc.LoanInputError):
        lc.reconcile_payments(lc.build_schedule(100000, 9, 12), [], date(2026, 2, 1))  # no dates


def test_prepayment_included_in_amount_due():
    s = lc.build_schedule(100000, 9, 12, first_due=date(2026, 1, 5), part_payments={1: 10000})
    r = lc.reconcile_payments(s, [(date(2026, 1, 5), s[0].payment + 10000)], date(2026, 1, 31))
    assert r.result == "UP_TO_DATE"
