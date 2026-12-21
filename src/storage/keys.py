from pathlib import PurePosixPath


def validate_key(key: str) -> str:
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Storage key must be non-empty")
    if key.startswith("/") or "\\" in key or "\x00" in key:
        raise ValueError("Invalid storage key")
    path = PurePosixPath(key)
    if any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("Invalid storage key")
    return str(path)
