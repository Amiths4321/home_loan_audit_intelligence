from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import BinaryIO


@dataclass(frozen=True)
class StoredObject:
    key: str
    size_bytes: int
    sha256: str
    content_type: str | None = None


class StorageBackend(ABC):
    @abstractmethod
    def put(self, key: str, source: BinaryIO, *, content_type: str | None = None) -> StoredObject:
        """Store a binary stream and return measured metadata."""
        raise NotImplementedError

    @abstractmethod
    def get(self, key: str) -> BinaryIO:
        """Return a readable stream. Caller must close it."""
        raise NotImplementedError

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete object; deletion should be idempotent."""
        raise NotImplementedError

    @abstractmethod
    def exists(self, key: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def health_check(self) -> bool:
        raise NotImplementedError
