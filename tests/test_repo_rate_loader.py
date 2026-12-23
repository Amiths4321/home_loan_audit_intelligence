"""Repo-rate loader: every problem returns VERIFY with a reason. Synthetic values only."""
import json
from datetime import date
from decimal import Decimal

from src.regulatory.rate_and_credit import load_repo_rate, repo_rate_check

RESET = date(2027, 4, 1)


def _file(tmp_path, body):
    p = tmp_path / "repo.json"
    p.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return p


def test_missing_file_is_verify(tmp_path):
    r = repo_rate_check(load_repo_rate(tmp_path / "absent.json"), RESET)
    assert r.status == "VERIFY" and "missing" in r.explanation


def test_missing_value_is_verify(tmp_path):
    r = repo_rate_check(load_repo_rate(_file(tmp_path, {"rate_pct": None, "effective_date": "2027-04-01"})), RESET)
    assert r.status == "VERIFY" and "missing" in r.explanation


def test_missing_effective_date_is_verify(tmp_path):
    r = repo_rate_check(load_repo_rate(_file(tmp_path, {"rate_pct": "6.50", "effective_date": None})), RESET)
    assert r.status == "VERIFY"


def test_stale_date_is_verify(tmp_path):
    r = repo_rate_check(load_repo_rate(_file(tmp_path, {"rate_pct": "6.50", "effective_date": "2026-12-01"})), RESET)
    assert r.status == "VERIFY" and r.reason_code == "STALE_REFERENCE"


def test_valid_value_passes(tmp_path):
    repo = load_repo_rate(_file(tmp_path, {"rate_pct": "6.50", "effective_date": "2027-04-01"}))
    assert repo.load_error is None and repo.rate_pct == Decimal("6.50")
    assert repo_rate_check(repo, RESET).status == "PASS"


def test_malformed_values_are_verify(tmp_path):
    for body in (
        "{not json",
        {"rate_pct": "six percent", "effective_date": "2027-04-01"},
        {"rate_pct": "6.50", "effective_date": "01/04/2027"},
        {"rate_pct": "250", "effective_date": "2027-04-01"},
        {"rate_pct": "-1", "effective_date": "2027-04-01"},
        [1, 2, 3],
    ):
        r = repo_rate_check(load_repo_rate(_file(tmp_path, body)), RESET)
        assert r.status == "VERIFY", body


def test_shipped_file_is_unset_and_verify():
    r = repo_rate_check(load_repo_rate(), RESET)
    assert r.status == "VERIFY"
