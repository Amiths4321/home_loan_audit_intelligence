"""Maker-checker segregation tests. Synthetic identities only; no database."""
import pytest

from src.workflow import segregation as s


def _d(**kw):
    base = dict(item_id="F1", maker_id="maker_a", decider_id="checker_b",
                decider_role="AUDIT_CHECKER", decision="ACCEPTED", reason="")
    base.update(kw)
    return s.Decision(**base)


def test_different_checker_may_accept():
    assert s.can_decide(_d()) is True


def test_maker_cannot_decide_own_item_even_with_case_or_space_difference():
    with pytest.raises(s.SegregationError, match="maker cannot"):
        s.check_decision(_d(decider_id="  MAKER_A "))


def test_role_without_decision_rights_is_refused():
    with pytest.raises(s.SegregationError, match="not permitted"):
        s.check_decision(_d(decider_role="BRANCH_MAKER"))


def test_return_or_reject_requires_reason():
    with pytest.raises(s.SegregationError, match="reason is required"):
        s.check_decision(_d(decision="REJECTED", reason="   "))
    assert s.can_decide(_d(decision="REJECTED", reason="Signature missing on page 2")) is True


def test_missing_decider_identity_is_refused():
    with pytest.raises(s.SegregationError):
        s.check_decision(_d(decider_id=""))


def test_can_decide_returns_false_instead_of_raising():
    assert s.can_decide(_d(decider_id="maker_a")) is False
