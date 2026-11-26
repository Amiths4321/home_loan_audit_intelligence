"""Bearer authentication: Keycloak OIDC/JWKS for production, legacy HMAC for local use.

Keycloak must issue signed access tokens containing the configured HeronIDP
role/org claims. This module validates signature, issuer, audience and time claims.
"""
import base64
import hashlib
import hmac
import json
import re
import time
from functools import lru_cache
import logging

logger = logging.getLogger(__name__)

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from config.settings import get_settings
from src.security.rbac import OrgLevel, Principal, UserRole

bearer_scheme = HTTPBearer(auto_error=False)
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or not _B64URL_RE.fullmatch(value):
        raise ValueError("Invalid Base64URL value")
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if _b64encode(decoded) != value:
        raise ValueError("Non-canonical Base64URL value")
    return decoded


def create_access_token(principal: Principal, *, expires_in_seconds: int = 1800) -> str:
    """Legacy development/test token issuer. Disabled in Keycloak mode."""
    settings = get_settings()
    if settings.auth_mode == "keycloak" or settings.environment == "production":
        raise RuntimeError("Local HMAC token issuance is disabled outside development/test")
    if not 1 <= expires_in_seconds <= settings.access_token_minutes * 60:
        raise ValueError("Token lifetime exceeds configured local maximum")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": settings.token_issuer, "sub": principal.user_id,
        "role": principal.role.value, "org_level": principal.org_level.value,
        "org_unit_id": principal.org_unit_id, "iat": now, "exp": now + expires_in_seconds,
    }
    signing_input = f"{_b64encode(json.dumps(header, separators=(',', ':')).encode())}.{_b64encode(json.dumps(payload, separators=(',', ':')).encode())}"
    signature = hmac.new(
        settings.secret_key.get_secret_value().encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64encode(signature)}"


def decode_legacy_access_token(token: str) -> Principal:
    settings = get_settings()
    try:
        if not isinstance(token, str):
            raise ValueError("Invalid token type")
        header_b64, payload_b64, signature_b64 = token.split(".")
        signing_input = f"{header_b64}.{payload_b64}"
        expected = hmac.new(
            settings.secret_key.get_secret_value().encode(), signing_input.encode(), hashlib.sha256
        ).digest()
        supplied = _b64decode(signature_b64)
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("Invalid signature")
        header = json.loads(_b64decode(header_b64))
        payload = json.loads(_b64decode(payload_b64))
        now = int(time.time())
        if header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise ValueError("Unsupported token header")
        if payload.get("iss") != settings.token_issuer:
            raise ValueError("Invalid issuer")
        if not isinstance(payload.get("exp"), int) or payload["exp"] <= now:
            raise ValueError("Expired token")
        if not isinstance(payload.get("iat"), int) or payload["iat"] > now + 60:
            raise ValueError("Invalid issued-at claim")
        if payload["exp"] - payload["iat"] > settings.access_token_minutes * 60:
            raise ValueError("Token lifetime exceeds configured maximum")
        return Principal(
            user_id=str(payload["sub"]), role=UserRole(payload["role"]),
            org_level=OrgLevel(payload["org_level"]), org_unit_id=str(payload["org_unit_id"]),
        )
    except Exception as exc:
        raise ValueError("Invalid bearer token") from exc


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=300, timeout=5)


def decode_keycloak_access_token(token: str) -> Principal:
    settings = get_settings()

    if not settings.keycloak_issuer or not settings.keycloak_audience or not settings.keycloak_jwks_url:
        raise ValueError("Keycloak authentication is not configured")

    try:
        # Keep your existing token validation code here
        signing_key = _jwks_client(
            settings.keycloak_jwks_url
        ).get_signing_key_from_jwt(token)

        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=settings.keycloak_issuer,
            audience=settings.keycloak_audience,
            leeway=settings.keycloak_clock_skew_seconds,
        )

        # Keep the rest of your existing claim validation
        # and Principal construction here.

    except Exception as exc:
        print(
            f"KEYCLOAK TOKEN ERROR: {type(exc).__name__}: {exc}",
            flush=True,
        )
        logger.exception("Keycloak access token validation failed")
        raise ValueError("Invalid Keycloak access token") from exc



def decode_keycloak_access_token(token: str) -> Principal:
    settings = get_settings()

    if (
        not settings.keycloak_issuer
        or not settings.keycloak_audience
        or not settings.keycloak_jwks_url
    ):
        raise ValueError("Keycloak authentication is not configured")

    try:
        signing_key = _jwks_client(
            settings.keycloak_jwks_url
        ).get_signing_key_from_jwt(token)

        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=settings.keycloak_issuer,
            audience=settings.keycloak_audience,
            leeway=settings.keycloak_clock_skew_seconds,
            options={
                "require": ["iss", "sub", "aud", "exp", "iat"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_iss": True,
                "verify_aud": True,
            },
        )

        now = int(time.time())
        issued_at = int(claims["iat"])
        expires_at = int(claims["exp"])

        if issued_at > now + settings.keycloak_clock_skew_seconds:
            raise ValueError("Token issued in the future")

        if (
            expires_at <= issued_at
            or expires_at - issued_at
            > settings.keycloak_max_token_lifetime_seconds
        ):
            raise ValueError("Token lifetime is invalid or exceeds policy")

        role_value = claims[settings.keycloak_role_claim]
        org_level_value = claims[settings.keycloak_org_level_claim]
        org_unit_id = claims[settings.keycloak_org_unit_claim]

        if not all(
            isinstance(value, str) and value.strip()
            for value in (
                claims["sub"],
                role_value,
                org_level_value,
                org_unit_id,
            )
        ):
            raise ValueError("Required identity claims are invalid")

        return Principal(
            user_id=claims["sub"],
            role=UserRole(role_value),
            org_level=OrgLevel(org_level_value),
            org_unit_id=org_unit_id,
        )

    except Exception as exc:
        print(
            f"KEYCLOAK TOKEN ERROR: {type(exc).__name__}: {exc}",
            flush=True,
        )
        logger.exception("Keycloak access token validation failed")
        raise ValueError("Invalid Keycloak access token") from exc

def decode_access_token(token: str) -> Principal:
    settings = get_settings()

    if settings.environment == "production" and settings.auth_mode != "keycloak":
        raise ValueError("Production authentication must use Keycloak")

    if settings.auth_mode == "keycloak":
        return decode_keycloak_access_token(token)

    if settings.environment == "production":
        raise ValueError("Legacy token authentication is disabled in production")

    return decode_legacy_access_token(token)

def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_access_token(credentials.credentials)
    except Exception as exc:
        print(f"AUTH ERROR: {type(exc).__name__}: {exc}", flush=True)
        logger.exception("JWT validation failed")
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_role(*allowed_roles: UserRole):
    def dependency(principal: Principal = Depends(get_current_principal)) -> Principal:
        if principal.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return principal
    return dependency
