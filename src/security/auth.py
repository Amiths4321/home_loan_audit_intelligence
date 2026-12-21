"""Bearer authentication for HeronIDP.

Production: Keycloak OIDC/JWKS with RS256.
Development/test: legacy HMAC authentication when explicitly configured.
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import time

from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from config.settings import get_settings
from src.security.rbac import OrgLevel, Principal, UserRole


logger = logging.getLogger("heronidp.auth")

bearer_scheme = HTTPBearer(auto_error=False)

_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_MAX_TOKEN_LENGTH = 16384


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or not _B64URL_RE.fullmatch(value):
        raise ValueError("Invalid Base64URL value")

    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    if _b64encode(decoded) != value:
        raise ValueError("Non-canonical Base64URL value")

    return decoded


def _require_string(value, claim_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {claim_name} claim")

    return value.strip()


def _require_integer(value, claim_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Invalid {claim_name} claim")

    return value


def create_access_token(
    principal: Principal,
    *,
    expires_in_seconds: int = 1800,
) -> str:
    """Issue a local HMAC token for development/test only."""

    settings = get_settings()

    if settings.auth_mode == "keycloak" or settings.environment == "production":
        raise RuntimeError(
            "Local HMAC token issuance is disabled outside development/test"
        )

    if not isinstance(principal, Principal):
        raise ValueError("A valid Principal is required")

    if (
        isinstance(expires_in_seconds, bool)
        or not isinstance(expires_in_seconds, int)
        or not 1 <= expires_in_seconds <= settings.access_token_minutes * 60
    ):
        raise ValueError("Token lifetime exceeds configured local maximum")

    now = int(time.time())

    header = {
        "alg": "HS256",
        "typ": "JWT",
    }

    payload = {
        "iss": settings.token_issuer,
        "sub": principal.user_id,
        "role": principal.role.value,
        "org_level": principal.org_level.value,
        "org_unit_id": principal.org_unit_id,
        "iat": now,
        "exp": now + expires_in_seconds,
    }

    signing_input = (
        f"{_b64encode(json.dumps(header, separators=(',', ':')).encode())}."
        f"{_b64encode(json.dumps(payload, separators=(',', ':')).encode())}"
    )

    signature = hmac.new(
        settings.secret_key.get_secret_value().encode(),
        signing_input.encode(),
        hashlib.sha256,
    ).digest()

    return f"{signing_input}.{_b64encode(signature)}"


def decode_legacy_access_token(token: str) -> Principal:
    """Validate a locally issued HMAC token."""

    settings = get_settings()

    try:
        if not isinstance(token, str) or len(token) > _MAX_TOKEN_LENGTH:
            raise ValueError("Invalid token")

        parts = token.split(".")

        if len(parts) != 3:
            raise ValueError("Malformed token")

        header_b64, payload_b64, signature_b64 = parts

        signing_input = f"{header_b64}.{payload_b64}"

        expected = hmac.new(
            settings.secret_key.get_secret_value().encode(),
            signing_input.encode(),
            hashlib.sha256,
        ).digest()

        supplied = _b64decode(signature_b64)

        if not hmac.compare_digest(expected, supplied):
            raise ValueError("Invalid signature")

        header = json.loads(_b64decode(header_b64))
        payload = json.loads(_b64decode(payload_b64))

        if not isinstance(header, dict) or not isinstance(payload, dict):
            raise ValueError("Invalid token structure")

        if header.get("alg") != "HS256" or header.get("typ") != "JWT":
            raise ValueError("Unsupported token header")

        if payload.get("iss") != settings.token_issuer:
            raise ValueError("Invalid issuer")

        now = int(time.time())

        issued_at = _require_integer(payload.get("iat"), "iat")
        expires_at = _require_integer(payload.get("exp"), "exp")

        if expires_at <= now:
            raise ValueError("Expired token")

        if issued_at > now + 60:
            raise ValueError("Invalid issued-at claim")

        if (
            expires_at <= issued_at
            or expires_at - issued_at > settings.access_token_minutes * 60
        ):
            raise ValueError("Invalid token lifetime")

        user_id = _require_string(payload.get("sub"), "sub")
        role_value = _require_string(payload.get("role"), "role")
        org_level_value = _require_string(
            payload.get("org_level"),
            "org_level",
        )
        org_unit_id = _require_string(
            payload.get("org_unit_id"),
            "org_unit_id",
        )

        return Principal(
            user_id=user_id,
            role=UserRole(role_value),
            org_level=OrgLevel(org_level_value),
            org_unit_id=org_unit_id,
        )

    except Exception as exc:
        raise ValueError("Invalid bearer token") from exc


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(
        jwks_url,
        cache_jwk_set=True,
        lifespan=300,
        timeout=5,
    )


def decode_keycloak_access_token(token: str) -> Principal:
    """Validate Keycloak signature, issuer, audience and identity claims."""

    settings = get_settings()

    if not all(
        (
            settings.keycloak_issuer,
            settings.keycloak_audience,
            settings.keycloak_jwks_url,
        )
    ):
        raise ValueError("Keycloak authentication is not configured")

    try:
        if not isinstance(token, str) or len(token) > _MAX_TOKEN_LENGTH:
            raise ValueError("Invalid token")

        unverified_header = jwt.get_unverified_header(token)

        if unverified_header.get("alg") != "RS256":
            raise ValueError("Unsupported signing algorithm")

        signing_key = _jwks_client(settings.keycloak_jwks_url).get_signing_key_from_jwt(
            token
        )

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

        if not isinstance(claims, dict):
            raise ValueError("Invalid token claims")

        now = int(time.time())

        issued_at = _require_integer(claims.get("iat"), "iat")
        expires_at = _require_integer(claims.get("exp"), "exp")

        if issued_at > now + settings.keycloak_clock_skew_seconds:
            raise ValueError("Token issued in the future")

        if (
            expires_at <= issued_at
            or expires_at - issued_at > settings.keycloak_max_token_lifetime_seconds
        ):
            raise ValueError("Invalid token lifetime")

        user_id = _require_string(claims.get("sub"), "sub")

        role_value = _require_string(
            claims.get(settings.keycloak_role_claim),
            settings.keycloak_role_claim,
        )

        org_level_value = _require_string(
            claims.get(settings.keycloak_org_level_claim),
            settings.keycloak_org_level_claim,
        )

        org_unit_id = _require_string(
            claims.get(settings.keycloak_org_unit_claim),
            settings.keycloak_org_unit_claim,
        )

        if org_level_value == "REGIONAL":
            org_level_value = "REGIONAL_OFFICE"

        org_level = OrgLevel(org_level_value)
        role = UserRole(role_value)

        username_claim = claims.get("preferred_username", "")
        if not isinstance(username_claim, str):
            raise ValueError("Invalid username claim")

        return Principal(
            user_id=user_id,
            role=role,
            org_level=org_level,
            org_unit_id=org_unit_id,
            username=username_claim.strip(),
        )

    except Exception as exc:
        # Log the exception type only; never log the bearer token or claims.
        logger.warning(
            "Keycloak token validation failed: %s",
            type(exc).__name__,
        )
        raise ValueError("Invalid Keycloak access token") from exc


def decode_access_token(token: str) -> Principal:
    """Select the configured authentication provider."""

    settings = get_settings()

    if settings.environment == "production" and settings.auth_mode != "keycloak":
        raise ValueError("Production authentication must use Keycloak")

    if settings.auth_mode == "keycloak":
        return decode_keycloak_access_token(token)

    if settings.environment == "production":
        raise ValueError("Legacy authentication is disabled in production")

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
        logger.warning(
            "Bearer authentication rejected: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_role(*allowed_roles: UserRole):
    """FastAPI dependency enforcing an explicit role allowlist."""

    if not allowed_roles or any(
        not isinstance(role, UserRole) for role in allowed_roles
    ):
        raise ValueError("At least one valid role is required")

    def dependency(
        principal: Principal = Depends(get_current_principal),
    ) -> Principal:
        if principal.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role",
            )

        return principal

    return dependency
