"""Validated environment-driven configuration for HeronIDP."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_name: str = "HeronIDP Enterprise Audit Platform"

    environment: str = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "APP_ENV"),
    )

    # PostgreSQL only; no default so a missing DATABASE_URL fails loudly.
    database_url: str
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=10, ge=0, le=100)
    database_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    secret_key: SecretStr = SecretStr("dev-only-change-this-secret-before-deployment")

    token_issuer: str = "heronidp"
    access_token_minutes: int = Field(default=30, ge=5, le=240)

    # Authentication mode
    auth_mode: str = "legacy"

    # Keycloak configuration
    keycloak_client_id: str | None = None
    keycloak_client_secret: SecretStr | None = None
    keycloak_redirect_uri: str | None = None
    streamlit_return_url: str = "http://localhost:8503"
    keycloak_issuer: str | None = None
    keycloak_audience: str | None = None
    keycloak_jwks_url: str | None = None

    keycloak_role_claim: str = "heronidp_role"
    keycloak_org_level_claim: str = "org_level"
    keycloak_org_unit_claim: str = "org_unit_id"

    keycloak_clock_skew_seconds: int = Field(default=60, ge=0, le=300)
    keycloak_max_token_lifetime_seconds: int = Field(default=3600, ge=60, le=86400)

    # Document processing
    ocr_engine: str = "tesseract"
    llm_provider: str = "qwen"
    document_storage_path: Path = Path("./data/vault")
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    min_ocr_confidence: float = Field(default=0.85, ge=0, le=1)
    require_human_approval: bool = True

    cors_allowed_origins: list[str] = Field(default_factory=list)

    @field_validator("environment")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"development", "test", "staging", "production"}:
            raise ValueError(
                "ENVIRONMENT/APP_ENV must be development, test, staging or production"
            )
        return value

    @field_validator("database_url")
    @classmethod
    def require_postgresql(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("postgresql://", "postgresql+psycopg://")):
            raise ValueError(
                "DATABASE_URL must be a PostgreSQL URL "
                "(postgresql:// or postgresql+psycopg://)"
            )
        return value

    @field_validator("auth_mode")
    @classmethod
    def normalize_auth_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"legacy", "keycloak"}:
            raise ValueError("AUTH_MODE must be legacy or keycloak")
        return value

    @model_validator(mode="after")
    def enforce_configuration(self):
        if self.auth_mode == "keycloak":
            if (
                not self.keycloak_issuer
                or not self.keycloak_audience
                or not self.keycloak_jwks_url
            ):
                raise ValueError("Keycloak mode requires issuer, audience and JWKS URL")

        if self.environment == "production":
            secret = self.secret_key.get_secret_value()

            if (
                len(secret) < 32
                or secret.startswith("dev-only")
                or "CHANGE_ME" in secret
            ):
                raise ValueError(
                    "Production requires a unique SECRET_KEY of at least 32 characters"
                )

            if self.auth_mode != "keycloak":
                raise ValueError("Production requires AUTH_MODE=keycloak")

            for name in ("keycloak_issuer", "keycloak_jwks_url"):
                if not (getattr(self, name) or "").startswith("https://"):
                    raise ValueError(f"Production requires {name.upper()} over https")

            if not self.cors_allowed_origins:
                raise ValueError("Production requires explicit CORS_ALLOWED_ORIGINS")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
