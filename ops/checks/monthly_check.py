"""Privacy-safe monthly checks; run only in the intended environment."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from src.storage.backend import get_storage_backend


root = Path(os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parents[2])).resolve()

# Alembic current is read-only, but it connects to the configured database.
proc = subprocess.run(
    [sys.executable, "-m", "alembic", "current"],
    cwd=root,
    capture_output=True,
    text=True,
)
heads = [line.strip() for line in proc.stdout.splitlines() if "(head)" in line]
print(f"[MONTHLY] alembic_exit={proc.returncode} current_head_count={len(heads)}")

backup_root = root / "backups"
backup_files = (
    [path for path in backup_root.rglob("*") if path.is_file()]
    if backup_root.exists()
    else []
)
backup_bytes = sum(path.stat().st_size for path in backup_files)
encrypted_suffixes = {".gpg", ".enc", ".aesgcm"}
encrypted_count = sum(path.suffix.lower() in encrypted_suffixes for path in backup_files)
print(
    f"[MONTHLY] backup_file_count={len(backup_files)} backup_bytes={backup_bytes} "
    f"encrypted_backup_count={encrypted_count}"
)

storage = get_storage_backend()
backend = storage.backend
storage_healthy = storage.health_check()
storage_root = getattr(backend, "root", Path(tempfile.gettempdir()))
usage = shutil.disk_usage(storage_root)
free_gb = round(usage.free / (1024**3), 2)
total_gb = round(usage.total / (1024**3), 2)
print(
    f"[MONTHLY] backend={type(backend).__name__} healthy={storage_healthy} "
    f"local_spool_free_gb={free_gb} local_spool_total_gb={total_gb}"
)

if proc.returncode != 0 or len(heads) != 1 or not storage_healthy:
    sys.exit(1)
