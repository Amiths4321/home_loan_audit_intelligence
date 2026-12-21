
import time
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from config.settings import Settings
import src.security.auth as auth


class FakeSigningKey:
    def __init__(self, key):
        self.key = key


class FakeJwks:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return FakeSigningKey(self.key)


@pytest.fixture
def keycloak_test_identity(monkeypatch):
    private = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    settings = Settings(
        environment="production",
        auth_mode="keycloak",
        keycloak_issuer="https://sso.example.test/realms/heronidp",
        keycloak_audience="heronidp-api",
        keycloak_jwks_url="https://sso.example.test/certs",
        secret_key="x" * 40,
    )

    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(
        auth,
        "_jwks_client",
        lambda url: FakeJwks(private.public_key()),
    )

    def make_token(role, org_level, org_unit_id):
        now = int(time.time())
        return jwt.encode(
            {
                "iss": settings.keycloak_issuer,
                "aud": settings.keycloak_audience,
                "sub": "test-user",
                "iat": now,
                "exp": now + 1800,
                "role": role,
                "org_level": org_level,
                "org_unit_id": org_unit_id,
            },
            private,
            algorithm="RS256",
        )

    return make_token
