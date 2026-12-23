"""Change one demo user's roles and record the change in the audit trail (DEMO ONLY).

    python scripts/change_demo_roles.py --user demo_maker --roles maker,checker --actor demo_admin

Updates data/demo_users.json and writes a ROLE_CHANGED audit event to the application
database. If the audit event cannot be written, the roles are NOT changed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.security import demo_auth  # noqa: E402


def change_roles(conn, *, store_path: Path, username: str, roles: list[str], actor: str) -> str:
    """Record the audit event first, then update the store. Returns the audit event id."""
    from src.security.security_events import record_role_change

    users = demo_auth.load_users(store_path)
    if username not in users:
        raise ValueError("Unknown demo user.")
    demo_auth.validate_roles(roles)
    old = list(users[username].get("roles", []))
    event_id = record_role_change(conn, actor=actor, target=username, old_roles=old, new_roles=roles)
    conn.commit()  # the audit event is written before the store changes
    records = []
    for record in json.loads(store_path.read_text(encoding="utf-8"))["users"]:
        if record["username"] == username:
            record = {**record, "roles": list(roles)}
        records.append(record)
    demo_auth.save_users(records, store_path)
    return event_id


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True)
    ap.add_argument("--roles", required=True, help="comma-separated demo roles")
    ap.add_argument("--actor", required=True)
    args = ap.parse_args()
    import psycopg
    from config.settings import get_settings

    url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    with psycopg.connect(url) as conn:
        event_id = change_roles(conn, store_path=demo_auth.DEFAULT_STORE, username=args.user,
                                roles=roles, actor=args.actor)
    print(f"Roles for {args.user} set to {', '.join(roles)}. Audit event {event_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
