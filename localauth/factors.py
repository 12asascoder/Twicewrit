"""Second factors: authenticator codes (RFC 6238) and passkeys (WebAuthn). Signatures are
checked by the `cryptography` library; this only does the protocol bookkeeping."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

STEP = 30


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code(secret: str, counter: int) -> str:
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    at = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[at:at + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_counter(secret: str, value: str, used: int, now: float | None = None) -> int | None:
    """The time step `value` belongs to, allowing one step of clock drift. A step works once."""
    current = int((time.time() if now is None else now) // STEP)
    for counter in (current - 1, current, current + 1):
        if counter > used and hmac.compare_digest(code(secret, counter).encode(), value.encode()):
            return counter
    return None


def otpauth(secret: str, email: str) -> str:
    return f"otpauth://totp/Twicewrit:{quote(email)}?secret={secret}&issuer=Twicewrit"


def b64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def client_data(raw: bytes, kind: str, challenges: set[str], origins: list[str]) -> str:
    """Check the browser's statement and return the challenge it answers."""
    data = json.loads(raw)
    if data.get("type") != kind or data.get("origin") not in origins or data.get("challenge") not in challenges:
        raise ValueError("passkey response does not belong to this request")
    return str(data["challenge"])


def authenticator(data: bytes, rp_id: str) -> int:
    """Require the right site, a present and verified user; return the signature counter."""
    if len(data) < 37 or data[:32] != hashlib.sha256(rp_id.encode()).digest() or data[32] & 0b101 != 0b101:
        raise ValueError("passkey was not verified for this site")
    return int(struct.unpack(">I", data[33:37])[0])


def public_key(der: bytes) -> ec.EllipticCurvePublicKey | rsa.RSAPublicKey:
    key = serialization.load_der_public_key(der)
    if not isinstance(key, ec.EllipticCurvePublicKey | rsa.RSAPublicKey):
        raise ValueError("unsupported passkey type")
    return key


def signed(der: bytes, signature: bytes, auth_data: bytes, raw_client_data: bytes) -> bool:
    message = auth_data + hashlib.sha256(raw_client_data).digest()
    key = public_key(der)
    try:
        if isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        else:
            key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        return False
    return True
