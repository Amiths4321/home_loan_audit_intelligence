"""Identity and security monitoring summaries (Stage 5). Read-only.

Works on audit event records (actor_id, action, outcome, created_at, resource_id).
Classification uses the same action categories as the audit dashboard, so the two
views agree. Alert thresholds are not invented: an alert is only evaluated when a
threshold is supplied by configuration, otherwise it is reported as not configured.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from src.reporting.audit_history import categorise

FAILED_OUTCOMES = frozenset({"FAILURE", "FAILED", "DENIED", "REJECTED"})
DENIED_MARKERS = ("authorization_denied", "authorisation_denied", "access_denied", "permission_denied")
EXPORT_MARKERS = ("export", "download")


@dataclass(frozen=True)
class Alert:
    key: str
    label: str
    triggered: bool
    detail: str
    configured: bool


def _outcome(e: Mapping[str, Any]) -> str:
    return str(e.get("outcome", "") or "").upper()


def _action(e: Mapping[str, Any]) -> str:
    return str(e.get("action", "") or "").lower()


def login_events(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [e for e in events if categorise(str(e.get("action", ""))) == "Login"]


def failed_logins(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [e for e in login_events(events) if _outcome(e) in FAILED_OUTCOMES]


def failed_logins_by_actor(events: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(str(e.get("actor_id") or "UNKNOWN") for e in failed_logins(events))
    return dict(counts.most_common())


def denied_access(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    out = []
    for e in events:
        a = _action(e)
        if _outcome(e) == "DENIED" or any(m in a for m in DENIED_MARKERS):
            out.append(e)
    return out


def privileged_activity(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [e for e in events if categorise(str(e.get("action", ""))) == "Administrative"]


def export_activity(events: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [e for e in events if any(m in _action(e) for m in EXPORT_MARKERS)]


def failed_login_alert(events: Iterable[Mapping[str, Any]], threshold: Optional[int]) -> Alert:
    """Alert when any single actor has at least ``threshold`` failed logins."""
    if threshold is None:
        return Alert("failed_login_alert", "Failed-login alert", False,
                     "Threshold not configured; no alert evaluated", configured=False)
    worst = max(failed_logins_by_actor(events).items(), key=lambda kv: kv[1], default=(None, 0))
    triggered = worst[1] >= threshold
    detail = (f"Highest count: {worst[1]} for one account (threshold {threshold})"
              if worst[0] else "No failed logins in the period")
    return Alert("failed_login_alert", "Failed-login alert", triggered, detail, configured=True)


def summary(events: list[Mapping[str, Any]], *, failed_login_threshold: Optional[int] = None) -> dict[str, Any]:
    events = list(events)
    return {
        "total_events": len(events),
        "login_events": len(login_events(events)),
        "failed_logins": len(failed_logins(events)),
        "failed_logins_by_actor": failed_logins_by_actor(events),
        "denied_access": len(denied_access(events)),
        "privileged_activity": len(privileged_activity(events)),
        "exports": len(export_activity(events)),
        "alerts": [failed_login_alert(events, failed_login_threshold)],
        "limitations": [
            "Document view events are not recorded by the current code; document access history is not available.",
            "Session timeout and live sign-in events depend on Keycloak, which has not been verified.",
            "Alert delivery (email, ticket, paging) is not configured.",
        ],
    }


def failed_login_bursts(events: Iterable[Mapping[str, Any]], *, threshold: int, window_minutes: int) -> list[dict[str, Any]]:
    """Accounts with at least `threshold` failed logins inside any `window_minutes` span.

    Returns one entry per account (actor, count in the worst window, first and last time
    of that window), most failures first. Events without a timestamp are ignored.
    """
    from datetime import timedelta

    if threshold < 1 or window_minutes < 1:
        raise ValueError("threshold and window must be at least 1")
    window = timedelta(minutes=window_minutes)
    by_actor: dict[str, list] = {}
    for e in failed_logins(events):
        ts = e.get("created_at")
        if ts is None:
            continue
        by_actor.setdefault(str(e.get("actor_id") or "UNKNOWN"), []).append(ts)
    out = []
    for actor, times in by_actor.items():
        times.sort()
        best = None
        start = 0
        for end in range(len(times)):
            while times[end] - times[start] > window:
                start += 1
            count = end - start + 1
            if count >= threshold and (best is None or count > best[0]):
                best = (count, times[start], times[end])
        if best is not None:
            out.append({"actor": actor, "count": best[0], "first": best[1], "last": best[2]})
    return sorted(out, key=lambda r: (-r["count"], r["actor"]))
