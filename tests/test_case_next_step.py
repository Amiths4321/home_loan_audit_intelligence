"""Next step for a case (pure)."""
from src.ui.case_next import next_step


def test_closed_case_needs_no_action():
    assert "closed" in next_step(status="Approved", scanned=True, critical_open=0, reviewer="a").headline.lower()


def test_unscanned_case_asks_for_a_scan_first():
    step = next_step(status="Draft", scanned=False, critical_open=0, reviewer=None)
    assert "scan" in step.headline.lower()


def test_critical_items_come_before_assignment():
    step = next_step(status="Under Review", scanned=True, critical_open=2, reviewer=None)
    assert step.headline == "Resolve 2 critical items before approval."


def test_single_critical_item_uses_singular():
    assert "1 critical item" in next_step(status="Draft", scanned=True, critical_open=1, reviewer="a").headline


def test_unassigned_reviewer_is_asked_to_assign():
    step = next_step(status="Draft", scanned=True, critical_open=0, reviewer="Unassigned")
    assert step.headline == "Assign a reviewer to this case."


def test_ready_case_points_to_review():
    step = next_step(status="Draft", scanned=True, critical_open=0, reviewer="auditor1")
    assert "submit for approval" in step.headline
