"""Database-backed governance stores (consent, draft approvals, saved reports, audit-run steps).

Same behaviour as the file stores they replace. Writes use INSERT only (the tables are append-only).
A store is used only when the database is reachable; otherwise the caller keeps its file store.
Borrower IDs are hashed before they reach this module.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from src.governance.governance import GovernanceError, borrower_hash

PURPOSES = ("LOAN_AUDIT", "DOCUMENT_PROCESSING", "MODEL_ASSISTANCE")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def connect_or_none():
    """psycopg connection to the configured database, or None when it cannot be reached."""
    try:
        import psycopg
        from config.settings import get_settings
        url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        return psycopg.connect(url, connect_timeout=3)
    except Exception:  # noqa: BLE001
        return None


class DbConsentStore:
    def __init__(self, conn):
        self.conn = conn

    def _insert(self, borrower_id, purpose, event_type, source, notice_version):
        if purpose not in PURPOSES:
            raise GovernanceError(f"unknown consent purpose {purpose!r}")
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO consent_events (event_id, borrower_hash, purpose, event_type, source, notice_version, recorded_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, now())",
                (str(uuid.uuid4()), borrower_hash(borrower_id), purpose, event_type, source, notice_version))
        self.conn.commit()

    def grant(self, borrower_id, purpose, source, notice_version):
        if not (source or "").strip() or not (notice_version or "").strip():
            raise GovernanceError("consent needs a source and the notice version shown")
        self._insert(borrower_id, purpose, "CONSENT_GRANTED", source.strip(), notice_version.strip())

    def withdraw(self, borrower_id, purpose, source):
        self._insert(borrower_id, purpose, "CONSENT_WITHDRAWN", (source or "").strip() or "unspecified", None)

    def status(self, borrower_id, purpose):
        with self.conn.cursor() as cur:
            cur.execute("SELECT event_type FROM consent_events WHERE borrower_hash = %s AND purpose = %s "
                        "ORDER BY recorded_at DESC, event_id DESC LIMIT 1",
                        (borrower_hash(borrower_id), purpose))
            row = cur.fetchone()
        if row is None:
            return "NONE"
        return "GRANTED" if row[0] == "CONSENT_GRANTED" else "WITHDRAWN"


class DbApprovalLog:
    """Draft approvals bound to the exact text hash."""

    def __init__(self, conn):
        self.conn = conn

    def approve(self, draft, approver: str, roles, rationale: str) -> dict:
        from src.drafting.drafts import APPROVER_ROLES, DraftError
        if not (approver or "").strip():
            raise DraftError("a named approver is required")
        if not set(roles) & set(APPROVER_ROLES):
            raise DraftError("approver does not hold a drafting approver role")
        if len((rationale or "").strip()) < 10:
            raise DraftError("approval needs a rationale of at least 10 characters")
        role = sorted(set(roles) & set(APPROVER_ROLES))[0]
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO draft_approvals (approval_id, draft_kind, loan_reference_masked, text_sha256, "
                "approver_user_id, approver_role, rationale, approved_at) VALUES (%s, %s, %s, %s, %s, %s, %s, now())",
                (str(uuid.uuid4()), draft.kind, draft.loan_reference, draft.sha256, approver.strip(), role,
                 rationale.strip()))
        self.conn.commit()
        return {"sha256": draft.sha256, "approver": approver.strip(), "role": role}

    def is_approved(self, draft) -> bool:
        with self.conn.cursor() as cur:
            cur.execute("SELECT 1 FROM draft_approvals WHERE text_sha256 = %s LIMIT 1", (draft.sha256,))
            return cur.fetchone() is not None


def save_report_db(conn, report: dict) -> str:
    body = json.dumps(report, sort_keys=True, default=str)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO saved_reports (report_sha256, audit_run_id, loan_reference_masked, generated_at, body) "
            "VALUES (%s, %s, %s, now(), %s::jsonb) ON CONFLICT (report_sha256) DO NOTHING",
            (digest, report.get("audit_run_id") or "unknown", report.get("loan_reference") or "",
             body))
    conn.commit()
    return digest


def record_step_db(conn, run_id: str, record: dict) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO audit_run_steps (step_id, run_id, step_name, status, attempts, input_sha256, output_summary, "
            "error, model_id, started_at, finished_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (str(uuid.uuid4()), run_id, record["step"], record["status"], record["attempts"],
             record["input_sha256"], json.dumps(record.get("output_summary"), default=str), record.get("error"),
             record["model_id"], record["started_at"], record["finished_at"]))
    conn.commit()


REGULATORY_APPROVER_ROLE = "REGULATORY_APPROVER"


def record_rule_approval(conn, *, rule_id: str, rule_version: str, source_document_ref: str, source_url: str,
                         source_checked_on, approver: str, roles, decision: str, previous_status: str,
                         new_status: str, effective_date, rationale: str) -> str:
    """Records a rule decision. It does NOT change the rule: the registry still reads its configuration file.
    ACTIVATE needs a source check date and an effective date, and must come from the regulatory approver role."""
    if REGULATORY_APPROVER_ROLE not in set(roles):
        raise GovernanceError("only the regulatory approver role may record a rule decision")
    if not (approver or "").strip():
        raise GovernanceError("a named approver is required")
    if decision == "ACTIVATE" and (source_checked_on is None or effective_date is None):
        raise GovernanceError("ACTIVATE needs the date the primary source was checked and a verified effective date")
    if len((rationale or "").strip()) < 20:
        raise GovernanceError("rationale must be at least 20 characters")
    approval_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO regulatory_rule_approvals (approval_id, rule_id, rule_version, source_document_ref, source_url, "
            "source_checked_on, approver_user_id, approver_role, decision, previous_status, new_status, effective_date, "
            "rationale, approved_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())",
            (approval_id, rule_id, rule_version, source_document_ref, source_url, source_checked_on, approver.strip(),
             REGULATORY_APPROVER_ROLE, decision, previous_status, new_status, effective_date, rationale.strip()))
    conn.commit()
    return approval_id
