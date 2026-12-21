"""PostgreSQL support layer for HeronIDP (replaces all SQLite-specific behaviour).

- HeronConnection / HeronCursor: Psycopg 3 classes that accept the app's existing
  qmark-style SQL ("?") and translate it to "%s", convert SQLite-only syntax
  (INSERT OR IGNORE, AS 'alias') and expose `in_transaction`.
  Translation also applies to pandas.read_sql_query, which goes through the cursor.
- ensure_v2_schema(): valid PostgreSQL tables, trigger functions and triggers.
- No SQLite fallback exists anywhere in this module.
"""

import re

import psycopg


# ---------------------------------------------------------------------------
# SQL translation
# ---------------------------------------------------------------------------
def _convert_qmarks(sql):
    """'?' outside quotes -> '%s'; literal '%' escaped. Only called if a '?' exists."""
    out, quote, i = [], None, 0
    while i < len(sql):
        ch = sql[i]
        if quote:
            out.append("%%" if ch == "%" else ch)
            if ch == quote:
                if sql[i + 1 : i + 2] == quote:  # doubled quote inside literal
                    out.append(quote)
                    i += 1
                else:
                    quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "?":
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _has_qmark(sql):
    quote = None
    for ch in sql:
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "?":
            return True
    return False


def translate_sql(query):
    if not isinstance(query, str):
        return query
    q = re.sub(r"(?i)\bAS\s+'([^']+)'", r'AS "\1"', q := query)  # 'alias' -> "alias"
    if re.search(r"(?i)\bINSERT\s+OR\s+REPLACE\b|\bREPLACE\s+INTO\b", q):
        raise NotImplementedError(
            "INSERT OR REPLACE must be rewritten as INSERT ... ON CONFLICT DO UPDATE."
        )
    if re.search(r"(?i)\bINSERT\s+OR\s+IGNORE\s+INTO\b", q):
        q = re.sub(r"(?i)\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", q)
        if not re.search(r"(?i)\bON\s+CONFLICT\b", q):
            q = q.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    q = re.sub(r"(?i)\bIFNULL\s*\(", "COALESCE(", q)
    if _has_qmark(q):
        q = _convert_qmarks(q)
    return q


class HeronCursor(psycopg.Cursor):
    def execute(self, query, params=None, **kwargs):
        return super().execute(translate_sql(query), params, **kwargs)

    def executemany(self, query, params_seq, **kwargs):
        return super().executemany(translate_sql(query), params_seq, **kwargs)


class HeronConnection(psycopg.Connection):
    @property
    def in_transaction(self):
        return self.info.transaction_status != psycopg.pq.TransactionStatus.IDLE


def connect(url):
    """Open a PostgreSQL connection (transactions explicit, never autocommit)."""
    return HeronConnection.connect(url, autocommit=False, cursor_factory=HeronCursor)


# ---------------------------------------------------------------------------
# Schema (PostgreSQL only)
# ---------------------------------------------------------------------------
_HISTORY_FN = """
CREATE OR REPLACE FUNCTION prevent_history_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'History records cannot be changed';
END;
$$ LANGUAGE plpgsql
"""

_LOCK_FN = """
CREATE OR REPLACE FUNCTION prevent_locked_case_mutation() RETURNS TRIGGER AS $$
DECLARE
    case_status TEXT;
    target_case_id TEXT;
BEGIN
    IF TG_OP IN ('DELETE', 'UPDATE') THEN
        target_case_id := OLD.case_id;
    ELSE
        target_case_id := NEW.case_id;
    END IF;

    -- one-time legacy follow-up import is exempt
    IF TG_OP = 'INSERT' AND TG_TABLE_NAME = 'audit_exceptions'
       AND COALESCE(to_jsonb(NEW)->>'category', '') = 'Legacy follow-up' THEN
        RETURN NEW;
    END IF;

    SELECT status INTO case_status FROM audit_cases WHERE case_id = target_case_id;

    IF case_status IN ('Approved', 'Under Review', 'Submitted for Checker')
       AND (TG_TABLE_NAME <> 'rule_reviews' OR case_status = 'Approved') THEN
        RAISE EXCEPTION 'Case is locked';
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_LEGACY_COPY = """
INSERT INTO audit_exceptions
 (exception_id, case_id, starter_key, title, category, description, source_page,
  assigned_to, due_date, status, resolution_notes, created_at, updated_at,
  created_by, resolved_by, resolved_at)
