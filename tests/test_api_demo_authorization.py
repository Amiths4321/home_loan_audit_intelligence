"""API authorisation tests for demo users (negative and positive). Synthetic demo accounts only.

Runs the real FastAPI app in development legacy-token mode. Requires demo users created by
scripts/create_demo_users.py. Does not write case data: decisions are sent for an id that
does not exist, so a refusal is decided before any change is made.
"""
import os

import pytest
from fastapi.testclient import TestClient

from src.security import demo_auth


@pytest.fixture(scope="module")
def client(monkeypatch_module):
    monkeypatch_module.setenv("AUTH_MODE", "legacy")
    monkeypatch_module.setenv("ENVIRONMENT", "development")
    monkeypatch_module.setenv("APP_ENV", "development")
    from config.settings import get_settings
    get_settings.cache_clear()
    from src.api.main import app
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def monkeypatch_module():
    from _pytest.monkeypatch import MonkeyPatch
    mp = MonkeyPatch()
    yield mp
    mp.undo()


def _password(username):
    """Read the demo password from the local credentials sheet (never printed)."""
    sheet = demo_auth.DEFAULT_STORE.parents[1] / "docs" / "demo" / "DEMO_CREDENTIALS.md"
    if not sheet.exists():
        pytest.skip("demo credentials sheet not found; run scripts/create_demo_users.py")
    for line in sheet.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {username} |"):
            return line.split("|")[2].strip()
    pytest.skip(f"no demo password for {username}")


def _token(client, username):
    r = client.post("/api/v1/auth/demo-login", json={"username": username, "password": _password(username)})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_protected_route_without_token_is_refused(client):
    assert client.get("/api/v1/me").status_code == 401


def test_protected_route_with_invalid_token_is_refused(client):
    r = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_wrong_password_is_refused(client):
    r = client.post("/api/v1/auth/demo-login", json={"username": "demo_maker", "password": "wrong-password"})
    assert r.status_code == 401


def test_viewer_gets_read_only_api_access(client):
    r = client.post("/api/v1/auth/demo-login", json={"username": "demo_viewer", "password": _password("demo_viewer")})
    assert r.status_code == 200
    assert r.json()["role"] == "VIEWER"


def test_maker_identity_maps_to_branch_maker(client):
    token = _token(client, "demo_maker")
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["role"] == "BRANCH_MAKER"


def test_maker_cannot_make_a_checker_decision(client):
    token = _token(client, "demo_maker")
    r = client.post("/api/v1/findings/does-not-exist/review",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"decision": "CLOSE", "remarks": "test"})
    # Permission refusal (403), decided before any finding is looked up.
    assert r.status_code == 403, r.text


def test_checker_identity_maps_to_audit_checker(client):
    token = _token(client, "demo_checker")
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["role"] == "AUDIT_CHECKER"


def test_demo_login_not_available_in_production(client, monkeypatch):
    # Production settings require Keycloak, so the production check is made with that mode.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_MODE", "keycloak")
    from config.settings import get_settings
    get_settings.cache_clear()
    try:
        r = client.post("/api/v1/auth/demo-login", json={"username": "demo_admin", "password": "x"})
        assert r.status_code == 404
    finally:
        monkeypatch.setenv("ENVIRONMENT", "development")
        monkeypatch.setenv("AUTH_MODE", "legacy")
        get_settings.cache_clear()


def test_checker_passes_permission_check_on_review_route(client):
    token = _token(client, "demo_checker")
    r = client.post("/api/v1/findings/does-not-exist/review",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"decision": "CLOSE", "remarks": "test"})
    # Permission passes; the finding does not exist, so 404 (not 403).
    assert r.status_code == 404, r.text
