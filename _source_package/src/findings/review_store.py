import sqlite3
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path("data/processed/audit_reviews.db")

STATUSES = {
    "OPEN",
    "ACCEPTED",
    "REJECTED",
    "NEEDS_MORE_EVIDENCE",
}


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB_PATH)


def initialize_db():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS finding_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                finding_key TEXT NOT NULL UNIQUE,
                loan_id TEXT,
                rule_id TEXT,
                severity TEXT,
                description TEXT,
                status TEXT NOT NULL DEFAULT 'OPEN',
                reviewer TEXT,
                comments TEXT,
                updated_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS review_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                finding_key TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT NOT NULL,
                reviewer TEXT,
                comments TEXT,
                changed_at TEXT NOT NULL
            )
        """)


def sync_findings(findings_df):
    initialize_db()

    with connect() as conn:
        for index, row in findings_df.reset_index(drop=True).iterrows():
            loan_id = str(row.get("loan_id", ""))
            rule_id = str(row.get("rule_id", ""))
            description = str(
                row.get("description", row.get("finding", ""))
            )
            severity = str(row.get("severity", ""))

            # Stable within the same batch ordering and rule output.
            finding_key = f"{loan_id}|{rule_id}|{index}"

            conn.execute("""
                INSERT OR IGNORE INTO finding_reviews (
                    finding_key, loan_id, rule_id, severity,
                    description, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'OPEN', ?)
            """, (
                finding_key, loan_id, rule_id, severity,
                description, datetime.now(timezone.utc).isoformat()
            ))


def get_reviews():
    initialize_db()
    with connect() as conn:
        import pandas as pd
        return pd.read_sql_query(
            "SELECT * FROM finding_reviews ORDER BY updated_at DESC",
            conn,
        )


def update_review(finding_key, new_status, reviewer, comments):
    if new_status not in STATUSES:
        raise ValueError("Invalid review status")

    if not reviewer.strip():
        raise ValueError("Reviewer identity is required")

    now = datetime.now(timezone.utc).isoformat()

    with connect() as conn:
        current = conn.execute(
            "SELECT status FROM finding_reviews WHERE finding_key = ?",
            (finding_key,),
        ).fetchone()

        if current is None:
            raise ValueError("Finding not found")

        old_status = current[0]

        conn.execute("""
            UPDATE finding_reviews
            SET status = ?, reviewer = ?, comments = ?, updated_at = ?
            WHERE finding_key = ?
        """, (new_status, reviewer.strip(), comments.strip(), now, finding_key))

        conn.execute("""
            INSERT INTO review_history (
                finding_key, old_status, new_status,
                reviewer, comments, changed_at
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, (
            finding_key, old_status, new_status,
            reviewer.strip(), comments.strip(), now
        ))


def get_history(finding_key):
    initialize_db()
    with connect() as conn:
        import pandas as pd
        return pd.read_sql_query(
            """
            SELECT old_status, new_status, reviewer, comments, changed_at
            FROM review_history
            WHERE finding_key = ?
            ORDER BY id DESC
            """,
            conn,
            params=(finding_key,),
        )
