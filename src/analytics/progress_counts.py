"""Counts for the executive progress charts (pure logic on rows already read)."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Iterable

from src.workflow.tasks import sla_state

ORDER_SLA = ("OVERDUE", "DUE_SOON", "ON_TRACK", "NO_DUE_DATE", "CLOSED")


def cases_by_status(statuses: Iterable[str | None]) -> dict[str, int]:
    """Case counts per status, blank statuses shown as 'Not set'; most cases first."""
    counts = Counter((s or "").strip() or "Not set" for s in statuses)
    return dict(counts.most_common())


SLA_LABELS = {"OVERDUE": "Overdue", "DUE_SOON": "Due within 24h", "ON_TRACK": "On track",
              "NO_DUE_DATE": "No due date", "CLOSED": "Closed"}


def tasks_by_sla(rows: Iterable[tuple], now: datetime) -> dict[str, int]:
    """Workflow task counts by timeliness, with plain-language labels. rows: (status, due_at)."""
    counts = Counter(sla_state(status, due, now).state for status, due in rows)
    return {SLA_LABELS[state]: counts.get(state, 0) for state in ORDER_SLA if counts.get(state, 0)}
