"""Acceptance checks for a clean candidate database before cut-over. Read-only.

    python scripts/verify_candidate_db.py --candidate-url URL --source-url URL \
        [--sqlite-archive FILE] [--storage-root DIR]

Exit code 0 only if every check passes. Credentials are never printed.
Checks: alembic head + drift, SQLite artefacts, constraints/indexes, foreign-key
orphans, source-vs-candidate rows, archive-vs-candidate cases, document files
(existence + SHA-256), and that source/archive were not modified (archive hash
and source row digest are recorded in the report).
"""

import argparse
import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ENC_PREFIX = b"HERONENC1:"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))


def libpq(url):
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def run_alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url.replace("postgresql://", "postgresql+psycopg://", 1),
           "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=300)


def table_digest(conn, table, cols):
    rows = conn.execute(f'SELECT {", ".join(cols)} FROM "{table}"').fetchall()
    return hashlib.sha256("\n".join(sorted(map(repr, rows))).encode()).hexdigest()


def common_columns(a, b, table):
    q = "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position"
    ca = [r[0] for r in a.execute(q, (table,))]
    cb = {r[0] for r in b.execute(q, (table,))}
    return [c for c in ca if c in cb]


def plaintext(path):
    raw = Path(path).read_bytes()
    if not raw.startswith(ENC_PREFIX):
        return raw
    key = os.environ.get("HERON_DATA_KEY", "").strip()
    if not key:
        raise RuntimeError("encrypted file but HERON_DATA_KEY is not set")
    from cryptography.fernet import Fernet
    return Fernet(key.encode()).decrypt(raw[len(ENC_PREFIX):])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate-url", required=True)
    ap.add_argument("--source-url", required=True)
    ap.add_argument("--sqlite-archive")
    ap.add_argument("--storage-root", default=str(ROOT / "heron_storage_objects"))
    a = ap.parse_args()
    cand_url, src_url = libpq(a.candidate_url), libpq(a.source_url)

    # --- schema -------------------------------------------------------------
    cur = run_alembic(cand_url, "current")
    head = run_alembic(cand_url, "heads")
    cur_rev = (cur.stdout + cur.stderr).split("(head)")[0].split()[-1:] if "(head)" in cur.stdout + cur.stderr else []
    check("alembic current is head", "(head)" in (cur.stdout + cur.stderr), " ".join(cur_rev))
    chk = run_alembic(cand_url, "check")
    check("alembic check: no drift", chk.returncode == 0, "" if chk.returncode == 0 else (chk.stdout + chk.stderr)[-200:])

    with psycopg.connect(cand_url) as cand, psycopg.connect(src_url) as src:
        src.execute("SET default_transaction_read_only = on")
        cand.execute("SET default_transaction_read_only = on")

        bad_idx = [r[0] for r in cand.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname='public' AND (indexname ILIKE '%sqlite%' OR indexname ~ '^idx_[0-9]+_')")]
        check("no SQLite artefacts (index names)", not bad_idx, ",".join(bad_idx))
        loose_pk = [r[0] for r in cand.execute(
            "SELECT c.relname FROM pg_class c WHERE c.relkind='r' AND c.relnamespace='public'::regnamespace "
            "AND c.relname NOT IN ('alembic_version') AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='p')")]
        check("every table has a primary key", not loose_pk, ",".join(loose_pk))
        unvalidated = cand.execute("SELECT count(*) FROM pg_constraint WHERE NOT convalidated").fetchone()[0]
        check("all constraints validated", unvalidated == 0)
        n_fk = cand.execute("SELECT count(*) FROM pg_constraint WHERE contype='f'").fetchone()[0]
        n_fk_src = src.execute("SELECT count(*) FROM pg_constraint WHERE contype='f'").fetchone()[0]
        check("foreign keys present", n_fk >= n_fk_src and n_fk > 0, f"candidate={n_fk} source={n_fk_src}")
        for tbl, name in (("job_outbox", "job_outbox_job_id_key"), ("background_jobs", "ix_background_jobs_lease_until"),
                          ("job_outbox", "ix_job_outbox_job_id")):
            ok = cand.execute("SELECT 1 FROM pg_indexes WHERE schemaname='public' AND tablename=%s AND indexname=%s", (tbl, name)).fetchone()
            check(f"index {name}", ok is not None)

        # FK orphans
        orphans = []
        for conname, child, parent, ccols, pcols in cand.execute(
            "SELECT c.conname, cl.relname, pl.relname, "
            "(SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(c.conkey) WITH ORDINALITY k(attnum,ord) JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.attnum), "
            "(SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(c.confkey) WITH ORDINALITY k(attnum,ord) JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.attnum) "
            "FROM pg_constraint c JOIN pg_class cl ON cl.oid=c.conrelid JOIN pg_class pl ON pl.oid=c.confrelid WHERE c.contype='f'").fetchall():
            on = " AND ".join(f'c."{x}"=p."{y}"' for x, y in zip(ccols, pcols))
            nn = " AND ".join(f'c."{x}" IS NOT NULL' for x in ccols)
            n = cand.execute(f'SELECT count(*) FROM "{child}" c WHERE {nn} AND NOT EXISTS (SELECT 1 FROM "{parent}" p WHERE {on})').fetchone()[0]
            if n:
                orphans.append(f"{conname}:{n}")
        check("no foreign-key orphans", not orphans, ",".join(orphans))

        # --- source rows present in candidate (identical content) ---------------
        problems = []
        for (t,) in src.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'").fetchall():
            if t in ("alembic_version", "schema_version"):
                continue
            cols = common_columns(src, cand, t)
            if not cols:
                continue
            q = f'SELECT {", ".join(chr(34)+c+chr(34) for c in cols)} FROM "{t}"'
            s_rows = {repr(r) for r in src.execute(q).fetchall()}
            c_rows = {repr(r) for r in cand.execute(q).fetchall()}
            if not s_rows <= c_rows:
                problems.append(f"{t}: {len(s_rows - c_rows)} source row(s) missing/different")
        check("every source row exists unchanged in candidate", not problems, "; ".join(problems))

        # --- archive cases --------------------------------------------------
        archive_hash = None
        if a.sqlite_archive:
            p = Path(a.sqlite_archive)
            archive_hash = hashlib.sha256(p.read_bytes()).hexdigest()
            lite = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
            lite.row_factory = sqlite3.Row
            cases = lite.execute("SELECT * FROM audit_cases").fetchall()
            miss = []
            in_source = {r[0] for r in src.execute("SELECT case_id FROM audit_cases")}
            for case in cases:
                if case["case_id"] in in_source:
                    # Already live in PostgreSQL (re-created there): the live version is kept.
                    print(f"  note: case {case['case_id'][:8]} exists in the source database; the live version is kept, archive copy not re-imported")
                    continue
                row = cand.execute("SELECT " + ",".join(case.keys()) + " FROM audit_cases WHERE case_id=%s", (case["case_id"],)).fetchone()
                if row is None or [str(x) if x is not None else None for x in row] != [str(case[k]) if case[k] is not None else None for k in case.keys()]:
                    miss.append(case["case_id"][:8])
                for v in lite.execute("SELECT document_name,content_hash,stored_path FROM case_document_versions WHERE case_id=?", (case["case_id"],)):
                    if cand.execute("SELECT 1 FROM case_document_versions WHERE case_id=%s AND document_name=%s AND content_hash=%s AND stored_path=%s",
                                    (case["case_id"], *tuple(v))).fetchone() is None:
                        miss.append(f"{case['case_id'][:8]}:version")
                n_ev = cand.execute("SELECT count(*) FROM audit_events WHERE resource_type='loan_case' AND resource_id=%s", (case["case_id"],)).fetchone()[0]
                if n_ev < lite.execute("SELECT count(*) FROM audit_events WHERE case_id=?", (case["case_id"],)).fetchone()[0]:
                    miss.append(f"{case['case_id'][:8]}:events")
            check(f"archive-only cases ({len(cases) - len(in_source & {c['case_id'] for c in cases})}) imported with rows, versions and events", not miss, ",".join(miss))
            for tname in ("loan_records", "loan_documents", "field_reviews", "audit_findings", "manual_findings"):
                try:
                    n = lite.execute(f'SELECT count(*) FROM "{tname}"').fetchone()[0]
                except sqlite3.Error:
                    n = None
                if n:
                    check(f"archive table {tname} has {n} rows to import", False, "not handled by the importer")

        # --- documents ------------------------------------------------------------
        missing, badhash, ok_files = [], [], 0
        for name, path, expect in cand.execute("SELECT document_name, stored_path, content_hash FROM case_document_versions").fetchall():
            if not path or not Path(path).is_file():
                missing.append(f"case-file:{name[:30]}")
                continue
            try:
                got = hashlib.sha256(plaintext(path)).hexdigest()
            except Exception as exc:
                badhash.append(f"{name[:30]}({type(exc).__name__})")
                continue
            if got == expect:
                ok_files += 1
            else:
                badhash.append(name[:30])
        for did, key, expect in cand.execute("SELECT document_id, storage_key, sha256 FROM loan_documents").fetchall():
            f = Path(a.storage_root) / key
            if not f.is_file():
                missing.append(f"loan-document:{did[:8]}")
            elif hashlib.sha256(f.read_bytes()).hexdigest() != expect:
                badhash.append(f"loan-document:{did[:8]}")
            else:
                ok_files += 1
        check("referenced document files exist", not missing, ",".join(missing))
        check("document SHA-256 matches record", not badhash and ok_files > 0, f"verified={ok_files} bad={','.join(badhash)}")

        digest = {t: table_digest(src, t, common_columns(src, src, t)) for t in ("loan_records", "loan_documents", "audit_cases")}
        print("source digest (record before/after to prove no change):", {k: v[:12] for k, v in digest.items()})
        if archive_hash:
            print("archive sha256:", archive_hash[:16])

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
