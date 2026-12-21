"""Migrated schema has no drift from the models; the cut-over script copies faithfully."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

import heron_pg
from src.db.base import Base
import src.db.models  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=180)


def test_fresh_migrated_database_has_no_model_drift(pg_url):
    up = alembic(pg_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr[-800:]
    check = alembic(pg_url, "check")
    assert check.returncode == 0, (check.stdout + check.stderr)[-800:]


def test_cutover_script_copies_rows_and_never_touches_source(pg_url, pg_engine):
    # A "legacy-style" source: ORM tables + workflow tables with a few rows.
    Base.metadata.create_all(pg_engine)
    plain = pg_url.replace("+psycopg", "")
    src = heron_pg.connect(plain)
    heron_pg.apply_schema(src)
    src.execute("INSERT INTO branches (branch_id,branch_name,state,region_id,zone_id,city,"
                "branch_type,active_status,created_at) "
                "VALUES ('B1','Mumbai','MH','R1','Z1','Mumbai','BRANCH','ACTIVE',now())")
    src.execute("INSERT INTO audit_cases (case_id,case_name,status,maker,created_at) "
                "VALUES ('C1','Case one','Draft','alice','2026-12-01T00:00:00+00:00')")
    src.commit()
    before = src.execute("SELECT count(*) FROM audit_cases").fetchone()[0]

    target = "heron_cut_" + uuid.uuid4().hex[:8]
    try:
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "migrate_to_clean_db.py"),
             "--source-url", pg_url, "--target-db", target],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        assert run.returncode == 0, run.stdout[-800:] + run.stderr[-800:]
        assert "verification passed" in run.stdout

        tgt_url = plain.rsplit("/", 1)[0] + "/" + target
        with psycopg.connect(tgt_url) as t:
            assert t.execute("SELECT case_name FROM audit_cases WHERE case_id='C1'").fetchone()[0] == "Case one"
            assert t.execute("SELECT branch_name FROM branches WHERE branch_id='B1'").fetchone()[0] == "Mumbai"
        # A second run must refuse to reuse the existing target.
        again = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "migrate_to_clean_db.py"),
             "--source-url", pg_url, "--target-db", target],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        assert again.returncode == 2
    finally:
        with psycopg.connect(plain, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
    assert src.execute("SELECT count(*) FROM audit_cases").fetchone()[0] == before
    src.close()


def test_archive_import_does_not_collide_with_copied_version_ids(pg_url, pg_engine, tmp_path):
    """Regression: copied rows keep their ids, so imported rows must get fresh ones."""
    import sqlite3

    Base.metadata.create_all(pg_engine)
    plain = pg_url.replace("+psycopg", "")
    src = heron_pg.connect(plain)
    heron_pg.apply_schema(src)
    src.execute("INSERT INTO audit_cases (case_id,case_name,status,maker,created_at) "
                "VALUES ('LIVE','Live case','Draft','a','2026-12-01T00:00:00+00:00')")
    for i in (1, 2, 3):
        src.execute("INSERT INTO case_document_versions (version_id,case_id,document_name,content_hash,"
                    "stored_path,uploaded_by,uploaded_at) VALUES (%s,'LIVE',%s,%s,'p','a','t')",
                    (i, f"d{i}.pdf", f"h{i}"))
    src.commit()

    archive = tmp_path / "archive.sqlite3"
    lite = sqlite3.connect(archive)
    lite.executescript("""
      CREATE TABLE audit_cases (case_id TEXT, case_name TEXT, status TEXT, maker TEXT, created_at TEXT);
      CREATE TABLE case_document_versions (case_id TEXT, document_name TEXT, content_hash TEXT,
        stored_path TEXT, uploaded_by TEXT, uploaded_at TEXT);
      CREATE TABLE audit_events (event_id INTEGER, case_id TEXT, event_time TEXT, actor TEXT, action TEXT, details TEXT);
      INSERT INTO audit_cases VALUES ('ARCH','Archive case','Draft','b','2026-12-02T00:00:00+00:00');
      INSERT INTO case_document_versions VALUES ('ARCH','a.pdf','ha','p','b','t');
      INSERT INTO audit_events VALUES (1,'ARCH','2026-12-02T00:00:00+00:00','b','Case created','a.pdf');
    """)
    lite.commit(); lite.close()
    digest_before = __import__("hashlib").sha256(archive.read_bytes()).hexdigest()

    target = "heron_cut_" + uuid.uuid4().hex[:8]
    try:
        run = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "migrate_to_clean_db.py"), "--source-url", pg_url,
             "--target-db", target, "--sqlite-archive", str(archive)],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        assert run.returncode == 0, run.stdout[-800:] + run.stderr[-800:]
        with psycopg.connect(plain.rsplit("/", 1)[0] + "/" + target) as t:
            names = sorted(r[0] for r in t.execute("SELECT document_name FROM case_document_versions"))
            assert names == ["a.pdf", "d1.pdf", "d2.pdf", "d3.pdf"]
            assert t.execute("SELECT count(*) FROM audit_events WHERE resource_id='ARCH'").fetchone()[0] == 1
    finally:
        with psycopg.connect(plain, autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
    assert __import__("hashlib").sha256(archive.read_bytes()).hexdigest() == digest_before  # archive untouched
    src.close()
