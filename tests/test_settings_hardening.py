import pytest
from pydantic import ValidationError
from config.settings import Settings


def test_app_env_alias_is_respected(monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    settings = Settings(_env_file=None, APP_ENV="production", auth_mode="keycloak",
        keycloak_issuer="https://idp.example/realm",
        keycloak_audience="api", keycloak_jwks_url="https://idp.example/certs",
        database_url="postgresql+psycopg://user:pass@localhost/db",
        secret_key="s" * 48, cors_allowed_origins=["https://portal.example"])
    assert settings.environment == "production"


def test_production_rejects_legacy_auth():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production",
            DATABASE_URL="postgresql+psycopg://user:pass@localhost/db",
            SECRET_KEY="s" * 48, CORS_ALLOWED_ORIGINS=["https://portal.example"])


def test_production_requires_keycloak_configuration():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production", AUTH_MODE="keycloak",
            DATABASE_URL="postgresql+psycopg://user:pass@localhost/db",
            SECRET_KEY="s" * 48, CORS_ALLOWED_ORIGINS=["https://portal.example"])


def test_production_rejects_sqlite():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production", AUTH_MODE="keycloak",
            KEYCLOAK_ISSUER="https://idp.example/realm", KEYCLOAK_AUDIENCE="api",
            KEYCLOAK_JWKS_URL="https://idp.example/certs",
            DATABASE_URL="sqlite:///./prod.db", SECRET_KEY="s" * 48,
            CORS_ALLOWED_ORIGINS=["https://portal.example"])
