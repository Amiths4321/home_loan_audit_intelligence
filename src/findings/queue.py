"""Maker-checker queue: which findings await a maker's response and which await a checker's decision.

Pure classification over FindingView objects from src.findings.service. Access is decided
by the service (list_findings), not here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Queues:
    awaiting_response: list
    awaiting_decision: list


def classify(views) -> Queues:
    """Accepted findings that are OPEN or RETURNED await a maker's response.
    Findings in RESPONDED await a checker's decision. Everything else is in neither queue."""
    response, decision = [], []
    for v in views:
        f = v.finding
        if f.review_status == "ACCEPTED" and f.status in ("OPEN", "RETURNED"):
            response.append(v)
        elif f.status == "RESPONDED":
            decision.append(v)
    return Queues(awaiting_response=response, awaiting_decision=decision)
