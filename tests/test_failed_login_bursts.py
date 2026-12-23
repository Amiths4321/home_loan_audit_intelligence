"""Failed-login alert: N failures inside a sliding window (pure)."""
from datetime import datetime, timedelta, timezone

import pytest

from src.security.monitoring import failed_login_bursts

T0 = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)


def _fail(actor, minutes):
    return {"actor_id": actor, "action": "login", "outcome": "FAILURE", "created_at": T0 + timedelta(minutes=minutes)}


def test_five_failures_inside_fifteen_minutes_trigger():
    events = [_fail("u1", m) for m in (0, 3, 6, 9, 12)]
    [row] = failed_login_bursts(events, threshold=5, window_minutes=15)
    assert row["actor"] == "u1" and row["count"] == 5


def test_five_failures_spread_over_longer_than_the_window_do_not_trigger():
    events = [_fail("u1", m) for m in (0, 10, 20, 30, 40)]
    assert failed_login_bursts(events, threshold=5, window_minutes=15) == []


def test_burst_is_counted_per_user():
    events = [_fail("u1", m) for m in (0, 1, 2, 3)] + [_fail("u2", m) for m in (0, 1, 2, 3, 4)]
    rows = failed_login_bursts(events, threshold=5, window_minutes=15)
    assert [r["actor"] for r in rows] == ["u2"]


def test_successful_logins_and_missing_times_are_ignored():
    ok = {"actor_id": "u1", "action": "login", "outcome": "SUCCESS", "created_at": T0}
    no_time = {"actor_id": "u1", "action": "login", "outcome": "FAILURE", "created_at": None}
    assert failed_login_bursts([ok] * 5 + [no_time] * 5, threshold=2, window_minutes=15) == []


def test_invalid_settings_are_refused():
    with pytest.raises(ValueError):
        failed_login_bursts([], threshold=0, window_minutes=15)
