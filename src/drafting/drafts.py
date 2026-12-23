"""Drafts with human sign-off (Step 5).

Drafts are built only from rule results and their evidence references. They are template-based (no
language model), so each sentence comes from a result's own explanation. Every draft is DRAFT until a
named person with an approver role approves that exact text. Approval is bound to a SHA-256 of the
text, so any edit after approval blocks export. Approvals are an append-only log.

Borrower notices are for human use only: they describe items under review, never a final conclusion.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from src.security.masking import _keep_last

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOG = ROOT / "data" / "drafts" / "approvals.jsonl"
KINDS = ("FINDING_SUMMARY", "REVIEWER_NOTE", "BORROWER_NOTICE")
APPROVER_ROLES = frozenset({"REVIEWER", "REGULATORY_APPROVER"})
DISCLAIMER = "Audit observations only. Not a legal conclusion. No loan is approved, rejected or changed."


class DraftError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Draft:
    kind: str
    loan_reference: str        # masked
    text: str
    cites: tuple               # rule IDs used
    evidence_refs: tuple       # evidence references used
    status: str = "DRAFT"

    @property
    def sha256(self) -> str:
        return _sha(self.text)


def _numbers(text: str) -> set:
    return set(re.findall(r"\d[\d,]*(?:\.\d+)?", text))


def build_draft(kind: str, loan_reference: str, results: Iterable, evidence_refs: Optional[dict] = None) -> Draft:
    if kind not in KINDS:
        raise DraftError(f"unknown draft kind {kind!r}")
    results = list(results)
    if not results:
        raise DraftError("a draft needs at least one rule result; nothing to describe")
    evidence_refs = evidence_refs or {}
    masked = _keep_last(loan_reference)
    lines, cites, refs = [], [], []
    for r in results:
        if kind == "BORROWER_NOTICE" and r.status in ("VIOLATION", "VERIFY", "OBSERVATION"):
            # Nothing still open is put to a borrower as a finding; it is described as under review only.
            line = f"{r.rule_id}: this item is under review."
        else:
            line = f"{r.rule_id} ({r.clause}): {r.status}. {r.explanation}"
        lines.append(line)
        cites.append(r.rule_id)
        if r.rule_id in evidence_refs:
            refs.append(evidence_refs[r.rule_id])
    header = {"FINDING_SUMMARY": "Finding summary", "REVIEWER_NOTE": "Reviewer note",
              "BORROWER_NOTICE": "Notice (draft for human review)"}[kind]
    text = "\n".join([f"{header} for loan {masked}", *lines, "", DISCLAIMER])
    draft = Draft(kind=kind, loan_reference=masked, text=text, cites=tuple(sorted(set(cites))),
                  evidence_refs=tuple(sorted(set(refs))))
    _check_no_invented_numbers(draft, results, evidence_refs)
    return draft


def _check_no_invented_numbers(draft: Draft, results, evidence_refs) -> None:
    allowed = set()
    for r in results:
        allowed |= _numbers(r.explanation)
        allowed |= _numbers(r.clause)          # e.g. "para 4" comes from the rule clause
        allowed |= _numbers(r.rule_id)
        allowed |= _numbers(r.rule_version or "")
    allowed |= _numbers(draft.loan_reference)
    allowed |= _numbers(" ".join(evidence_refs.values()))
    allowed |= _numbers(" ".join(r.rule_id for r in results))
    allowed |= _numbers(DISCLAIMER)
    allowed |= {"1", "0"}
    extra = _numbers(draft.text) - allowed
    if extra:
        raise DraftError(f"draft contains numbers not found in the sources: {sorted(extra)}")


class ApprovalLog:
    def __init__(self, path: Path = DEFAULT_LOG):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _append(self, record: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")

    def approve(self, draft: Draft, approver: str, roles: Iterable[str], rationale: str) -> dict:
        if not (approver or "").strip():
            raise DraftError("a named approver is required")
        if not set(roles) & APPROVER_ROLES:
            raise DraftError("approver does not hold a drafting approver role")
        if len((rationale or "").strip()) < 10:
            raise DraftError("approval needs a rationale of at least 10 characters")
        rec = {"event": "DRAFT_APPROVED", "kind": draft.kind, "loan": draft.loan_reference,
               "sha256": draft.sha256, "approver": approver.strip(), "rationale": rationale.strip(), "at": _now()}
        self._append(rec)
        return rec

    def is_approved(self, draft: Draft) -> bool:
        if not self.path.exists():
            return False
        for line in self.path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec.get("event") == "DRAFT_APPROVED" and rec.get("sha256") == draft.sha256:
                return True
        return False


def export(draft: Draft, log: ApprovalLog) -> str:
    """Returns the text only if this exact text was approved by a named person."""
    if draft.status != "DRAFT" or not log.is_approved(draft):
        raise PermissionError("draft is not approved for this exact text; export is blocked")
    return draft.text
