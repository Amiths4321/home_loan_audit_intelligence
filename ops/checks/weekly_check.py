"""Privacy-safe weekly storage and backup inventory."""
import os
from pathlib import Path
import shutil
import tempfile

from src.storage.backend import get_storage_backend


PROJECT_ROOT = Path(
    os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parents[2])
).resolve()
BACKUP_ROOT = PROJECT_ROOT / "backups"

storage = get_storage_backend()
backend = storage.backend
healthy = storage.health_check()
local_root = getattr(backend, "root", None)
if local_root is not None:
    files = [path for path in Path(local_root).rglob("*") if path.is_file()]
    object_count = len(files)
    object_bytes = sum(path.stat().st_size for path in files)
    disk_path = Path(local_root)
else:
    object_count = "not_available"
    object_bytes = "not_available"
    disk_path = Path(tempfile.gettempdir())

usage = shutil.disk_usage(disk_path)
free_gb = round(usage.free / (1024**3), 2)
print(
    f"[WEEKLY] backend={type(backend).__name__} healthy={healthy} "
    f"local_object_count={object_count} local_object_bytes={object_bytes} "
    f"local_spool_free_gb={free_gb}"
)

backup_files = (
    [path for path in BACKUP_ROOT.rglob("*") if path.is_file()]
    if BACKUP_ROOT.exists()
    else []
)
backup_bytes = sum(path.stat().st_size for path in backup_files)
encrypted_suffixes = {".gpg", ".enc", ".aesgcm"}
encrypted_count = sum(path.suffix.lower() in encrypted_suffixes for path in backup_files)
print(
    f"[WEEKLY] backup_file_count={len(backup_files)} backup_bytes={backup_bytes} "
    f"encrypted_backup_count={encrypted_count}"
)
