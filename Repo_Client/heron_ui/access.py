"""Developer Console permission. Roles must come from the verified Keycloak identity."""
import os


def developer_role() -> str:
    return os.getenv("HERON_DEVELOPER_ROLE", "HERON_DEVELOPER").strip()


def can_use_developer_ui(roles) -> bool:
    # Fail closed: a missing or oddly shaped value grants nothing.
    if not isinstance(roles, (list, tuple, set, frozenset)):
        return False
    required = developer_role()
    return bool(required) and required in roles


def new_ui_enabled() -> bool:
    return os.getenv("HERON_NEW_UI", "0").strip() == "1"
