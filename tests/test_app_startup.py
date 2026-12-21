import logging

import pytest

logging.disable(logging.CRITICAL)

import app_v3_themed as app  # noqa: E402  (import under the real test settings)


def test_streamlit_app_starts_and_requires_login():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file("../app_v3_themed.py", default_timeout=60).run()
    assert not at.exception
    assert [t.value for t in at.title] == ["HERONIDP SECURE LOGIN"]


@pytest.fixture
def prod_settings(monkeypatch):
    import config.settings as cs

    s = cs.Settings(
        _env_file=None, ENVIRONMENT="production", AUTH_MODE="keycloak",
        KEYCLOAK_ISSUER="https://idp.example/realms/h", KEYCLOAK_AUDIENCE="api",
        KEYCLOAK_JWKS_URL="https://idp.example/certs",
        DATABASE_URL="postgresql+psycopg://u:p@db/heron", SECRET_KEY="s" * 48,
        CORS_ALLOWED_ORIGINS=["https://portal.example"],
    )
    monkeypatch.setattr(cs, "get_settings", lambda: s)


@pytest.mark.parametrize("flag", ["DEV_MODE", "DEMO_ALLOW_ALL_CASES"])
def test_bypass_flags_block_production_startup(prod_settings, monkeypatch, flag):
    monkeypatch.setattr(app, flag, True)
    errors = app.production_config_errors()
    assert errors, f"{flag} must be rejected in production"