SELECT case_id || '-' || item_key, case_id, item_key, COALESCE(title, item_key),
  'Legacy follow-up', issue, source_page, assigned_to, due_date,
  CASE status WHEN 'In progress' THEN 'In Progress'
              WHEN 'Pending source verification' THEN 'Pending Evidence'
              ELSE COALESCE(status, 'Open') END,
  resolution_notes, updated_at, updated_at, updated_by,
  CASE WHEN status IN ('Resolved','Waived') THEN updated_by ELSE '' END,
  CASE WHEN status IN ('Resolved','Waived') THEN updated_at ELSE '' END
FROM report_followup_items
ON CONFLICT DO NOTHING
"""


def ensure_v2_schema(conn):
    """Additive, repeatable schema. Caller commits."""
    conn.execute("""CREATE TABLE IF NOT EXISTS audit_exceptions (
        exception_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, starter_key TEXT,
        title TEXT NOT NULL, category TEXT DEFAULT '', description TEXT DEFAULT '',
        source_document TEXT DEFAULT '', source_page TEXT DEFAULT '', expected_value TEXT DEFAULT '',
        observed_value TEXT DEFAULT '', variance TEXT DEFAULT '', severity TEXT DEFAULT 'Medium',
        priority TEXT DEFAULT 'Medium', assigned_to TEXT DEFAULT '', due_date TEXT DEFAULT '',
        status TEXT DEFAULT 'Open', evidence_reference TEXT DEFAULT '', resolution_notes TEXT DEFAULT '',
        created_at TEXT, updated_at TEXT, created_by TEXT, resolved_by TEXT DEFAULT '',
        resolved_at TEXT DEFAULT '', UNIQUE(case_id, starter_key))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS repayment_reconciliation (
        case_id TEXT PRIMARY KEY, data_json TEXT, updated_by TEXT, updated_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS report_versions (
        case_id TEXT, version_no INTEGER, sha256 TEXT, pdf BYTEA, case_status TEXT,
        created_by TEXT, created_at TEXT, PRIMARY KEY(case_id, version_no))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS manual_findings (
        finding_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, title TEXT, description TEXT,
        source_document TEXT, source_page TEXT, evidence TEXT, risk_category TEXT, severity TEXT,
        recommendation TEXT, responsible_party TEXT, status TEXT, reviewer_comments TEXT,
        created_by TEXT, created_at TEXT, updated_by TEXT, updated_at TEXT)""")

    # Immutable history
    conn.execute(_HISTORY_FN)
    for table in ("audit_events", "report_versions", "case_document_versions"):
        for verb in ("UPDATE", "DELETE"):
            name = f"keep_{table}_{verb.lower()}"
            conn.execute(f'DROP TRIGGER IF EXISTS "{name}" ON "{table}"')
            conn.execute(
                f'CREATE TRIGGER "{name}" BEFORE {verb} ON "{table}" '
                "FOR EACH ROW EXECUTE FUNCTION prevent_history_mutation()"
            )

    # One-time legacy import (before the lock triggers are attached)
    conn.execute(_LEGACY_COPY)

    # Locked-case protection
    conn.execute(_LOCK_FN)
    for table in (
        "field_reviews",
        "rule_reviews",
        "field_assignments",
        "audit_exceptions",
        "repayment_reconciliation",
        "manual_findings",
    ):
        name = f"lock_{table}_mutation"
        conn.execute(f'DROP TRIGGER IF EXISTS "{name}" ON "{table}"')
        conn.execute(
            f'CREATE TRIGGER "{name}" BEFORE INSERT OR UPDATE OR DELETE ON "{table}" '
            "FOR EACH ROW EXECUTE FUNCTION prevent_locked_case_mutation()"
        )


def create_base_tables(conn):
    """Core workflow tables (idempotent). Caller commits."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(727001)")  # serialise DDL
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_cases (
                case_id TEXT PRIMARY KEY,
                case_name TEXT,
                status TEXT,
                maker TEXT,
                checker TEXT,
                created_at TEXT,
                updated_at TEXT,
                decision_note TEXT,
                documents_json TEXT DEFAULT '[]',
                snapshot_json TEXT DEFAULT '{}',
                critical_count INTEGER DEFAULT 0,
                major_count INTEGER DEFAULT 0,
                review_count INTEGER DEFAULT 0,
                ocr_failure_count INTEGER DEFAULT 0,
                loan_reference TEXT DEFAULT '',
                borrower_masked TEXT DEFAULT '',
                assigned_to TEXT DEFAULT '',
                due_date TEXT DEFAULT ''
            )
        """)

        # Safe column additions if upgrading an older PostgreSQL audit_cases table
        cur.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'audit_cases'
        """)
        existing_columns = {row[0] for row in cur.fetchall()}

        for column, declaration in [
            ("documents_json", "TEXT DEFAULT '[]'"),
            ("snapshot_json", "TEXT DEFAULT '{}'"),
            ("critical_count", "INTEGER DEFAULT 0"),
            ("major_count", "INTEGER DEFAULT 0"),
            ("review_count", "INTEGER DEFAULT 0"),
            ("ocr_failure_count", "INTEGER DEFAULT 0"),
            ("loan_reference", "TEXT DEFAULT ''"),
            ("borrower_masked", "TEXT DEFAULT ''"),
            ("assigned_to", "TEXT DEFAULT ''"),
            ("due_date", "TEXT DEFAULT ''"),
        ]:
            if column not in existing_columns:
                cur.execute(
                    f"ALTER TABLE audit_cases ADD COLUMN IF NOT EXISTS {column} {declaration}"
                )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS field_reviews (
                case_id TEXT,
                review_key TEXT,
                document TEXT,
                field_name TEXT,
                page TEXT,
                extracted_value TEXT,
                corrected_value TEXT,
                decision TEXT,
                severity TEXT,
                comment TEXT,
                waiver_justification TEXT,
                updated_by TEXT,
                updated_at TEXT,
                PRIMARY KEY (case_id, review_key)
            )
        """)

        # audit_events is the shared ORM/API table owned by Alembic (baseline).

        cur.execute("""
            CREATE TABLE IF NOT EXISTS field_assignments (
                case_id TEXT,
                review_key TEXT,
                assigned_to TEXT,
                assigned_by TEXT,
                updated_at TEXT,
                PRIMARY KEY (case_id, review_key)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS rule_reviews (
                case_id TEXT,
                rule_key TEXT,
                decision TEXT,
                comment TEXT,
                actor TEXT,
                updated_at TEXT,
                PRIMARY KEY (case_id, rule_key)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS workspace_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT,
                updated_by TEXT,
                updated_at TEXT
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS case_document_versions (
                version_id BIGSERIAL PRIMARY KEY,
                case_id TEXT,
                document_name TEXT,
                content_hash TEXT,
                stored_path TEXT,
                uploaded_by TEXT,
                uploaded_at TEXT,
                UNIQUE (case_id, document_name, content_hash)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS report_followup_items (
                case_id TEXT NOT NULL,
                item_key TEXT NOT NULL,
                title TEXT,
                source_page TEXT,
                issue TEXT,
                status TEXT DEFAULT 'Open',
                assigned_to TEXT DEFAULT '',
                due_date TEXT DEFAULT '',
                resolution_notes TEXT DEFAULT '',
                updated_by TEXT DEFAULT '',
                updated_at TEXT DEFAULT '',
                PRIMARY KEY (case_id, item_key)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS report_reconciliation (
                case_id TEXT PRIMARY KEY,
                loan_amount DOUBLE PRECISION DEFAULT 150.0,
                schedule_total DOUBLE PRECISION DEFAULT 150.04,
                tolerance DOUBLE PRECISION DEFAULT 0.005,
                notes TEXT DEFAULT '',
                updated_by TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
        """)

    # schema is finalised and committed by _workflow_db()


def apply_schema(conn):
    """Create/upgrade every workflow table. Used by migrations and by dev startup."""
    import heron_hardening as hh

    try:
        create_base_tables(conn)
        ensure_v2_schema(conn)
        conn.commit()
        hh.migrate(conn)  # versioned hardening tables; commits itself
    except Exception:
        conn.rollback()
        raise


_REQUIRED_TABLES = (
    "audit_cases",
    "field_reviews",
    "audit_events",
    "report_versions",
    "audit_exceptions",
    "manual_findings",
    "extraction_corrections",
    "schema_version",
)


def require_schema(conn):
    """Fail fast (no DDL) when the migrated schema is missing. For production."""
    have = {
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public'"
        )
    }
    conn.rollback()
    missing = [t for t in _REQUIRED_TABLES if t not in have]
    if missing:
        raise RuntimeError(
            "Database schema is not migrated (missing: "
            + ", ".join(missing)
            + "). Run `alembic upgrade head` with the migrator role."
        )
