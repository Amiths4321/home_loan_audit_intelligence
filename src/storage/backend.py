"""Compatibility facade used by the uploaded app.py and Celery worker.

The current app calls put_bytes/get_bytes/exists. These methods remain supported
while the provider-neutral stream interface is exposed underneath.
"""
from __future__ import annotations
import io
import os
from functools import lru_cache

from src.storage.base import StorageBackend
from src.storage.local import LocalStorageBackend


class DocumentStorage:
    def __init__(self, backend: StorageBackend):
        self.backend = backend

    def put(self, key: str, source, *, content_type=None):
        return self.backend.put(key, source, content_type=content_type)

    def get(self, key):
        return self.backend.get(key)

    def delete(self, key):
        return self.backend.delete(key)

    def exists(self, key):
        return self.backend.exists(key)

    def health_check(self):
        return self.backend.health_check()

    def put_bytes(self, key: str, data: bytes, *, content_type=None) -> str:
        self.backend.put(key, io.BytesIO(data), content_type=content_type)
        return key

    def get_bytes(self, key: str) -> bytes:
        with self.backend.get(key) as stream:
            return stream.read()

    def delete_bytes(self, key: str) -> None:
        self.backend.delete(key)


@lru_cache(maxsize=1)
def get_storage_backend() -> DocumentStorage:
    mode = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    if mode == "local":
        root = os.getenv("LOCAL_STORAGE_ROOT", "").strip()
        if not root:
            data_dir = os.getenv("HERON_DATA_DIR", "").strip()
            # Use a dedicated object root, separate from legacy case-file directory.
            root = str((__import__("pathlib").Path(data_dir) if data_dir else __import__("pathlib").Path.cwd()) / "heron_storage_objects")
        backend = LocalStorageBackend(root)
    else:
        raise ValueError(f"Unsupported STORAGE_BACKEND={mode!r}")
    return DocumentStorage(backend)


def reset_storage_backend_for_tests():
    get_storage_backend.cache_clear()
