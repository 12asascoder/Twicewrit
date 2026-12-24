import base64
import hashlib
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

import localauth
from localauth import app as service
from localauth import factors

PASSWORD = "correct horse battery"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TW_AUTH_DIR", str(tmp_path))
    monkeypatch.setenv("TW_DEMO", "1")
    service._failures.clear()
    return TestClient(service.app, base_url="http://localhost", client=("127.0.0.1", 5000))


def test_signup_and_login_give_a_token_the_platform_accepts(client):
    body = {"email": "New@Example.com", "password": PASSWORD, "name": "New"}
    first = client.post("/signup", json=body)
    assert first.status_code == 201
    again = client.post("/login", json={"email": "new@example.com", "password": PASSWORD})
    assert localauth.decode(first.json()["token"])["sub"] == localauth.decode(again.json()["token"])["sub"]
    assert client.post("/signup", json=body).status_code == 409
    assert PASSWORD.encode() not in (localauth.home() / "accounts.db").read_bytes()
    assert (localauth.home() / "signing.key").stat().st_mode & 0o777 == 0o600


def test_wrong_passwords_lock_the_account_for_a_while(client):
    client.post("/signup", json={"email": "a@example.com", "password": PASSWORD})
    codes = [client.post("/login", json={"email": "a@example.com", "password": "nope"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert client.post("/login", json={"email": "a@example.com", "password": PASSWORD}).status_code == 429


def test_demo_account_is_the_only_holder_of_sample_data(client, monkeypatch):
    assert localauth.decode(client.post("/demo").json()["token"])["sub"] == service.DEMO[0]
    assert client.post("/signup", json={"email": service.DEMO[1], "password": PASSWORD}).status_code == 409
    mine = client.post("/signup", json={"email": "b@example.com", "password": PASSWORD}).json()["token"]
    assert localauth.decode(mine)["sub"] != service.DEMO[0]
    monkeypatch.setenv("TW_DEMO", "0")
    assert client.post("/demo").status_code == 404


def bearer(t: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {t}"}


def signup(client, email="m@example.com") -> str:
    return client.post("/signup", json={"email": email, "password": PASSWORD}).json()["token"]


def test_authenticator_code_matches_the_rfc_vector():
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert factors.code(secret, 59 // 30) == "287082"  # RFC 6238 appendix B, last six digits


def test_mfa_is_required_once_enabled_and_codes_work_once(client):
    old = signup(client)
    secret = client.post("/mfa/start", headers=bearer(old), json={"password": PASSWORD}).json()["secret"]
    assert client.post("/mfa/enable", headers=bearer(old), json={"code": "000000x"}).status_code == 401
    now = int(time.time() // 30)
    on = client.post("/mfa/enable", headers=bearer(old), json={"code": factors.code(secret, now)}).json()
    with pytest.raises(jwt.InvalidTokenError):
        localauth.decode(old)  # sessions from before MFA end

    creds = {"email": "m@example.com", "password": PASSWORD}
    assert client.post("/login", json=creds).json() == {"mfa_required": True}
    assert client.post("/login", json={**creds, "code": factors.code(secret, now)}).status_code == 401  # replay
    assert "token" in client.post("/login", json={**creds, "code": factors.code(secret, now + 1)}).json()
    recovery = on["recovery_codes"][0]
    assert "token" in client.post("/login", json={**creds, "code": recovery}).json()
    assert client.post("/login", json={**creds, "code": recovery}).status_code == 401
    assert recovery.encode() not in (localauth.home() / "accounts.db").read_bytes()
    off = client.post("/mfa/disable", headers=bearer(on["token"]), json={**creds, "code": on["recovery_codes"][1]})
    assert off.status_code == 200 and "token" in client.post("/login", json=creds).json()


def test_sign_out_everywhere_and_the_demo_account_has_no_settings(client):
    mine = signup(client)
    assert client.post("/logout-all", headers=bearer(mine)).status_code == 200
    assert client.get("/account", headers=bearer(mine)).status_code == 401
    demo = client.post("/demo").json()["token"]
    assert client.get("/account", headers=bearer(demo)).status_code == 403


def test_only_this_computer_may_use_it(client, monkeypatch):
    far = TestClient(service.app, base_url="http://localhost", client=("192.168.1.9", 5000))
    assert far.get("/health").status_code == 403
    assert client.get("/health", headers={"Host": "attacker.example"}).status_code == 403
    monkeypatch.setenv("TW_ENV", "production")
    assert client.get("/health").status_code == 403


def test_passkey_register_and_sign_in(client):
    me = signup(client)
    key = ec.generate_private_key(ec.SECP256R1())
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    def enc(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).decode().rstrip("=")

    def statement(kind, challenge, origin="http://localhost:3000"):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin}).encode()

    def auth_data(counter, flags=0b101):
        return hashlib.sha256(b"localhost").digest() + bytes([flags]) + counter.to_bytes(4, "big")

    start = client.post("/passkeys/register/start", headers=bearer(me), json={"password": PASSWORD}).json()
    made = {"id": "cred1", "public_key": enc(der), "client_data": enc(statement("webauthn.create", start["challenge"])),
            "authenticator_data": enc(auth_data(1))}
    assert client.post("/passkeys/register", headers=bearer(me), json=made).status_code == 201

    def sign_in(counter, origin="http://localhost:3000", flags=0b101, signer=key, challenge=None):
        c = challenge or client.post("/passkeys/login/start").json()["challenge"]
        raw, data = statement("webauthn.get", c, origin), auth_data(counter, flags)
        sig = signer.sign(data + hashlib.sha256(raw).digest(), ec.ECDSA(hashes.SHA256()))
        body = {"id": "cred1", "client_data": enc(raw), "authenticator_data": enc(data), "signature": enc(sig)}
        return client.post("/passkeys/login", json=body).status_code, c

    status, used = sign_in(2)
    assert status == 200
    assert sign_in(3, challenge=used)[0] == 401  # a challenge works once
    assert sign_in(2)[0] == 401  # counter did not move: possibly a copy
    assert sign_in(4, origin="http://evil.example")[0] == 401
    assert sign_in(4, flags=0b001)[0] == 401  # user not verified
    assert sign_in(4, signer=ec.generate_private_key(ec.SECP256R1()))[0] == 401
