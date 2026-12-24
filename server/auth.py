"""Identity comes only from a verified token: from the local sign-in service (localauth/),
or from Supabase if one is configured. Local tokens are refused when TW_ENV=production."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import jwt

import localauth


def demo_enabled() -> bool:
    return os.environ.get("TW_DEMO") == "1" and os.environ.get("TW_ENV") != "production"


def local_enabled() -> bool:
    return os.environ.get("TW_ENV") != "production"


@lru_cache
def _jwks(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def verify(token: str) -> dict[str, Any]:
    """Return the claims of a valid token or raise jwt.InvalidTokenError."""
    options: Any = {"require": ["sub", "exp"]}
    if local_enabled() and jwt.decode(token, options={"verify_signature": False}).get("iss") == localauth.ISSUER:
        return localauth.decode(token)
    if (url := os.environ.get("SUPABASE_URL")) and jwt.get_unverified_header(token).get("alg") != "HS256":
        key = _jwks(url).get_signing_key_from_jwt(token).key
        return dict(jwt.decode(token, key, algorithms=["ES256", "RS256"], audience="authenticated", options=options))
    if secret := os.environ.get("SUPABASE_JWT_SECRET"):
        return dict(jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated", options=options))
    raise jwt.InvalidTokenError("authentication is not configured")
