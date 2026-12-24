"""Local sign-in for Twicewrit, separate from the platform: its own process and its own
SQLite file. Nothing leaves this machine. Shared with the API only through a signing key file."""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from typing import Any

import jwt

ISSUER = "twicewrit-local"


def home() -> Path:
    path = Path(os.environ.get("TW_AUTH_DIR") or Path(__file__).resolve().parent.parent / "data" / "auth")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def key() -> str:
    path = home() / "signing.key"
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    return path.read_text()


def token(user_id: str, email: str, name: str = "", hours: int = 8) -> str:
    now = int(time.time())
    claims = {"sub": user_id, "email": email, "user_metadata": {"full_name": name}, "aud": "authenticated", "iss": ISSUER, "exp": now + hours * 3600}
    return jwt.encode(claims, key(), algorithm="HS256")


def decode(value: str) -> dict[str, Any]:
    return dict(jwt.decode(value, key(), algorithms=["HS256"], audience="authenticated", issuer=ISSUER, options={"require": ["sub", "exp"]}))
