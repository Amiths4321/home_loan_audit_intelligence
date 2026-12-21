"""Append-only, hash-chained audit trail (tamper-evident, not tamper-proof).

Moved from the archived agent layer (archive/agents). Used for an optional, file-backed trail.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from src.security.redaction import sanitize_fields

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class AuditTrail:
    def __init__(self, path: str | Path | None = None):
        self._lock = threading.Lock()
        self._entries: list[dict] = []
        self._path = Path(path) if path else None
        if self._path and self._path.exists():
            for line in self._path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._entries.append(json.loads(line))

    def append(self, event_type: str, *, actor_id: str = "SYSTEM", outcome: str = "SUCCESS",
               agent: str = "", action: str = "", correlation_id: str = "", details: dict | None = None) -> dict:
        with self._lock:
            prev = self._entries[-1]["hash"] if self._entries else GENESIS
            entry = {
                "seq": len(self._entries) + 1,
                "ts": datetime.now(timezone.utc).isoformat(),
                "event_type": event_type, "actor_id": actor_id, "outcome": outcome,
                "agent": agent, "action": action, "correlation_id": correlation_id,
                "details": sanitize_fields(details or {}), "prev_hash": prev,
            }
            entry["hash"] = _digest(entry)
            self._entries.append(entry)
            if self._path:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, sort_keys=True) + "\n")
            return dict(entry)

    def entries(self) -> list[dict]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def verify(self) -> tuple[bool, int | None]:
        """Return (ok, first_bad_seq)."""
        prev = GENESIS
        for e in self.entries():
            if e["prev_hash"] != prev or e["hash"] != _digest(e):
                return False, e["seq"]
            prev = e["hash"]
        return True, None
