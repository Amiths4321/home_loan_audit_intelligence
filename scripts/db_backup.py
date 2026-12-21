"""Timestamped PostgreSQL backup with retention.

    python scripts/db_backup.py [--dir DIR] [--keep N]

Uses DATABASE_URL (environment or .env). Dumps are pg_dump custom format and are
verified with pg_restore --list. Store DIR on encrypted, separate storage:
dumps contain borrower data. Schedule it (cron / Task Scheduler / a compose job)
and run scripts/db_restore_check.py regularly.
"""

import argparse
import hashlib
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import heron_hardening as hh  # noqa: E402


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        from config.settings import get_settings

        url = get_settings().database_url
    return url


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.environ.get("HERON_BACKUP_DIR", "backups/db"))
    ap.add_argument("--keep", type=int, default=14, help="dumps to retain")
    args = ap.parse_args()

    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = out / f"heronidp_{stamp}.dump"
    hh.backup(database_url(), str(dest))
    print(f"backup ok: {dest} ({dest.stat().st_size} bytes)")

    # Optional at-rest encryption: HERON_BACKUP_KEY is a Fernet key (kept apart from
    # the backups). The restore drill ran on the plaintext dump above; the
    # plaintext is removed once the encrypted copy is written and re-read.
    key = os.environ.get("HERON_BACKUP_KEY", "").strip()
    final = dest
    if key:
        from cryptography.fernet import Fernet

        f = Fernet(key.encode("ascii"))
        final = dest.with_suffix(".dump.enc")
        final.write_bytes(f.encrypt(dest.read_bytes()))
        if f.decrypt(final.read_bytes()) != dest.read_bytes():
            final.unlink()
            raise SystemExit("encrypted backup failed verification; plaintext kept")
        dest.unlink()
        print(f"encrypted: {final.name}")
    digest = hashlib.sha256(final.read_bytes()).hexdigest()
    (out / (final.name + ".sha256")).write_text(f"{digest}  {final.name}\n")

    kept = sorted(p for p in out.glob("heronidp_*") if p.suffix in {".dump", ".enc"})
    for old in kept[: -max(args.keep, 1)]:
        old.unlink()
        old.with_name(old.name + ".sha256").unlink(missing_ok=True)
        print(f"pruned: {old.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
