"""Structured security/audit event logging.

Production deployments should ship these events to the bank's central,
access-controlled log platform with retention and tamper-evidence controls.
"""
import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("heronidp.security")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False

SENSITIVE_KEYS = {"password", "secret", "token", "authorization", "api_key", "access_token"}


def _redact(value: Any, key: str = "") -> Any:
    if key.lower() in SENSITIVE_KEYS:
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): _redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def log_security_event(
    event_type: str,
    *,
    actor_id: str = "SYSTEM",
    outcome: str = "SUCCESS",
    resource_type: str | None = None,
    resource_id: str | None = None,
    correlation_id: str | None = None,
    details: dict | None = None,
) -> None:
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "actor_id": actor_id,
        "outcome": outcome,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "correlation_id": correlation_id,
        "details": _redact(details or {}),
    }
    logger.info(json.dumps(event, separators=(",", ":"), sort_keys=True))
