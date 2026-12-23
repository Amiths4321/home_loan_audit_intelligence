"""Audit run record and agent workflow (Step 3, core).

* AuditRun keeps its state in an explicit, append-only JSON-lines file (no database change). Each
  step records its name, input hash (never raw values), output summary, timestamps, model ID, and any
  failure. A run ID is passed explicitly between steps.
* Retry: a failed step is retried at most once. If it still fails, the failure is recorded and the
  remaining checks continue. A check is never silently dropped.
* Planner decides the check order. Rule-check runs the deterministic rules. Reviewer only adds flags:
  it cannot change a rule result. Drafting produces text marked DRAFT that cannot be exported until a
  named human approves it.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from src.security.masking import _keep_last

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "data" / "audit_runs"
MODEL_ID = "deterministic-rules-v1"   # no language model is used by the rule-check path
MAX_ATTEMPTS = 2                      # one retry


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


@dataclass
class AuditRun:
    loan_reference: str
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    log_dir: Path = DEFAULT_DIR
    started_at: str = field(default_factory=_now)
    steps: list = field(default_factory=list)
    db_conn: object = None   # optional psycopg connection: each step is also written to audit_run_steps

    def __post_init__(self):
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.log_dir / f"{self.run_id}.jsonl"
        self._write({"event": "RUN_STARTED", "run_id": self.run_id, "loan": _keep_last(self.loan_reference),
                     "at": self.started_at, "model_id": MODEL_ID})

    def _write(self, record: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")

    def run_step(self, name: str, fn: Callable[[], Any], inputs: Any) -> dict:
        """Run one check with at most one retry. Always returns a record; never drops the step."""
        attempts, last_error = 0, None
        output = None
        started = _now()
        while attempts < MAX_ATTEMPTS:
            attempts += 1
            try:
                output = fn()
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001 - recorded below, not hidden
                last_error = f"{type(exc).__name__}: {exc}"
        status = "FAILED" if last_error else "OK"
        record = {
            "event": "STEP", "run_id": self.run_id, "step": name, "status": status, "attempts": attempts,
            "started_at": started, "finished_at": _now(), "model_id": MODEL_ID,
            "input_sha256": _hash(inputs), "error": last_error,
            "output_summary": _summary(output) if status == "OK" else None,
        }
        self.steps.append(record)
        self._write(record)
        if self.db_conn is not None:
            from src.db.governance_store import record_step_db
            record_step_db(self.db_conn, self.run_id, record)
        return record

    def finish(self) -> None:
        failed = [s["step"] for s in self.steps if s["status"] == "FAILED"]
        self._write({"event": "RUN_FINISHED", "run_id": self.run_id, "at": _now(), "failed_steps": failed})


def _summary(output: Any) -> Any:
    if isinstance(output, list):
        return {"count": len(output)}
    if isinstance(output, dict):
        return {"keys": sorted(output)[:20]}
    return str(output)[:200]


# ---- planner -----------------------------------------------------------------

def plan_checks(facts_present: dict) -> list[str]:
    """Deterministic order. Checks whose inputs are absent still run and report INSUFFICIENT evidence."""
    order = ["applicability", "lender_scope", "prepayment_rules", "fixed_rate_policy", "disclosure"]
    return order


# ---- reviewer ----------------------------------------------------------------

def review_results(results: list) -> list[dict]:
    """Adds flags only. Never changes a status. Flags missing evidence and contradictions."""
    flags = []
    for r in results:
        if r.status == "VIOLATION" and not r.enforceable:
            flags.append({"rule_id": r.rule_id, "flag": "CONTRADICTION",
                          "detail": "VIOLATION reported without an enforceable rule"})
        if r.status == "VERIFY" and not r.explanation:
            flags.append({"rule_id": r.rule_id, "flag": "MISSING_EXPLANATION"})
        if r.status == "VERIFY" and r.needs_human_review is False:
            flags.append({"rule_id": r.rule_id, "flag": "HUMAN_REVIEW_NOT_SET"})
    return flags


# ---- drafting ----------------------------------------------------------------

@dataclass
class Draft:
    text: str
    cites: tuple
    status: str = "DRAFT"
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None

    def approve(self, approver: str) -> None:
        if not (approver or "").strip():
            raise ValueError("A named approver is required.")
        self.status, self.approved_by, self.approved_at = "APPROVED", approver.strip(), _now()

    def export(self) -> str:
        if self.status != "APPROVED":
            raise PermissionError("Draft is not approved; export is blocked.")
        return self.text


def draft_summary(results: list) -> Draft:
    lines = [f"{r.rule_id}: {r.status} ({r.clause}). {r.explanation}" for r in results]
    cites = tuple(sorted({r.rule_id for r in results}))
    return Draft(text="\n".join(lines), cites=cites)
