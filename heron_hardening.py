"""HeronIDP hardening helpers (production-readiness remediation).

Upload/archive safety, masking, export safety, config checks and workflow rules
are dependency-light (stdlib only). The database helpers at the bottom use
PostgreSQL via Psycopg 3 (imported lazily). There is NO SQLite code here.
Nothing here replaces the existing authentication architecture.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

# ---------------------------------------------------------------- limits
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
MAX_ENTRIES = 200
MAX_COMPRESSION_RATIO = 100  # per entry; classic zip-bomb guard
MAX_NESTING = 0  # nested archives are rejected, not recursed into

# ------------------------------------------------- upload / archive safety
_MAGIC = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".bmp": (b"BM",),
    ".zip": (b"PK\x03\x04", b"PK\x05\x06"),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
}


class UploadRejected(ValueError):
    """Raised when an upload fails validation. Message is safe to show."""


def safe_filename(name: str) -> str:
    base = PurePosixPath(str(name).replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    return (base or "document")[:160]


def safe_archive_path(name: str) -> str | None:
    """Relative, traversal-free archive path, or None when unsafe."""
    n = str(name).replace("\\", "/")
    if not n or n.startswith("/") or re.match(r"^[A-Za-z]:", n) or "\x00" in n:
        return None
    parts = PurePosixPath(n).parts
    if ".." in parts:
        return None
    return "/".join(p for p in parts if p not in ("", "."))


def check_signature(filename: str, data: bytes) -> None:
    """Content must match the extension (extension alone is not trusted)."""
    ext = Path(filename).suffix.lower()
    expected = _MAGIC.get(ext)
    if expected is None:
        if ext in {".txt", ".csv"}:
            if b"\x00" in data[:4096]:
                raise UploadRejected(
                    f"{safe_filename(filename)}: binary content in a text file"
                )
            return
        raise UploadRejected(f"{safe_filename(filename)}: unsupported file type")
    if not data.startswith(expected):
        raise UploadRejected(
            f"{safe_filename(filename)}: content does not match its extension"
        )


def pdf_is_encrypted(data: bytes) -> bool:
    """Cheap check: encrypted PDFs carry an /Encrypt entry in the trailer."""
    return b"/Encrypt" in data[-4096:] or b"/Encrypt" in data[:4096]


def validate_zip(zip_bytes: bytes) -> list[str]:
    """Validate an archive without extracting. Returns accepted entry names.

    Rejects: oversize, too many entries, traversal, symlinks, encrypted
    entries, nested archives, high compression ratio, declared-size overflow.
    """
    if len(zip_bytes) > MAX_FILE_BYTES:
        raise UploadRejected("ZIP is larger than the upload limit")
    try:
        archive = zipfile.ZipFile(BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise UploadRejected("ZIP is corrupt or not a ZIP file")
    names, total = [], 0
    with archive:
        entries = [e for e in archive.infolist() if not e.is_dir()]
        if len(entries) > MAX_ENTRIES:
            raise UploadRejected("ZIP contains too many files")
        for e in entries:
            if safe_archive_path(e.filename) is None:
                raise UploadRejected("ZIP contains an unsafe path")
            if ((e.external_attr >> 16) & 0o170000) == 0o120000:
                raise UploadRejected("ZIP contains a symbolic link")
            if e.flag_bits & 0x1:
                raise UploadRejected("ZIP contains encrypted entries")
            if Path(e.filename).suffix.lower() in {
                ".zip",
                ".7z",
                ".rar",
                ".gz",
                ".tar",
            }:
                raise UploadRejected("Nested archives are not accepted")
            total += e.file_size
            if total > MAX_UNPACKED_BYTES:
                raise UploadRejected("ZIP expands beyond the size limit")
            if (
                e.compress_size
                and e.file_size / e.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise UploadRejected(
                    "ZIP compression ratio is suspicious (possible zip bomb)"
                )
            names.append(e.filename)
    return names


def read_zip_entry_bounded(archive: zipfile.ZipFile, entry: zipfile.ZipInfo) -> bytes:
    """Read an entry but never more than its declared size (+1 detects lies)."""
    with archive.open(entry) as fh:
        data = fh.read(entry.file_size + 1)
    if len(data) != entry.file_size:
        raise UploadRejected("ZIP entry size does not match its header")
    return data


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------- privacy / masking
_PAN = re.compile(r"\b([A-Z]{5})(\d{4})([A-Z])\b")
_AADHAAR = re.compile(r"(?<![\d,.])(\d{4})\s?(\d{4})\s?(\d{4})(?![\d,.])")
_ACCOUNT = re.compile(r"\b(\d{8,18})\b")
_MOBILE = re.compile(r"(?<!\d)(?:\+91[- ]?)?([6-9]\d{9})(?!\d)")


def mask_sensitive(text: str) -> str:
    """Mask PAN, Aadhaar, account and mobile numbers (keep last 4)."""
    if not text:
        return text
    t = _PAN.sub(lambda m: "XXXXXXX" + m.group(2)[-3:] + m.group(3), str(text))
    t = _AADHAAR.sub(lambda m: "XXXX XXXX " + m.group(3), t)
    t = _MOBILE.sub(lambda m: "XXXXXX" + m.group(1)[-4:], t)
    t = _ACCOUNT.sub(lambda m: "X" * (len(m.group(1)) - 4) + m.group(1)[-4:], t)
    return t


class RedactingFilter(logging.Filter):
    """Keep identifiers, tokens and secrets out of ordinary logs.

    Also redacts passwords embedded in database URLs (scheme://user:pass@host).
    """

    _SECRET = re.compile(
        r"(?i)(password|secret|token|api[_-]?key|authorization)(\s*[=:]\s*)([^\s,;]+)"
    )
    _URL_CREDS = re.compile(r"(?i)([a-z][a-z0-9+.\-]*://[^:/\s@]+:)([^@\s]+)(@)")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        msg = self._URL_CREDS.sub(r"\1[REDACTED]\3", msg)
        msg = self._SECRET.sub(r"\1\2[REDACTED]", mask_sensitive(msg))
        record.msg, record.args = msg, ()
        return True


# ------------------------------------------------------ export safety
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value):
    """Neutralise spreadsheet formula injection in CSV/XLSX exports."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def sanitize_frame(df):
    """Return a copy of a DataFrame safe for CSV/Excel export."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object or str(out[col].dtype) == "string":
            out[col] = out[col].map(sanitize_cell)
    out.columns = [sanitize_cell(str(c)) for c in out.columns]
    return out


# ------------------------------------------------------ configuration
def production_errors(env: dict | None = None) -> list[str]:
    """Fail-closed production checks. Independent of config.settings."""
    e = os.environ if env is None else env
    # HERON_ENV is historical; Docker and config.settings use APP_ENV/ENVIRONMENT.
    if not any(
        e.get(k, "").strip().lower() == "production"
        for k in ("HERON_ENV", "APP_ENV", "ENVIRONMENT")
    ):
        return []
    errs = []
    if e.get("HERONIDP_DEV_MODE", "").strip() == "1":
        errs.append("HERONIDP_DEV_MODE must not be enabled.")
    if e.get("HERONIDP_DEMO_ALLOW_ALL_CASES", "").strip() == "1":
        errs.append("HERONIDP_DEMO_ALLOW_ALL_CASES must not be enabled.")
    if e.get("HERONIDP_DEMO_ALL_CASES_USER", "").strip():
        errs.append("HERONIDP_DEMO_ALL_CASES_USER must not be set.")
    for name in ("HERON_AUTH_BASE", "HERON_REDIRECT_URI"):
        if not e.get(name, "").startswith("https://"):
            errs.append(f"{name} must use https.")
    if not e.get("HERON_DATA_KEY", "").strip():
        errs.append("HERON_DATA_KEY (encryption at rest) is required.")
    ollama = e.get("OLLAMA_BASE_URL", "").strip()
    if not ollama:
        errs.append(
            "OLLAMA_BASE_URL must be set explicitly (the built-in default is a plain-HTTP "
            "internal address)."
        )
    elif not ollama.startswith("https://") and not re.match(
        r"http://(localhost|127\.0\.0\.1|\[::1\])", ollama
    ):
        errs.append(
            "OLLAMA_BASE_URL sends borrower text to another host; use https and an "
            "approved host, or keep it on localhost."
        )
    return errs


# ------------------------------------------------------ workflow
TRANSITIONS = {
    "Draft": {"Under Review"},
    "Sent Back": {"Under Review"},
    "Under Review": {"Approved", "Sent Back"},
    "Submitted for Checker": {"Approved", "Sent Back"},  # legacy label
    "Approved": {"Reopened", "Sent Back"},  # reopen by a checker
    "Reopened": {"Under Review"},
}


def validate_transition(
    old: str, new: str, actor: str, maker: str, is_checker: bool, reason: str = ""
) -> None:
    if new not in TRANSITIONS.get(old, set()):
        raise PermissionError(f"Transition {old} -> {new} is not allowed")
    if new in {"Approved", "Sent Back"}:
        if not is_checker:
            raise PermissionError("Checker role required")
        if actor.casefold() == (maker or "").casefold():
            raise PermissionError("Maker cannot decide their own case")
    if new in {"Sent Back", "Reopened"} and not reason.strip():
        raise ValueError("A reason is required")


# ------------------------------------------------------ database (PostgreSQL)
SCHEMA_VERSION = 1
_MIGRATION_LOCK_ID = 727002  # advisory lock key, serialises concurrent migrations


def normalize_database_url(url: str) -> str:
    """SQLAlchemy-style 'postgresql+psycopg://' -> libpq 'postgresql://'.

    Only the scheme prefix is rewritten, so passwords with special characters
    are never altered. Anything that is not PostgreSQL is refused (no SQLite).
    """
    url = (url or "").strip()
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql://" + url[len(prefix) :]
            break
    if not url.startswith("postgresql://"):
        raise RuntimeError("HeronIDP requires a PostgreSQL database URL.")
    return url


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(url: str):
    """Open a PostgreSQL connection with explicit transactions (no autocommit)."""
    import psycopg

    return psycopg.connect(normalize_database_url(url), autocommit=False)


def migrate(conn) -> int:
    """Versioned, additive migrations in ONE transaction; commits on success.

    Re-runnable. Concurrent callers are serialised by an advisory lock.
    Recovery: take a dump first (see backup()); migrations only ADD objects.
    Returns the current schema version.
    """
    try:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK_ID,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version("
            "version INTEGER PRIMARY KEY, applied_at TEXT)"
        )
        current = conn.execute(
            "SELECT COALESCE(MAX(version),0) FROM schema_version"
        ).fetchone()[0]
        if current < 1:
            # Append-only history of every extraction correction.
            conn.execute("""CREATE TABLE IF NOT EXISTS extraction_corrections(
                correction_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                case_id TEXT NOT NULL, review_key TEXT NOT NULL, document TEXT,
                field_name TEXT, page TEXT, previous_value TEXT, revised_value TEXT,
                reason TEXT NOT NULL, evidence_reference TEXT,
                actor TEXT NOT NULL, created_at TEXT NOT NULL)""")
            # Versioned rule registry; results store the version used.
            conn.execute("""CREATE TABLE IF NOT EXISTS audit_rule_versions(
                rule_id TEXT NOT NULL, version INTEGER NOT NULL, description TEXT,
                rationale TEXT, document_types TEXT, severity TEXT, tolerance TEXT,
                effective_date TEXT, approval_status TEXT DEFAULT 'Draft',
                approved_by TEXT, PRIMARY KEY(rule_id, version))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS audit_runs(
                run_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                case_id TEXT NOT NULL, executed_at TEXT NOT NULL, executed_by TEXT,
                app_version TEXT, extraction_version TEXT, ocr_engine TEXT,
                rules_json TEXT, input_hashes_json TEXT)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS access_log(
                log_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                event_time TEXT, actor TEXT, action TEXT, case_id TEXT, outcome TEXT)""")
            conn.execute("""CREATE OR REPLACE FUNCTION prevent_history_mutation()
                RETURNS TRIGGER AS $$
                BEGIN
                    RAISE EXCEPTION 'History records cannot be changed';
                END;
                $$ LANGUAGE plpgsql""")
            # Table/verb names come from this fixed tuple, never from user input.
            for tbl in ("extraction_corrections", "audit_runs", "access_log"):
                for verb in ("UPDATE", "DELETE"):
                    name = f"immut_{tbl}_{verb.lower()}"
                    conn.execute(f'DROP TRIGGER IF EXISTS "{name}" ON "{tbl}"')
                    conn.execute(
                        f'CREATE TRIGGER "{name}" BEFORE {verb} ON "{tbl}" '
                        "FOR EACH ROW EXECUTE FUNCTION prevent_history_mutation()"
                    )
            conn.execute("INSERT INTO schema_version VALUES(%s, %s)", (1, _now_iso()))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]


def record_correction(
    conn,
    case_id,
    review_key,
    document,
    field,
    page,
    previous,
    revised,
    reason,
    actor,
    evidence_ref="",
):
    """Append one correction row. The caller owns commit/rollback."""
    if not str(reason).strip():
        raise ValueError("A reason is required for every correction")
    if not str(actor).strip():
        raise ValueError("An actor is required")
    conn.execute(
        """INSERT INTO extraction_corrections(case_id,review_key,document,field_name,page,
        previous_value,revised_value,reason,evidence_reference,actor,created_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            case_id,
            review_key,
            document,
            field,
            str(page),
            previous,
            revised,
            reason,
            evidence_ref,
            actor,
            _now_iso(),
        ),
    )


def backup(database_url: str, dest_path: str) -> None:
    """Logical backup with pg_dump (custom format). Never overwrites a file.

    The password is passed through PGPASSWORD, not the command line, so it is
    not visible in process listings or logs. The dump is verified with
    `pg_restore --list` before the function returns.
    """
    if Path(dest_path).exists():
        raise FileExistsError(dest_path)
    parsed = urlparse(normalize_database_url(database_url))
    env = dict(os.environ)
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    command = [
        "pg_dump",
        "--format=custom",
        "--no-password",
        "--host",
        parsed.hostname or "localhost",
        "--port",
        str(parsed.port or 5432),
        "--username",
        unquote(parsed.username or ""),
        "--dbname",
        (parsed.path or "/").lstrip("/"),
        "--file",
        str(dest_path),
    ]
    try:
        subprocess.run(command, env=env, check=True, capture_output=True, timeout=3600)
        subprocess.run(
            ["pg_restore", "--list", str(dest_path)],
            check=True,
            capture_output=True,
            timeout=300,
        )
    except Exception:
        # Do not leave a partial or unverified dump behind.
        Path(dest_path).unlink(missing_ok=True)
        raise RuntimeError("Backup failed or did not pass verification") from None
