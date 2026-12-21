from __future__ import annotations
import hashlib
import os
import tempfile
from pathlib import Path
from typing import BinaryIO

from src.storage.base import StorageBackend, StoredObject
from src.storage.errors import StorageAccessError, StorageNotFoundError, StorageUnavailableError
from src.storage.keys import validate_key


class LocalStorageBackend(StorageBackend):
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        clean = validate_key(key)
        path = (self.root / Path(*clean.split("/"))).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise StorageAccessError("Storage key escapes storage root") from exc
        return path

    def put(self, key: str, source: BinaryIO, *, content_type: str | None = None) -> StoredObject:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest, size = hashlib.sha256(), 0
        fd, temp_name = tempfile.mkstemp(prefix=".heron-upload-", dir=str(target.parent))
        try:
            with os.fdopen(fd, "wb") as dst:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    if not isinstance(chunk, bytes):
                        raise TypeError("source must yield bytes")
                    dst.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(temp_name, target)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
        return StoredObject(key, size, digest.hexdigest(), content_type)

    def get(self, key: str) -> BinaryIO:
        try:
            return self._path(key).open("rb")
        except FileNotFoundError as exc:
            raise StorageNotFoundError(key) from exc
        except PermissionError as exc:
            raise StorageAccessError("Local storage read permission denied") from exc
        except OSError as exc:
            raise StorageUnavailableError("Local storage read failed") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except PermissionError as exc:
            raise StorageAccessError("Local storage delete permission denied") from exc
        except OSError as exc:
            raise StorageUnavailableError("Local storage delete failed") from exc

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def health_check(self) -> bool:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            return self.root.is_dir() and os.access(self.root, os.R_OK | os.W_OK)
        except OSError:
            return False
