"""Create the local DEMO user store with one user per role.

DEMO ONLY. Writes data/demo_users.json (hashed passwords only) and a credentials
sheet at docs/demo/DEMO_CREDENTIALS.md. Run again with --reset to regenerate
passwords; old passwords then stop working.

    python scripts/create_demo_users.py [--reset]
"""
from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.security import demo_auth  # noqa: E402

USERS = [
    ("demo_admin", "Demo Administrator", ["admin"]),
    ("demo_auditor", "Demo Auditor", ["auditor"]),
    ("demo_maker", "Demo Maker", ["maker"]),
    ("demo_checker", "Demo Checker", ["checker"]),
    ("demo_viewer", "Demo Viewer", ["viewer"]),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="regenerate all demo passwords")
    args = ap.parse_args()
    store = demo_auth.DEFAULT_STORE
    if store.exists() and not args.reset:
        print(f"Demo user store already exists: {store}. Use --reset to regenerate.")
        return 0
    records, sheet = [], []
    for username, display, roles in USERS:
        demo_auth.validate_roles(roles)
        password = secrets.token_urlsafe(12)
        records.append({"username": username, "display_name": display, "roles": roles,
                        "password": demo_auth.hash_password(password)})
        sheet.append((username, password, ", ".join(roles)))
    demo_auth.save_users(records, store)
    out = ROOT / "docs" / "demo" / "DEMO_CREDENTIALS.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Demo credentials (DEMO ONLY)", "",
             "Local demo authentication. Not enterprise production authentication. Do not reuse.", "",
             "| Username | Password | Roles |", "|---|---|---|"]
    lines += [f"| {u} | {p} | {r} |" for u, p, r in sheet]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(records)} demo users to {store}")
    print(f"Credentials sheet: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
