"""Progress shares for the case header and charts (pure logic)."""
from __future__ import annotations


def share(done: int, total: int) -> float | None:
    """Fraction complete, 0..1, or None when there is nothing to measure yet."""
    if total is None or total <= 0:
        return None
    return min(1.0, max(0.0, done / total))


def percent_text(value: float | None) -> str:
    return "Not started" if value is None else f"{round(value * 100):.0f}%"
