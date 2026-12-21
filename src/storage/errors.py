class StorageError(Exception):
    """Base storage exception."""


class StorageNotFoundError(StorageError):
    """Object key does not exist."""


class StorageAccessError(StorageError):
    """Access denied or key rejected."""


class StorageUnavailableError(StorageError):
    """Storage service is temporarily unavailable."""


class StorageIntegrityError(StorageError):
    """Object integrity verification failed."""
