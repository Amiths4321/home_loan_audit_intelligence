"""Executive progress counts (pure)."""
from datetime import datetime, timedelta, timezone

from src.analytics.progress_counts import cases_by_status, tasks_by_sla

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def test_cases_by_status_counts_and_names_blanks():
    counts = cases_by_status(["Draft", "Draft", "Approved", None, "  "])
    assert counts == {"Draft": 2, "Approved": 1, "Not set": 2}


def test_tasks_by_sla_skips_empty_states_and_keeps_order():
    rows = [("OPEN", NOW - timedelta(days=1)), ("OPEN", NOW + timedelta(days=5)), ("DONE", None),
            ("IN_PROGRESS", NOW + timedelta(hours=3))]
    assert tasks_by_sla(rows, NOW) == {"Overdue": 1, "Due within 24h": 1, "On track": 1, "Closed": 1}
