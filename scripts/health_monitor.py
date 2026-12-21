"""Operational health probe, suitable for cron / an external monitor.

    python scripts/health_monitor.py [--api URL] [--min-free-gb N] [--max-failed-jobs N]

Exit 0 = healthy, 1 = at least one check failed (alert on non-zero). Prints one
line per check; never prints credentials.
"""
import argparse
import os
import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def check_api(url: str):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/ready", timeout=10) as r:
            return r.status == 200, f"/ready -> {r.status}"
    except Exception as exc:
        return False, f"/ready unreachable ({exc.__class__.__name__})"


def check_disk(path: str, min_gb: float):
    free = shutil.disk_usage(path).free / 1e9
    return free >= min_gb, f"free disk {free:.1f} GB (min {min_gb})"


def check_db(max_failed: int):
    import psycopg

    from scripts.db_backup import database_url
    import heron_hardening as hh

    with psycopg.connect(hh.normalize_database_url(database_url()), connect_timeout=5) as c:
        c.execute("SELECT 1")
        failed = c.execute("SELECT count(*) FROM background_jobs WHERE status = 'FAILED'").fetchone()[0]
        denied = c.execute(
            "SELECT count(*) FROM audit_events WHERE outcome <> 'SUCCESS' AND created_at > now() - interval '1 hour'"
        ).fetchone()[0]
    return [
        (True, "database reachable"),
        (failed <= max_failed, f"failed background jobs: {failed} (max {max_failed})"),
        (denied < 20, f"non-success audit events in the last hour: {denied} (alert at 20)"),
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default=os.environ.get("HERON_API_URL", "http://localhost:8001"))
    ap.add_argument("--min-free-gb", type=float, default=5.0)
    ap.add_argument("--max-failed-jobs", type=int, default=0)
    a = ap.parse_args()
    results = [check_api(a.api), check_disk(".", a.min_free_gb)]
    try:
        results += check_db(a.max_failed_jobs)
    except Exception as exc:
        results.append((False, f"database check failed ({exc.__class__.__name__})"))
    for ok, msg in results:
        print(("OK   " if ok else "FAIL ") + msg)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
