"""Identity comes only from a verified token. Supabase in production; a clearly labelled
demo sign-in for local use, which refuses to run when TW_ENV=production."""

from __future__ import annotations

import os
import secrets
import time
from functools import lru_cache
from typing import Any

import jwt

_DEMO_SECRET = secrets.token_urlsafe(48)  # new every start, so demo tokens die with the process


def demo_enabled() -> bool:
    return os.environ.get("TW_DEMO") == "1" and os.environ.get("TW_ENV") != "production"


def demo_token(user_id: str, email: str) -> str:
    if not demo_enabled():
        raise PermissionError("demo sign-in is disabled")
    now = int(time.time())
    return jwt.encode({"sub": user_id, "email": email, "aud": "authenticated", "iss": "twicewrit-demo", "exp": now + 8 * 3600}, _DEMO_SECRET, algorithm="HS256")


@lru_cache
def _jwks(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def verify(token: str) -> dict[str, Any]:
    """Return the claims of a valid token or raise jwt.InvalidTokenError."""
    options: Any = {"require": ["sub", "exp"]}
    if demo_enabled() and jwt.decode(token, options={"verify_signature": False}).get("iss") == "twicewrit-demo":
        return dict(jwt.decode(token, _DEMO_SECRET, algorithms=["HS256"], audience="authenticated", options=options))
    if (url := os.environ.get("SUPABASE_URL")) and jwt.get_unverified_header(token).get("alg") != "HS256":
        key = _jwks(url).get_signing_key_from_jwt(token).key
        return dict(jwt.decode(token, key, algorithms=["ES256", "RS256"], audience="authenticated", options=options))
    if secret := os.environ.get("SUPABASE_JWT_SECRET"):
        return dict(jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated", options=options))
    raise jwt.InvalidTokenError("authentication is not configured")
