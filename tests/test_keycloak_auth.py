import time
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from config.settings import Settings
from src.security.rbac import OrgLevel, UserRole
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
def rsa_pair():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


@pytest.fixture
def keycloak_settings(monkeypatch, rsa_pair):
    private, public = rsa_pair
    settings = Settings(
        environment="test", auth_mode="keycloak",
        keycloak_issuer="https://sso.example.test/realms/heronidp",
        keycloak_audience="heronidp-api",
        keycloak_jwks_url="https://sso.example.test/certs",
        secret_key="x" * 40,
    )
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwks(public))
    return settings, private


def token(private, settings, **overrides):
    now = int(time.time())
    claims = {
    "iss": settings.keycloak_issuer,
    "aud": settings.keycloak_audience,
    "sub": "test-user",
    "iat": now,
    "exp": now + 900,

    "role": UserRole.BRANCH_MAKER.value,
    "org_level": OrgLevel.BRANCH.value,
    "org_unit_id": "BR-001",
}

    claims.update(overrides)
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": "test-key"})


def test_valid_keycloak_token_maps_principal(keycloak_settings):
    settings, private = keycloak_settings
    principal = auth.decode_keycloak_access_token(token(private, settings))
    assert principal.user_id == "test-user"
    assert principal.role == UserRole.BRANCH_MAKER
    assert principal.org_unit_id == "BR-001"


@pytest.mark.parametrize("claim,value", [
    ("iss", "https://wrong.example/"),
    ("aud", "wrong-audience"),
])
def test_wrong_issuer_or_audience_rejected(keycloak_settings, claim, value):
    settings, private = keycloak_settings
    with pytest.raises(ValueError):
        auth.decode_keycloak_access_token(token(private, settings, **{claim: value}))


def test_expired_token_rejected(keycloak_settings):
    settings, private = keycloak_settings
    with pytest.raises(ValueError):
        auth.decode_keycloak_access_token(token(private, settings, exp=int(time.time()) - 10))


def test_invalid_role_rejected(keycloak_settings):
    settings, private = keycloak_settings
    with pytest.raises(ValueError):
        auth.decode_keycloak_access_token(
            token(private, settings, role="SUPERUSER")
        )


def test_invalid_role_org_combination_rejected(keycloak_settings):
    settings, private = keycloak_settings
    with pytest.raises(ValueError):
        auth.decode_keycloak_access_token(
            token(
                private,
                settings,
                role=UserRole.BRANCH_MAKER.value,
                org_level="HEAD_OFFICE",
            )
        )

def test_token_with_modified_signature_rejected(keycloak_settings):
    settings, private = keycloak_settings
    signed = token(private, settings)
    pieces = signed.split(".")
    pieces[2] = ("A" if pieces[2][0] != "A" else "B") + pieces[2][1:]
    with pytest.raises(ValueError):
        auth.decode_keycloak_access_token(".".join(pieces))


def test_legacy_token_issuer_disabled_in_keycloak_mode(keycloak_settings):
    settings, private = keycloak_settings
    principal = auth.Principal("u", UserRole.BRANCH_MAKER, OrgLevel.BRANCH, "B1")
    with pytest.raises(RuntimeError):
        auth.create_access_token(principal)

def test_valid_keycloak_developer_claim_maps_to_global_principal(keycloak_settings):
    settings, private = keycloak_settings
    principal = auth.decode_keycloak_access_token(token(
        private, settings,
        role=UserRole.HERON_DEVELOPER.value,
        org_level=OrgLevel.HEAD_OFFICE.value,
        org_unit_id="HERON_GLOBAL",
    ))
    assert principal.role == UserRole.HERON_DEVELOPER
    assert principal.org_level == OrgLevel.HEAD_OFFICE
    assert principal.org_unit_id == "HERON_GLOBAL"

