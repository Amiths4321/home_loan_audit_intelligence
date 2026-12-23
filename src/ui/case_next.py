"""The next step for a case, shown at the top of the case header (pure logic)."""
from __future__ import annotations

from dataclasses import dataclass

CLOSED_STATUSES = frozenset({"approved", "closed", "rejected", "signed off"})


@dataclass(frozen=True)
class NextStep:
    headline: str
    where: str


def next_step(*, status: str | None, scanned: bool, critical_open: int, reviewer: str | None) -> NextStep:
    """What the user should do next, in the order that matters most."""
    state = (status or "").strip().lower()
    if state in CLOSED_STATUSES:
        return NextStep("This case is closed. No action is needed.", "Reports for the audit pack")
    if not scanned:
        return NextStep("Scan the case documents to start the review.", "Document intelligence, Upload Documents")
    if critical_open > 0:
        noun = "item" if critical_open == 1 else "items"
        return NextStep(f"Resolve {critical_open} critical {noun} before approval.",
                        "Document intelligence, Field review")
    if not (reviewer or "").strip() or (reviewer or "").strip().lower() == "unassigned":
        return NextStep("Assign a reviewer to this case.", "Loan portfolio, Case assignment and due date")
    return NextStep("Review the extracted fields and open findings, then submit for approval.",
                    "Audit findings and Maker-checker queue")
