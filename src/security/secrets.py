"""Secret lookup. Windows Credential Manager (via keyring) first, then the environment.

Values are never logged or returned in errors. The service name is fixed so a secret can be
stored once with `set_secret` and read by name at runtime.
"""
from __future__ import annotations

import os

SERVICE = "HeronIDP"


def get_secret(name: str, default: str | None = None) -> str | None:
    try:
        import keyring

        value = keyring.get_password(SERVICE, name)
    except Exception:  # no usable keyring backend: fall back to the environment
        value = None
    if value:
        return value
    env_value = os.environ.get(name)
    return env_value if env_value else default


def set_secret(name: str, value: str) -> None:
    if not name or not value:
        raise ValueError("name and value are required")
    import keyring

    keyring.set_password(SERVICE, name, value)
