import logging
import zipfile
from io import BytesIO

import psycopg
import pytest

import heron_hardening as h


def make_zip(entries, mode=zipfile.ZIP_DEFLATED):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", mode) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_signature_mismatch_rejected():
    with pytest.raises(h.UploadRejected):
        h.check_signature("a.pdf", b"MZ\x90\x00 not a pdf")
    h.check_signature("a.pdf", b"%PDF-1.7 ...")


def test_traversal_and_absolute_paths():
    assert h.safe_archive_path("../x.pdf") is None
    assert h.safe_archive_path("/etc/x.pdf") is None
    assert h.safe_archive_path("C:/x.pdf") is None
    assert h.safe_archive_path("a\\..\\b.pdf") is None
    assert h.safe_archive_path("a/b.pdf") == "a/b.pdf"
    with pytest.raises(h.UploadRejected):
        h.validate_zip(make_zip({"../evil.pdf": b"%PDF-"}))


def test_zip_bomb_ratio_rejected():
    with pytest.raises(h.UploadRejected):
        h.validate_zip(make_zip({"big.pdf": b"%PDF-" + b"\0" * 5_000_000}))


def test_nested_archive_and_corrupt_rejected():
    inner = make_zip({"a.pdf": b"%PDF-1"})
    with pytest.raises(h.UploadRejected):
        h.validate_zip(make_zip({"inner.zip": inner}))
    with pytest.raises(h.UploadRejected):
        h.validate_zip(b"not a zip")


def test_symlink_rejected():
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("link.pdf")
        info.external_attr = 0o120777 << 16
        z.writestr(info, "target")
    with pytest.raises(h.UploadRejected):
        h.validate_zip(buf.getvalue())


def test_valid_zip_accepted():
    ok = make_zip({"a/b.pdf": b"%PDF-1.4 some varied content 12345"})
    assert h.validate_zip(ok) == ["a/b.pdf"]


def test_masking():
    assert "ABCDE1234F" not in h.mask_sensitive("PAN ABCDE1234F")
    assert h.mask_sensitive("Aadhaar 1234 5678 9012").endswith("9012")
    assert "123456789012345" not in h.mask_sensitive("A/c 123456789012345")
    assert "9876543210" not in h.mask_sensitive("call 9876543210")


def test_log_redaction():
    rec = logging.LogRecord(
        "x", logging.INFO, "", 0, "login password=hunter2 pan ABCDE1234F", (), None
    )
    assert h.RedactingFilter().filter(rec)
    assert "hunter2" not in rec.msg and "ABCDE1234F" not in rec.msg


def test_formula_injection():
    for bad in ("=1+1", "+cmd", "-2", "@SUM(A1)"):
        assert h.sanitize_cell(bad).startswith("'")
    assert h.sanitize_cell("Normal") == "Normal"


def test_production_config_fail_closed():
    assert h.production_errors({}) == []
    errs = h.production_errors(
        {
            "HERON_ENV": "production",
            "HERONIDP_DEV_MODE": "1",
            "HERONIDP_DEMO_ALLOW_ALL_CASES": "1",
            "HERON_AUTH_BASE": "http://x",
            "HERON_REDIRECT_URI": "http://x",
            "OLLAMA_BASE_URL": "http://10.22.39.192:11434",
        }
    )
    assert len(errs) >= 6


def test_workflow_rules():
    h.validate_transition("Under Review", "Approved", "bob", "alice", True)
    with pytest.raises(PermissionError):
        h.validate_transition("Under Review", "Approved", "alice", "alice", True)
    with pytest.raises(PermissionError):
        h.validate_transition("Under Review", "Approved", "bob", "alice", False)
    with pytest.raises(PermissionError):
        h.validate_transition("Draft", "Approved", "bob", "alice", True)
    with pytest.raises(ValueError):
        h.validate_transition("Under Review", "Sent Back", "bob", "alice", True, "")


def test_migration_idempotent_and_history_immutable(pg_url):
    conn = h.connect(pg_url)
    assert h.migrate(conn) == 1
    assert h.migrate(conn) == 1
    h.record_correction(
        conn,
        "c1",
        "k",
        "d.pdf",
        "Loan amount",
        2,
        "1,50,000",
        "1,05,000",
        "OCR digit swap",
        "alice",
    )
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE extraction_corrections SET revised_value='x'")
    conn.rollback()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM extraction_corrections")
    conn.rollback()
    with pytest.raises(ValueError):
        h.record_correction(conn, "c1", "k", "d", "f", 1, "a", "b", " ", "alice")
    conn.close()


def test_backup_consistent_and_no_overwrite(pg_url, tmp_path):
    shutil = pytest.importorskip("shutil")
    if not (shutil.which("pg_dump") and shutil.which("pg_restore")):
        pytest.skip("pg_dump/pg_restore not on PATH")
    conn = h.connect(pg_url)
    h.migrate(conn)
    conn.close()
    dest = str(tmp_path / "b.dump")
    h.backup(pg_url, dest)
    with pytest.raises(FileExistsError):
        h.backup(pg_url, dest)


def test_non_postgres_urls_are_refused():
    with pytest.raises(RuntimeError):
        h.connect("C:/tmp/x.sqlite3")


def test_production_requires_explicit_https_ai_endpoint():
    base = {
        "HERON_ENV": "production",
        "HERON_AUTH_BASE": "https://a",
        "HERON_REDIRECT_URI": "https://b",
        "HERON_DATA_KEY": "k",
    }
    assert any("OLLAMA_BASE_URL must be set" in e for e in h.production_errors(base))
    assert any(
        "sends borrower text" in e
        for e in h.production_errors(
            {**base, "OLLAMA_BASE_URL": "http://10.22.39.192:11434"}
        )
    )
    assert (
        h.production_errors({**base, "OLLAMA_BASE_URL": "https://gpu.example.internal"})
        == []
    )
    assert (
        h.production_errors({**base, "OLLAMA_BASE_URL": "http://127.0.0.1:11434"}) == []
    )


def test_reopen_allowed_for_checker_only():
    h.validate_transition("Approved", "Sent Back", "bob", "", True, "error found")
    with pytest.raises(PermissionError):
        h.validate_transition("Approved", "Sent Back", "bob", "", False, "x")
