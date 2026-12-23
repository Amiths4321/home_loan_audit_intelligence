"""Local demo authentication (DEMO ONLY, not enterprise production authentication).

- Users live in a JSON file with salted PBKDF2-SHA256 password hashes. No plain-text
  passwords are stored or logged.
- Roles: admin, auditor, maker, checker, viewer.
- Keycloak is not used by this path.
- Demo users and their initial passwords are created by scripts/create_demo_users.py.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path
from typing import Any, Optional

ROLES = ("admin", "auditor", "maker", "checker", "viewer")
ITERATIONS = 200_000
DEFAULT_STORE = Path(__file__).resolve().parents[2] / "data" / "demo_users.json"


def hash_password(password: str, salt: Optional[bytes] = None) -> dict[str, Any]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return {"alg": "pbkdf2_sha256", "iterations": ITERATIONS,
            "salt": salt.hex(), "hash": digest.hex()}


def verify_password(password: str, record: dict[str, Any]) -> bool:
    if record.get("alg") != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(record["salt"]), int(record["iterations"]))
    return hmac.compare_digest(digest.hex(), record["hash"])


def load_users(path: Path = DEFAULT_STORE) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {u["username"]: u for u in data.get("users", [])}


def save_users(users: list[dict[str, Any]], path: Path = DEFAULT_STORE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"demo_only": True, "users": users}, indent=2), encoding="utf-8")


def authenticate(username: str, password: str, path: Path = DEFAULT_STORE) -> Optional[dict[str, Any]]:
    """Return the public user record (no password data) when the credentials are valid."""
    username = (username or "").strip().lower()
    record = load_users(path).get(username)
    if not record or record.get("disabled"):
        # Hash anyway so unknown users take similar time to known ones.
        hash_password(password or "x")
        return None
    if not verify_password(password or "", record["password"]):
        return None
    return {
        "username": record["username"],
        "display_name": record.get("display_name", record["username"]),
        "roles": list(record.get("roles", [])),
        "auth_mode": "DEMO (local, not enterprise authentication)",
    }


def validate_roles(roles: list[str]) -> list[str]:
    bad = [r for r in roles if r not in ROLES]
    if bad:
        raise ValueError(f"Unknown demo role(s): {bad}")
    return roles
