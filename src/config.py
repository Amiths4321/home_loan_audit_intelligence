# src/config.py
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "HeronIDP Enterprise Audit Platform"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    auth_mode: Literal["keycloak", "local"] = "keycloak"

    database_url: str
    secret_key: SecretStr

    token_issuer: str = "heronidp"
    access_token_minutes: int = 30

    keycloak_issuer: str | None = None
    keycloak_audience: str | None = None
    keycloak_jwks_url: str | None = None
    keycloak_role_claim: str = "heronidp_role"
    keycloak_org_level_claim: str = "org_level"
    keycloak_org_unit_claim: str = "org_unit_id"
    keycloak_clock_skew_seconds: int = 60
    keycloak_max_token_lifetime_seconds: int = 3600

    document_storage_path: str = "./data/vault"
    max_upload_bytes: int = 20_971_520
    min_ocr_confidence: float = 0.85
    require_human_approval: bool = True

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 32 or secret.startswith("REPLACE_"):
            raise ValueError("SECRET_KEY must be a real secret of at least 32 characters")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
