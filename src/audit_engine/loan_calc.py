"""Independent home-loan financial verification engine (Decimal arithmetic only).

Pure functions: no database, no network, no mutation of inputs. Nothing here edits
an extracted value - every comparison returns a ``Verification`` that keeps the
extracted value, the calculated value, the difference, the tolerance, the method
and the source evidence side by side.

Conventions (stated so an auditor can challenge them):
* Monthly reducing-balance loan; monthly rate = annual rate / 12 / 100.
* Interest per instalment is rounded to 0.01 with ROUND_HALF_UP; the EMI is
  rounded the same way; the final instalment absorbs the rounding residue.
* No day-count / broken-period interest; first instalment is one full month.
  Real lender schedules that use actual/365 will differ - differences beyond the
  tolerance are reported as discrepancies, never silently corrected.
* A calculated value is evidence for a human reviewer, not a finding by itself.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Iterable, Mapping, Sequence

CENT = Decimal("0.01")
MAX_TENURE_MONTHS = 600
MAX_ROWS = 1200
DEFAULT_ROUNDING_TOLERANCE = Decimal("1.00")  # rupees


class LoanInputError(ValueError):
    """Invalid financial input (rejected, never coerced)."""


# ------------------------------------------------------------------ parsing
_MONEY_JUNK = re.compile(r"(?i)(inr|rs\.?|₹|,|\s)")


def to_decimal(value, name: str = "value") -> Decimal:
    """Convert str/int/Decimal (and float via repr) to a finite Decimal."""
    if isinstance(value, bool) or value is None:
        raise LoanInputError(f"{name} is missing or not numeric")
    if isinstance(value, Decimal):
        out = value
    else:
        text = _MONEY_JUNK.sub("", str(value))
        if text.startswith("(") and text.endswith(")"):
            text = "-" + text[1:-1]
        try:
            out = Decimal(text)
        except InvalidOperation as exc:
            raise LoanInputError(f"{name} is not a number") from exc
    if not out.is_finite():
        raise LoanInputError(f"{name} is not finite")
    return out


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _validate_loan(principal, annual_rate, months):
    p = to_decimal(principal, "principal")
    r = to_decimal(annual_rate, "annual rate")
    if p <= 0:
        raise LoanInputError("principal must be greater than zero")
    if r < 0 or r > 100:
        raise LoanInputError("annual rate must be between 0 and 100 percent")
    n = to_decimal(months, "tenure")
    if n != n.to_integral_value() or not (1 <= n <= MAX_TENURE_MONTHS):
        raise LoanInputError(f"tenure must be a whole number of months between 1 and {MAX_TENURE_MONTHS}")
    return p, r, int(n)


def _monthly_rate(annual_rate: Decimal) -> Decimal:
    return annual_rate / Decimal(1200)


# ------------------------------------------------------------------ EMI
def calculate_emi(principal, annual_rate, months) -> Decimal:
    """EMI = P r (1+r)^n / ((1+r)^n - 1); P/n when the rate is zero. Rounded to 0.01."""
    p, rate, n = _validate_loan(principal, annual_rate, months)
    return _emi(p, _monthly_rate(rate), n)


def _emi(p: Decimal, r: Decimal, n: int) -> Decimal:
    if p <= 0:
        return Decimal("0.00")
    with localcontext() as ctx:
        ctx.prec = 60
        if r == 0:
            return money(p / n)
        growth = (1 + r) ** n
        return money(p * r * growth / (growth - 1))


# ------------------------------------------------------------------ schedule
@dataclass(frozen=True)
class Instalment:
    number: int
    due_date: date | None
    rate: Decimal
    opening: Decimal
    interest: Decimal
    principal: Decimal
    payment: Decimal  # interest + principal (scheduled instalment)
    prepayment: Decimal  # extra principal paid after this instalment
    closing: Decimal


def add_months(start: date, months: int) -> date:
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def build_schedule(
    principal,
    annual_rate,
    months,
    *,
    emi=None,
    first_due: date | None = None,
    part_payments: Mapping[int, object] | None = None,
    rate_resets: Mapping[int, object] | None = None,
    reset_mode: str = "keep_tenure",
    prepay_mode: str = "reduce_tenure",
) -> list[Instalment]:
    """Amortisation schedule.

    part_payments: {k: amount} - extra principal paid right after instalment k.
    rate_resets:   {n: new_annual_rate} - new rate applies from instalment n onward.
    reset_mode:    "keep_tenure" (EMI recomputed) or "keep_emi" (tenure changes).
    prepay_mode:   "reduce_tenure" (EMI kept, loan ends sooner) or "reduce_emi".
    """
    p, rate, n_total = _validate_loan(principal, annual_rate, months)
    if reset_mode not in {"keep_tenure", "keep_emi"}:
        raise LoanInputError("reset_mode must be keep_tenure or keep_emi")
    if prepay_mode not in {"reduce_tenure", "reduce_emi"}:
        raise LoanInputError("prepay_mode must be reduce_tenure or reduce_emi")
    extras = {}
    for k, amount in (part_payments or {}).items():
        a = to_decimal(amount, "part-payment")
        if a <= 0 or int(k) != k or not (1 <= int(k) < n_total):
            raise LoanInputError("part-payment needs a positive amount after an instalment inside the tenure")
        extras[int(k)] = a
    resets = {}
    for k, new_rate in (rate_resets or {}).items():
        v = to_decimal(new_rate, "reset rate")
        if v < 0 or v > 100 or int(k) != k or not (2 <= int(k) <= n_total):
            raise LoanInputError("rate reset needs a rate within 0-100 and an instalment within 2..tenure")
        resets[int(k)] = v

    r = _monthly_rate(rate)
    payment = to_decimal(emi, "emi") if emi is not None else _emi(p, r, n_total)
    if payment <= 0:
        raise LoanInputError("EMI must be greater than zero")
    extendable = reset_mode == "keep_emi" and bool(resets)
    limit = MAX_ROWS if extendable else n_total
    balance, rows, n = money(p), [], 0
    while balance > 0:
        n += 1
        if n > limit:
            raise LoanInputError("schedule does not close within the allowed term")
        if n in resets:
            rate = resets[n]
            r = _monthly_rate(rate)
            if reset_mode == "keep_tenure":
                payment = _emi(balance, r, n_total - n + 1)
        interest = money(balance * r)
        if payment <= interest:
            raise LoanInputError("EMI does not cover the interest (negative amortisation)")
        last = (n == n_total and not extendable) or balance + interest <= payment
        princ = balance if last else payment - interest
        pay = princ + interest
        closing = balance - princ
        extra = Decimal("0.00")
        if not last and n in extras:
            extra = min(extras[n], closing)
            closing -= extra
        rows.append(
            Instalment(
                n,
                add_months(first_due, n - 1) if first_due else None,
                rate, balance, interest, princ, pay, extra, closing,
            )
        )
        balance = closing
        if extra and prepay_mode == "reduce_emi" and balance > 0 and n < n_total:
            payment = _emi(balance, r, n_total - n)
    return rows


def total_interest(schedule: Sequence[Instalment]) -> Decimal:
    return sum((row.interest for row in schedule), Decimal("0.00"))


def total_paid(schedule: Sequence[Instalment]) -> Decimal:
    return sum((row.payment + row.prepayment for row in schedule), Decimal("0.00"))


def interest_for_instalment(principal, annual_rate, months, number: int) -> Decimal:
    return _row(build_schedule(principal, annual_rate, months), number).interest


def principal_for_instalment(principal, annual_rate, months, number: int) -> Decimal:
    return _row(build_schedule(principal, annual_rate, months), number).principal


def _row(schedule: Sequence[Instalment], number: int) -> Instalment:
    if not 1 <= number <= len(schedule):
        raise LoanInputError("instalment number is outside the schedule")
    return schedule[number - 1]


def outstanding_after(schedule: Sequence[Instalment], number: int) -> Decimal:
    """Outstanding principal after instalment ``number`` (0 = at disbursement)."""
    if number == 0:
        return schedule[0].opening
    return _row(schedule, number).closing


# ------------------------------------------------------------------ prepayment
@dataclass(frozen=True)
class PrepaymentImpact:
    amount: Decimal
    after_instalment: int
    mode: str
    baseline_interest: Decimal
    revised_interest: Decimal
    interest_saved: Decimal
    baseline_months: int
    revised_months: int
    months_saved: int
    revised_emi: Decimal


def prepayment_impact(principal, annual_rate, months, after_instalment: int, amount, mode="reduce_tenure") -> PrepaymentImpact:
    base = build_schedule(principal, annual_rate, months)
    rev = build_schedule(principal, annual_rate, months, part_payments={after_instalment: amount}, prepay_mode=mode)
    revised_emi = rev[min(after_instalment, len(rev) - 1)].payment if mode == "reduce_emi" else rev[0].payment
    return PrepaymentImpact(
        to_decimal(amount), after_instalment, mode,
        total_interest(base), total_interest(rev), total_interest(base) - total_interest(rev),
        len(base), len(rev), len(base) - len(rev), revised_emi,
    )


def foreclosure_amount(schedule: Sequence[Instalment], after_instalment: int, charge_percent="0") -> Decimal:
    """Outstanding principal plus a foreclosure charge (percent of outstanding)."""
    out = outstanding_after(schedule, after_instalment)
    pct = to_decimal(charge_percent, "foreclosure charge")
    if pct < 0 or pct > 100:
        raise LoanInputError("foreclosure charge must be between 0 and 100 percent")
    return money(out + out * pct / 100)


# ------------------------------------------------------------------ LTV, fees
def loan_to_value(loan_amount, property_value) -> Decimal:
    loan, value = to_decimal(loan_amount, "loan amount"), to_decimal(property_value, "property value")
    if value <= 0:
        raise LoanInputError("property value must be greater than zero")
    if loan < 0:
        raise LoanInputError("loan amount cannot be negative")
    return (loan / value * 100).quantize(CENT, rounding=ROUND_HALF_UP)


def processing_fee(loan_amount, percent, *, minimum=None, maximum=None, gst_percent="0") -> Decimal:
    """Fee = loan * percent, bounded by optional min/max, plus GST on the fee."""
    loan, pct = to_decimal(loan_amount, "loan amount"), to_decimal(percent, "fee percent")
    gst = to_decimal(gst_percent, "GST percent")
    if loan <= 0 or pct < 0 or pct > 100 or gst < 0 or gst > 100:
        raise LoanInputError("invalid processing fee inputs")
    fee = loan * pct / 100
    if minimum is not None:
        fee = max(fee, to_decimal(minimum, "minimum fee"))
    if maximum is not None:
        fee = min(fee, to_decimal(maximum, "maximum fee"))
    return money(fee + fee * gst / 100)


# ------------------------------------------------------------------ verification
MATCH, ROUNDING, WITHIN, DISCREPANCY, NOT_VERIFIABLE = (
    "MATCH", "ROUNDING_DIFFERENCE", "WITHIN_TOLERANCE", "DISCREPANCY", "NOT_VERIFIABLE",
)


@dataclass(frozen=True)
class Verification:
    field: str
    extracted: Decimal | None
    calculated: Decimal | None
    difference: Decimal | None  # extracted - calculated
    tolerance: Decimal
    method: str
    evidence: Mapping[str, object] = field(default_factory=dict)  # document, page, text...
    result: str = NOT_VERIFIABLE
    note: str = ""

    @property
    def needs_review(self) -> bool:
        return self.result in {DISCREPANCY, NOT_VERIFIABLE}


def verify_value(
    name: str,
    extracted,
    calculated,
    method: str,
    *,
    tolerance=DEFAULT_ROUNDING_TOLERANCE,
    rounding_tolerance=Decimal("0.01"),
    evidence: Mapping[str, object] | None = None,
) -> Verification:
    """Compare an extracted value with an independently calculated one.

    exact -> MATCH; |diff| <= rounding_tolerance -> ROUNDING_DIFFERENCE (acceptable);
    |diff| <= tolerance -> WITHIN_TOLERANCE (acceptable, recorded);
    otherwise DISCREPANCY. An unreadable extracted value is NOT_VERIFIABLE, never a pass.
    Inputs are not altered.
    """
    tol = to_decimal(tolerance, "tolerance")
    rtol = to_decimal(rounding_tolerance, "rounding tolerance")
    if tol < 0 or rtol < 0 or rtol > tol:
        raise LoanInputError("tolerances must satisfy 0 <= rounding_tolerance <= tolerance")
    ev = dict(evidence or {})
    calc = None if calculated is None else to_decimal(calculated, "calculated value")
    try:
        ext = to_decimal(extracted, "extracted value")
    except LoanInputError:
        return Verification(name, None, calc, None, tol, method, ev, NOT_VERIFIABLE,
                            "extracted value missing or unreadable")
    if calc is None:
        return Verification(name, ext, None, None, tol, method, ev, NOT_VERIFIABLE, "no calculated value")
    diff = ext - calc
    gap = abs(diff)
    result = MATCH if gap == 0 else ROUNDING if gap <= rtol else WITHIN if gap <= tol else DISCREPANCY
    return Verification(name, ext, calc, diff, tol, method, ev, result)


def verify_loan_terms(extracted: Mapping[str, object], *, evidence: Mapping[str, Mapping[str, object]] | None = None,
                      tolerance=DEFAULT_ROUNDING_TOLERANCE) -> list[Verification]:
    """Verify EMI (and LTV, processing fee when supplied) from extracted terms.

    Keys: principal, annual_rate, tenure_months, emi, property_value, ltv_percent,
    processing_fee, processing_fee_percent, gst_percent. Missing inputs give NOT_VERIFIABLE.
    """
    ev = evidence or {}
    out: list[Verification] = []
    g = extracted.get

    def attempt(name, compute, method, tol=tolerance, rtol="0.01"):
        try:
            calculated = compute()
        except (LoanInputError, TypeError, ValueError) as exc:
            out.append(Verification(name, None, None, None, to_decimal(tol), method, dict(ev.get(name, {})),
                                    NOT_VERIFIABLE, f"inputs unusable: {exc}"))
            return
        out.append(verify_value(name, g(name), calculated, method, tolerance=tol,
                                rounding_tolerance=rtol, evidence=ev.get(name)))

    if g("emi") is not None:
        attempt("emi", lambda: calculate_emi(g("principal"), g("annual_rate"), g("tenure_months")),
                "reducing-balance EMI formula, monthly compounding")
    if g("ltv_percent") is not None:
        attempt("ltv_percent", lambda: loan_to_value(g("principal"), g("property_value")),
                "loan / property value x 100", tol="0.5", rtol="0.01")
    if g("processing_fee") is not None:
        attempt("processing_fee", lambda: processing_fee(g("principal"), g("processing_fee_percent"),
                                                         gst_percent=g("gst_percent") or 0),
                "loan x fee % (+GST)")
    return out


def compare_schedule(
    extracted_rows: Sequence[Mapping[str, object]],
    computed: Sequence[Instalment],
    *,
    tolerance=DEFAULT_ROUNDING_TOLERANCE,
    evidence: Mapping[str, object] | None = None,
) -> list[Verification]:
    """Row-by-row check of an extracted schedule (keys: number, interest, principal, closing).

    Extra, missing and out-of-range rows are reported as DISCREPANCY / NOT_VERIFIABLE.
    """
    out: list[Verification] = []
    seen = set()
    for raw in extracted_rows:
        try:
            number = int(raw.get("number"))
        except (TypeError, ValueError):
            out.append(Verification("row", None, None, None, to_decimal(tolerance), "schedule comparison",
                                    dict(evidence or {}), NOT_VERIFIABLE, "row has no usable number"))
            continue
        if number in seen:
            out.append(Verification(f"row {number}", None, None, None, to_decimal(tolerance), "schedule comparison",
                                    dict(evidence or {}), DISCREPANCY, "duplicate instalment number"))
            continue
        seen.add(number)
        if not 1 <= number <= len(computed):
            out.append(Verification(f"row {number}", None, None, None, to_decimal(tolerance), "schedule comparison",
                                    dict(evidence or {}), DISCREPANCY, "instalment outside calculated schedule"))
            continue
        calc = computed[number - 1]
        for key in ("interest", "principal", "closing"):
            if raw.get(key) is not None:
                out.append(verify_value(f"row {number} {key}", raw[key], getattr(calc, key),
                                        "amortisation schedule", tolerance=tolerance,
                                        evidence={**(evidence or {}), "row": number}))
    for number in range(1, len(computed) + 1):
        if number not in seen:
            out.append(Verification(f"row {number}", None, None, None, to_decimal(tolerance), "schedule comparison",
                                    dict(evidence or {}), DISCREPANCY, "instalment missing from extracted schedule"))
    return out


# ------------------------------------------------------------------ repayment reconciliation
@dataclass(frozen=True)
class RepaymentReconciliation:
    as_of: date
    instalments_due: int
    amount_due: Decimal
    amount_paid: Decimal
    difference: Decimal  # paid - due (negative = arrears)
    tolerance: Decimal
    result: str  # UP_TO_DATE | ARREARS | EXCESS_PAID
    notes: tuple[str, ...] = ()


def reconcile_payments(
    schedule: Sequence[Instalment],
    payments: Iterable[tuple[date, object]],
    as_of: date,
    *,
    tolerance=DEFAULT_ROUNDING_TOLERANCE,
) -> RepaymentReconciliation:
    """Compare instalments due up to ``as_of`` with payments received up to ``as_of``."""
    tol = to_decimal(tolerance, "tolerance")
    if any(row.due_date is None for row in schedule):
        raise LoanInputError("schedule needs due dates (pass first_due) to reconcile payments")
    due_rows = [row for row in schedule if row.due_date <= as_of]
    due = sum((row.payment + row.prepayment for row in due_rows), Decimal("0.00"))
    notes, paid = [], Decimal("0.00")
    for when, amount in payments:
        a = to_decimal(amount, "payment")
        if a <= 0:
            raise LoanInputError("payments must be positive")
        if when <= as_of:
            paid += a
        else:
            notes.append(f"payment dated {when.isoformat()} is after the as-of date and was ignored")
    diff = paid - due
    result = "UP_TO_DATE" if abs(diff) <= tol else ("ARREARS" if diff < 0 else "EXCESS_PAID")
    return RepaymentReconciliation(as_of, len(due_rows), due, paid, diff, tol, result, tuple(notes))
