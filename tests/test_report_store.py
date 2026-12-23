"""Saved reports: content hash, append-only index, integrity check. Temp folder only."""
import pytest

from src.reporting.report_store import load_report, save_report

REPORT = {"audit_run_id": "run-1", "generated_at": "2026-12-23T00:00:00+00:00", "loan_reference": "*******0001",
          "findings": [], "counts": {"VERIFY": 0}}


def test_saved_report_loads_back_unchanged(tmp_path):
    digest = save_report(REPORT, tmp_path)
    assert load_report(digest, tmp_path) == REPORT


def test_same_report_is_stored_once_but_indexed_each_time(tmp_path):
    d1 = save_report(REPORT, tmp_path)
    d2 = save_report(REPORT, tmp_path)
    assert d1 == d2
    assert len(list(tmp_path.glob("*.json"))) == 1   # one report file; the index is a .jsonl
    lines = (tmp_path / "index.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_tampered_report_fails_the_hash_check(tmp_path):
    digest = save_report(REPORT, tmp_path)
    path = tmp_path / f"{digest}.json"
    path.write_text(path.read_text(encoding="utf-8").replace("run-1", "run-2"), encoding="utf-8")
    with pytest.raises(ValueError):
        load_report(digest, tmp_path)
