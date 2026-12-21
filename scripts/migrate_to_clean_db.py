"""Copy HeronIDP data from a drifted PostgreSQL database into a clean one.

    python scripts/migrate_to_clean_db.py --source-url URL --target-db NAME \
        [--sqlite-archive FILE] [--dry-run]

What it does
  1. Creates the (new, must not already exist) target database on the same server.
  2. Builds its schema with `alembic upgrade head` -- the canonical schema.
  3. Copies rows table by table (common columns only, parents before children).
  4. Optionally imports cases that exist only in a legacy SQLite archive.
  5. Verifies row counts and row contents against the source.

Safety
  * The source is opened read-only (`default_transaction_read_only`); it is never
    modified. The SQLite archive is opened read-only too.
  * The target is never dropped or truncated. If it already exists, the script stops.
  * Everything runs in one target transaction; any error rolls it all back and the
    half-built target database is left for you to inspect (nothing is deleted).
  * Passwords are never printed. DATABASE_URL is passed to Alembic via environment.
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import psycopg
from psycopg import sql
from psycopg.types.json import Json

ROOT = Path(__file__).resolve().parent.parent
SKIP_TABLES = {"alembic_version", "schema_version"}  # target owns its own versioning


def libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def with_database(url: str, name: str) -> str:
    parts = urlsplit(libpq(url))
    return urlunsplit(parts._replace(path="/" + name))


def table_columns(conn, table):
    return [
        (r[0], r[1])
        for r in conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        )
    ]


def fk_order(conn):
    """Tables sorted so referenced (parent) tables come first."""
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' AND table_type='BASE TABLE'"
        )
    ]
    deps = {t: set() for t in tables}
    for child, parent in conn.execute(
        "SELECT cl.relname, pl.relname FROM pg_constraint c "
        "JOIN pg_class cl ON cl.oid=c.conrelid JOIN pg_class pl ON pl.oid=c.confrelid "
        "WHERE c.contype='f'"
    ):
        if child != parent and child in deps and parent in deps:
            deps[child].add(parent)
    ordered, done = [], set()
    while len(ordered) < len(tables):
        ready = sorted(t for t in tables if t not in done and deps[t] <= done)
        if not ready:  # cycle: append the rest deterministically
            ready = sorted(t for t in tables if t not in done)
        for t in ready:
            ordered.append(t)
            done.add(t)
    return ordered


def copy_table(src, dst, table):
    scols = dict(table_columns(src, table))
    dcols = table_columns(dst, table)
    common = [c for c, _ in dcols if c in scols]
    if not scols or not common:
        return 0, []
    rows = src.execute(
        sql.SQL("SELECT {} FROM {}").format(
            sql.SQL(", ").join(map(sql.Identifier, common)), sql.Identifier(table)
        )
    ).fetchall()
    dtype = dict(dcols)
    dropped = sorted(set(scols) - set(common))
    # Generated identity columns need OVERRIDING SYSTEM VALUE to keep source ids.
    stmt = sql.SQL("INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, common)),
        sql.SQL(", ").join(sql.Placeholder() * len(common)),
    )
    for row in rows:
        row = tuple(
            Json(v) if dtype[c] in ("json", "jsonb") and v is not None else v
            for c, v in zip(common, row)
        )
        dst.execute(stmt, row)
    return len(rows), dropped


def reset_identity_sequences(dst):
    for table, col, seq in dst.execute(
        "SELECT c.relname, a.attname, pg_get_serial_sequence(quote_ident(c.relname), a.attname) "
        "FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid "
        "WHERE c.relkind='r' AND c.relnamespace='public'::regnamespace AND a.attnum>0 "
        "AND NOT a.attisdropped AND (a.attidentity<>'' OR a.attgenerated='' AND "
        "pg_get_serial_sequence(quote_ident(c.relname), a.attname) IS NOT NULL)"
    ).fetchall():
        if seq:
            dst.execute(
                sql.SQL("SELECT setval(%s, COALESCE((SELECT MAX({}) FROM {}), 0) + 1, false)").format(
                    sql.Identifier(col), sql.Identifier(table)
                ),
                (seq,),
            )


def import_sqlite_archive(dst, path):
    """Add cases that exist only in the SQLite archive. Returns counts."""
    lite = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    lite.row_factory = sqlite3.Row
    have = {r[0] for r in dst.execute("SELECT case_id FROM audit_cases")}
    added = {"audit_cases": 0, "case_document_versions": 0, "audit_events": 0}
    for case in lite.execute("SELECT * FROM audit_cases"):
        if case["case_id"] in have:
            continue
        cols = [c for c in case.keys()]
        dst.execute(
            sql.SQL("INSERT INTO audit_cases ({}) VALUES ({})").format(
                sql.SQL(", ").join(map(sql.Identifier, cols)),
                sql.SQL(", ").join(sql.Placeholder() * len(cols)),
            ),
            tuple(case[c] for c in cols),
        )
        added["audit_cases"] += 1
        for v in lite.execute(
            "SELECT case_id, document_name, content_hash, stored_path, uploaded_by, uploaded_at "
            "FROM case_document_versions WHERE case_id=?",
            (case["case_id"],),
        ):
            cur = dst.execute(
                "INSERT INTO case_document_versions "
                "(case_id, document_name, content_hash, stored_path, uploaded_by, uploaded_at) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                tuple(v),
            )
            added["case_document_versions"] += cur.rowcount
        for ev in lite.execute(
            "SELECT case_id, event_time, actor, action, details FROM audit_events WHERE case_id=? ORDER BY event_id",
            (case["case_id"],),
        ):
            stamp = datetime.fromisoformat(ev["event_time"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            dst.execute(
                "INSERT INTO audit_events (event_id, actor_id, action, resource_type, resource_id, "
                "outcome, correlation_id, details, created_at) VALUES (%s,%s,%s,'loan_case',%s,'success',%s,%s,%s)",
                (
                    str(uuid.uuid4()),
                    ev["actor"] or "system",
                    ev["action"],
                    ev["case_id"],
                    str(uuid.uuid4()),
                    Json(
                        {
                            "case_id": ev["case_id"],
                            "description": (ev["details"] or "")[:4000],
                            "source": "sqlite_archive_import",
                        }
                    ),
                    stamp.astimezone(timezone.utc),
                ),
            )
            added["audit_events"] += 1
    return added


def verify(src, dst, imported):
    problems = []
    for table in fk_order(dst):
        if table in SKIP_TABLES:
            continue
        scols = dict(table_columns(src, table))
        common = [c for c, _ in table_columns(dst, table) if c in scols]
        if not common:
            continue
        q = sql.SQL("SELECT {} FROM {}").format(
            sql.SQL(", ").join(map(sql.Identifier, common)), sql.Identifier(table)
        )
        a = sorted(map(repr, src.execute(q).fetchall()))
        b = sorted(map(repr, dst.execute(q).fetchall()))
        extra = imported.get(table, 0)
        if len(b) != len(a) + extra:
            problems.append(f"{table}: source {len(a)} + imported {extra} != target {len(b)}")
        elif not extra and a != b:
            problems.append(f"{table}: row contents differ")
        elif extra and not set(a) <= set(b):
            problems.append(f"{table}: a source row is missing from the target")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--source-url", default=os.environ.get("DATABASE_URL"))
    ap.add_argument("--target-db", required=True, help="name of the NEW database to create")
    ap.add_argument("--sqlite-archive", help="legacy SQLite file whose extra cases should be imported")
    ap.add_argument("--dry-run", action="store_true", help="read the source and report; create nothing")
    args = ap.parse_args()
    if not args.source_url:
        ap.error("--source-url or DATABASE_URL is required")

    source_url = libpq(args.source_url)
    target_url = with_database(args.source_url, args.target_db)
    source_name = unquote(urlsplit(source_url).path.lstrip("/"))
    if args.target_db == source_name:
        ap.error("target database must differ from the source")

    with psycopg.connect(source_url) as probe:
        probe.execute("SET default_transaction_read_only = on")
        names = {r[0] for r in probe.execute("SELECT datname FROM pg_database")}
        counts = {
            t: probe.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0]
            for t in fk_order(probe)
            if t not in SKIP_TABLES
        }
    print("source rows:", {t: n for t, n in counts.items() if n})
    if args.dry_run:
        print("dry run: nothing created")
        return 0
    if args.target_db in names:
        print(f"STOP: database {args.target_db!r} already exists; this script never reuses or drops one.")
        return 2

    with psycopg.connect(source_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(args.target_db)))
    print(f"created database {args.target_db}")

    env = {**os.environ, "DATABASE_URL": target_url.replace("postgresql://", "postgresql+psycopg://", 1)}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    if result.returncode:
        print("alembic upgrade failed:\n", result.stderr[-1500:])
        return 1
    print("schema built with alembic upgrade head")

    with psycopg.connect(source_url) as src, psycopg.connect(target_url) as dst:
        src.execute("SET default_transaction_read_only = on")
        try:
            # Lock/immutability triggers must not fire while loading historical rows.
            dst.execute("SET session_replication_role = replica")
        except psycopg.Error:
            dst.rollback()
            print("note: not a superuser; loading with triggers enabled")
        copied = {}
        for table in fk_order(dst):
            if table in SKIP_TABLES:
                continue
            n, dropped = copy_table(src, dst, table)
            if n:
                copied[table] = n
            if dropped and n:
                print(f"  note: {table}: source-only columns not copied: {dropped}")
        reset_identity_sequences(dst)  # before importing: new ids must not collide with copied ones
        imported = import_sqlite_archive(dst, args.sqlite_archive) if args.sqlite_archive else {}
        problems = verify(src, dst, imported)
        if problems:
            dst.rollback()
            print("VERIFICATION FAILED (target rolled back, nothing committed):")
            for p in problems:
                print("  -", p)
            return 1
        dst.commit()
    print("copied:", copied)
    print("imported from sqlite archive:", imported)
    print("verification passed: counts and contents match the source")
    return 0


if __name__ == "__main__":
    sys.exit(main())
