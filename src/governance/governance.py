"""Governance and privacy controls (Step 6). Demo scope: append-only files, no schema change.

* Consent: each grant and each withdrawal is an append-only event with source, timestamp, purpose,
  and the notice version shown. Current status is derived from the latest event for a borrower and purpose.
* Notices: the notice version shown to each borrower is recorded.
* Retention: a deletion job removes audit-run logs older than the configured period. It is dry-run
  by default, and it never touches consent or notice records.
* Model data policy: borrower data may go only to a model whose retention terms are approved in config.
* DPDP milestones: hooks only. Their dates are VERIFY until checked against the official gazette.
* Human review: any VIOLATION that could lead to borrower action requires human review before it is final.

Borrower identifiers are stored as salted SHA-256 hashes, never as raw values.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "governance.json"
DEFAULT_DIR = ROOT / "data" / "governance"
PURPOSES = ("LOAN_AUDIT", "DOCUMENT_PROCESSING", "MODEL_ASSISTANCE")


class GovernanceError(ValueError):
    pass


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _salt() -> str:
    return os.environ.get("HERON_GOV_SALT", "demo-only-salt")


def borrower_hash(borrower_id: str) -> str:
    if not (borrower_id or "").strip():
        raise GovernanceError("borrower id is required")
    return hashlib.sha256((_salt() + borrower_id.strip()).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ConsentStore:
    def __init__(self, directory: Path = DEFAULT_DIR):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "consent_events.jsonl"

    def _append(self, record: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")

    def _events(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def grant(self, borrower_id: str, purpose: str, source: str, notice_version: str) -> dict:
        self._check_purpose(purpose)
        if not (source or "").strip() or not (notice_version or "").strip():
            raise GovernanceError("consent needs a source and the notice version shown")
        ev = {"event": "CONSENT_GRANTED", "borrower": borrower_hash(borrower_id), "purpose": purpose,
              "source": source.strip(), "notice_version": notice_version.strip(), "at": _now()}
        self._append(ev)
        return ev

    def withdraw(self, borrower_id: str, purpose: str, source: str) -> dict:
        self._check_purpose(purpose)
        ev = {"event": "CONSENT_WITHDRAWN", "borrower": borrower_hash(borrower_id), "purpose": purpose,
              "source": (source or "").strip() or "unspecified", "at": _now()}
        self._append(ev)
        return ev

    def status(self, borrower_id: str, purpose: str) -> str:
        self._check_purpose(purpose)
        h = borrower_hash(borrower_id)
        latest = None
        for ev in self._events():
            if ev.get("borrower") == h and ev.get("purpose") == purpose and ev["event"].startswith("CONSENT_"):
                latest = ev
        if latest is None:
            return "NONE"
        return "GRANTED" if latest["event"] == "CONSENT_GRANTED" else "WITHDRAWN"

    def history(self, borrower_id: str) -> list[dict]:
        h = borrower_hash(borrower_id)
        return [ev for ev in self._events() if ev.get("borrower") == h]

    @staticmethod
    def _check_purpose(purpose: str) -> None:
        if purpose not in PURPOSES:
            raise GovernanceError(f"unknown consent purpose {purpose!r}")


def may_process(store: ConsentStore, borrower_id: str, purpose: str) -> bool:
    """Processing needs current consent for the purpose. Withdrawn or missing consent means no."""
    return store.status(borrower_id, purpose) == "GRANTED"


def model_allowed_for_borrower_data(model_id: str, config: dict) -> bool:
    """A model may receive borrower data only if its retention terms are approved in config."""
    entry = (config.get("approved_models") or {}).get(model_id)
    return bool(entry and entry.get("retention_terms_approved") is True)


def dpdp_status(config: dict, on: date) -> list[dict]:
    """Milestones and whether they are in force on a date. Dates are VERIFY until gazette-checked."""
    out = []
    for m in config.get("dpdp_milestones", []):
        when = date.fromisoformat(m["date"])
        out.append({"milestone": m["name"], "date": m["date"], "in_force_on_date": on >= when,
                    "status": m.get("status", "VERIFY")})
    return out


def requires_human_review(rule_status: str, could_lead_to_borrower_action: bool) -> bool:
    """A VIOLATION that could lead to borrower action is never final without a human."""
    return rule_status == "VIOLATION" and could_lead_to_borrower_action or rule_status == "VERIFY"


@dataclass(frozen=True)
class RetentionPlan:
    candidates: list
    dry_run: bool


def plan_retention(log_dir: Path, retention_days: int, now: Optional[datetime] = None) -> RetentionPlan:
    """Audit-run logs older than retention_days. Consent and notice records are never candidates."""
    if retention_days < 1:
        raise GovernanceError("retention_days must be at least 1")
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
    candidates = []
    if log_dir.exists():
        for p in sorted(log_dir.glob("*.jsonl")):
            if datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc) < cutoff:
                candidates.append(str(p.name))
    return RetentionPlan(candidates=candidates, dry_run=True)


def apply_retention(plan: RetentionPlan, log_dir: Path, confirm: bool = False) -> list[str]:
    """Deletes only when confirm=True. Default is a dry run that deletes nothing."""
    if not confirm:
        return []
    removed = []
    for name in plan.candidates:
        (log_dir / name).unlink()
        removed.append(name)
    return removed
