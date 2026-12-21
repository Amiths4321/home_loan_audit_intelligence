"""Restore drill: restore a dump into a throwaway database and sanity-check it.

    python scripts/db_restore_check.py DUMP_FILE

The target is a new database named heron_restore_check_<id> on the same server
as DATABASE_URL; it is always dropped afterwards. The live database is never
written to. Exit code 0 only if the restore succeeds and core tables exist.
"""

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import unquote, urlparse

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import heron_hardening as hh  # noqa: E402
from scripts.db_backup import database_url  # noqa: E402

REQUIRED_TABLES = {"audit_cases", "field_reviews", "audit_events", "report_versions"}


def main() -> int:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        print(__doc__)
        return 2
    dump = sys.argv[1]
    if not shutil.which("pg_restore"):
        print("pg_restore not found on PATH")
        return 2

    # Needs CREATEDB: RESTORE_CHECK_URL (an administrator) overrides DATABASE_URL.
    url = hh.normalize_database_url(os.environ.get("RESTORE_CHECK_URL") or database_url())
    parsed = urlparse(url)
    name = f"heron_restore_check_{uuid.uuid4().hex[:10]}"
    env = {"PGPASSWORD": unquote(parsed.password or ""), **_base_env()}

    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        subprocess.run(
            [
                "pg_restore", "--no-owner", "--no-password",
                "--host", parsed.hostname or "localhost",
                "--port", str(parsed.port or 5432),
                "--username", unquote(parsed.username or ""),
                "--dbname", name, dump,
            ],
            env=env, check=True, capture_output=True, timeout=3600,
        )
        target = parsed._replace(path="/" + name).geturl()
        with psycopg.connect(target) as conn:
            have = {
                r[0]
                for r in conn.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema='public'"
                )
            }
            missing = REQUIRED_TABLES - have
            if missing:
                print(f"RESTORE CHECK FAILED: missing tables {sorted(missing)}")
                return 1
            cases = conn.execute("SELECT count(*) FROM audit_cases").fetchone()[0]
        print(f"restore check ok: {len(have)} tables, {cases} audit cases")
        return 0
    except subprocess.CalledProcessError as exc:
        print("pg_restore failed:", exc.stderr.decode(errors="replace")[:500])
        return 1
    finally:
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(name)
                )
            )


def _base_env() -> dict:
    return dict(os.environ)


if __name__ == "__main__":
    sys.exit(main())
