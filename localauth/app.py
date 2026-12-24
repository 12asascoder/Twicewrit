"""The sign-in service.  uvicorn localauth.app:app --port 8098   (localhost only)"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Annotated, Any
from urllib.parse import urlsplit

import jwt
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field

from localauth import decode, factors, home, revoke, token

# The one account that holds the sample data. Same id as the seeded demo person.
DEMO = ("00000000-0000-4000-8000-000000000001", "alex@example.com", "Alex Morgan")
MAX_FAILURES, WINDOW = 5, 900
_failures: dict[str, list[float]] = {}  # ponytail: in memory, so a restart clears lockouts

ORIGINS = os.environ.get("TW_WEB_ORIGIN", "http://localhost:3000").split(",")
RP_ID = "localhost"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_challenges: dict[str, tuple[float, str]] = {}  # challenge -> (expires, account id or "" for sign-in)

app = FastAPI(title="Twicewrit sign-in")


@app.middleware("http")
async def this_computer_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Refuse other machines, other host names (DNS rebinding) and production."""
    peer = request.client.host if request.client else ""
    name = urlsplit("//" + request.headers.get("host", "")).hostname
    if os.environ.get("TW_ENV") == "production" or peer not in LOOPBACK or name not in LOOPBACK:
        return JSONResponse({"detail": "local sign-in works only on this computer"}, 403)
    return await call_next(request)


app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["POST", "GET", "DELETE"], allow_headers=["Content-Type", "Authorization"])


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(home() / "accounts.db")
    try:
        with c:
            c.execute("create table if not exists accounts (id text primary key, email text not null unique, name text not null, "
                      "salt blob not null, hash blob not null, demo int not null default 0, created_at real not null)")
            c.execute("create table if not exists totp (account_id text primary key, secret text not null, enabled int not null default 0, "
                      "used int not null default 0)")
            c.execute("create table if not exists recovery (account_id text not null, hash text not null, primary key (account_id, hash))")
            c.execute("create table if not exists passkeys (id text primary key, account_id text not null, name text not null, "
                      "public_key blob not null, counter int not null, created_at real not null)")
            (home() / "accounts.db").chmod(0o600)  # authenticator secrets must be readable to be checked
            yield c
    finally:
        c.close()


def hashed(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def store(c: sqlite3.Connection, user_id: str, email: str, name: str, password: str, demo: int = 0) -> None:
    salt = secrets.token_bytes(16)
    c.execute("insert into accounts values (?,?,?,?,?,?,?)", (user_id, email, name, salt, hashed(password, salt), demo, time.time()))


def demo_on() -> bool:
    return os.environ.get("TW_DEMO") == "1" and os.environ.get("TW_ENV") != "production"


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class Signup(Login):
    password: str = Field(min_length=10, max_length=200)
    name: str = Field("", max_length=80)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True, "demo": demo_on()}


@app.post("/signup", status_code=201)
def signup(body: Signup) -> dict[str, str]:
    email, user_id = body.email.lower(), str(uuid.uuid4())
    if email == DEMO[1]:
        raise HTTPException(409, "that email is taken")
    try:
        with db() as c:
            store(c, user_id, email, body.name, body.password)
    except sqlite3.IntegrityError as e:
        raise HTTPException(409, "that email is taken") from e
    return {"token": token(user_id, email, body.name)}


def locked(email: str) -> None:
    now = time.monotonic()
    _failures[email] = [t for t in _failures.get(email, []) if t > now - WINDOW]
    if len(_failures[email]) >= MAX_FAILURES:
        raise HTTPException(429, "too many attempts, try again later")


def failed(email: str, detail: str) -> HTTPException:
    _failures.setdefault(email, []).append(time.monotonic())
    return HTTPException(401, detail)


def check_password(c: sqlite3.Connection, email: str, password: str) -> tuple[str, str]:
    """(account id, name), or raise. The demo account has no usable password."""
    locked(email)
    row = c.execute("select id, name, salt, hash, demo from accounts where email = ?", (email,)).fetchone()
    # hash even when the account is unknown, so timing does not say which emails exist
    ok = hmac.compare_digest(hashed(password, row[2] if row else b"x" * 16), row[3] if row else b"")
    if not row or not ok or row[4]:
        raise failed(email, "wrong email or password")
    return row[0], row[1]


def second_factor(c: sqlite3.Connection, account: str, email: str, value: str) -> bool:
    """A current authenticator code, or one unused recovery code. Each works once."""
    row = c.execute("select secret, used from totp where account_id = ? and enabled = 1", (account,)).fetchone()
    if not row:
        return True
    value = value.strip().replace(" ", "").lower()
    if (counter := factors.matching_counter(row[0], value, row[1])) is not None:
        return c.execute("update totp set used = ? where account_id = ? and used < ?", (counter, account, counter)).rowcount == 1
    digest = hashlib.sha256(value.encode()).hexdigest()
    return c.execute("delete from recovery where account_id = ? and hash = ?", (account, digest)).rowcount == 1


class Attempt(Login):
    code: str = Field("", max_length=40)


@app.post("/login")
def login(body: Attempt) -> dict[str, Any]:
    email = body.email.lower()
    with db() as c:
        account, name = check_password(c, email, body.password)
        if c.execute("select 1 from totp where account_id = ? and enabled = 1", (account,)).fetchone():
            if not body.code:
                return {"mfa_required": True}
            if not second_factor(c, account, email, body.code):
                raise failed(email, "that code did not work")
    _failures.pop(email, None)
    return {"token": token(account, email, name)}


# --------------------------------------------------------------------------- a signed-in account


def signed_in(authorization: str) -> tuple[str, str, str]:
    """(account id, email, name). The demo account is shared, so it cannot change anything."""
    try:
        claims = decode(authorization.removeprefix("Bearer ").strip())
    except (jwt.PyJWTError, KeyError) as e:
        raise HTTPException(401, "sign in required") from e
    with db() as c:
        row = c.execute("select id, email, name, demo from accounts where id = ?", (claims["sub"],)).fetchone()
    if not row:
        raise HTTPException(401, "sign in required")
    if row[3]:
        raise HTTPException(403, "the shared demo account has no security settings")
    return row[0], row[1], row[2]


Bearer = Annotated[str, Header()]


class Password(BaseModel):
    password: str = Field(min_length=1, max_length=200)


class Confirm(BaseModel):
    code: str = Field(min_length=6, max_length=40)


@app.get("/account")
def account(authorization: Bearer = "") -> dict[str, Any]:
    who, email, _ = signed_in(authorization)
    with db() as c:
        return {"email": email,
                "mfa": bool(c.execute("select 1 from totp where account_id = ? and enabled = 1", (who,)).fetchone()),
                "recovery_codes_left": c.execute("select count(*) from recovery where account_id = ?", (who,)).fetchone()[0],
                "passkeys": [{"id": i, "name": n, "created_at": t} for i, n, t in
                             c.execute("select id, name, created_at from passkeys where account_id = ? order by created_at", (who,))]}


@app.post("/mfa/start")
def mfa_start(body: Password, authorization: Bearer = "") -> dict[str, str]:
    who, email, _ = signed_in(authorization)
    secret = factors.new_secret()
    with db() as c:
        check_password(c, email, body.password)
        if c.execute("select 1 from totp where account_id = ? and enabled = 1", (who,)).fetchone():
            raise HTTPException(409, "authenticator codes are already on")
        c.execute("insert into totp (account_id, secret) values (?, ?) on conflict (account_id) do update set secret = excluded.secret", (who, secret))
    return {"secret": secret, "uri": factors.otpauth(secret, email)}


@app.post("/mfa/enable")
def mfa_enable(body: Confirm, authorization: Bearer = "") -> dict[str, Any]:
    """Turned on only after one correct code, so a mistyped secret cannot lock anyone out."""
    who, email, name = signed_in(authorization)
    locked(email)
    codes = [secrets.token_hex(5) for _ in range(8)]
    with db() as c:
        row = c.execute("select secret from totp where account_id = ? and enabled = 0", (who,)).fetchone()
        counter = factors.matching_counter(row[0], body.code.strip(), 0) if row else None
        if counter is None:
            raise failed(email, "that code did not work")
        c.execute("update totp set enabled = 1, used = ? where account_id = ?", (counter, who))
        c.execute("delete from recovery where account_id = ?", (who,))
        c.executemany("insert into recovery values (?, ?)", [(who, hashlib.sha256(x.encode()).hexdigest()) for x in codes])
    revoke(who)  # sessions from before the second factor end here
    return {"recovery_codes": codes, "token": token(who, email, name)}


@app.post("/mfa/disable")
def mfa_disable(body: Attempt, authorization: Bearer = "") -> dict[str, str]:
    who, email, name = signed_in(authorization)
    with db() as c:
        check_password(c, email, body.password)
        if not second_factor(c, who, email, body.code):
            raise failed(email, "that code did not work")
        c.execute("delete from totp where account_id = ?", (who,))
        c.execute("delete from recovery where account_id = ?", (who,))
    revoke(who)
    return {"token": token(who, email, name)}


@app.post("/logout-all")
def logout_all(authorization: Bearer = "") -> dict[str, bool]:
    who, _, _ = signed_in(authorization)
    revoke(who)
    return {"ok": True}


# --------------------------------------------------------------------------- passkeys


def challenge(account: str) -> str:
    now = time.monotonic()
    for old in [k for k, (expires, _) in _challenges.items() if expires < now]:
        del _challenges[old]
    if len(_challenges) > 1000:
        raise HTTPException(429, "too many pending requests")
    value = secrets.token_urlsafe(32)
    _challenges[value] = (now + 300, account)
    return value


def answered(raw: bytes, kind: str, account: str) -> None:
    """Each challenge is accepted once, within five minutes, for whom it was made."""
    live = {k for k, (expires, who) in _challenges.items() if who == account and expires >= time.monotonic()}
    del _challenges[factors.client_data(raw, kind, live, ORIGINS)]


class NewPasskey(BaseModel):
    id: str = Field(max_length=1400)
    name: str = Field("Passkey", max_length=60)
    public_key: str = Field(max_length=2000)
    client_data: str = Field(max_length=4000)
    authenticator_data: str = Field(max_length=4000)


class Assertion(BaseModel):
    id: str = Field(max_length=1400)
    client_data: str = Field(max_length=4000)
    authenticator_data: str = Field(max_length=4000)
    signature: str = Field(max_length=2000)


@app.post("/passkeys/register/start")
def passkey_register_start(body: Password, authorization: Bearer = "") -> dict[str, Any]:
    who, email, name = signed_in(authorization)
    with db() as c:
        check_password(c, email, body.password)
        existing = [r[0] for r in c.execute("select id from passkeys where account_id = ?", (who,))]
    return {"challenge": challenge(who), "rp_id": RP_ID, "user_id": who, "email": email, "name": name or email, "exclude": existing}


@app.post("/passkeys/register", status_code=201)
def passkey_register(body: NewPasskey, authorization: Bearer = "") -> dict[str, bool]:
    who, _, _ = signed_in(authorization)
    try:
        answered(factors.b64(body.client_data), "webauthn.create", who)
        counter = factors.authenticator(factors.b64(body.authenticator_data), RP_ID)
        der = factors.b64(body.public_key)
        factors.public_key(der)
        with db() as c:
            c.execute("insert into passkeys values (?, ?, ?, ?, ?, ?)", (body.id, who, body.name or "Passkey", der, counter, time.time()))
    except (ValueError, KeyError, sqlite3.IntegrityError) as e:
        raise HTTPException(400, "that passkey could not be added") from e
    return {"ok": True}


@app.delete("/passkeys/{passkey_id}")
def passkey_remove(passkey_id: str, authorization: Bearer = "") -> dict[str, str]:
    who, email, name = signed_in(authorization)
    with db() as c:
        if not c.execute("delete from passkeys where id = ? and account_id = ?", (passkey_id, who)).rowcount:
            raise HTTPException(404, "no such passkey")
    revoke(who)  # a session opened with the removed key must not survive it
    return {"token": token(who, email, name)}


@app.post("/passkeys/login/start")
def passkey_login_start() -> dict[str, str]:
    return {"challenge": challenge(""), "rp_id": RP_ID}


@app.post("/passkeys/login")
def passkey_login(body: Assertion) -> dict[str, str]:
    """A passkey proves possession and (by fingerprint or PIN) the person, so it needs no code."""
    try:
        raw, auth_data = factors.b64(body.client_data), factors.b64(body.authenticator_data)
        answered(raw, "webauthn.get", "")
        counter = factors.authenticator(auth_data, RP_ID)
        with db() as c:
            row = c.execute("select a.id, a.email, a.name, p.public_key, p.counter from passkeys p join accounts a on a.id = p.account_id "
                            "where p.id = ? and a.demo = 0", (body.id,)).fetchone()
            if not row or not factors.signed(row[3], factors.b64(body.signature), auth_data, raw):
                raise ValueError("unknown passkey")
            if (counter or row[4]) and counter <= row[4]:
                raise ValueError("passkey counter went backwards: it may have been copied")
            c.execute("update passkeys set counter = ? where id = ?", (counter, body.id))
    except (ValueError, KeyError) as e:
        raise HTTPException(401, "that passkey was not accepted") from e
    return {"token": token(row[0], row[1], row[2])}


@app.post("/demo")
def demo() -> dict[str, str]:
    """One click, no password, only when demo sign-in is on. The account can do nothing else."""
    if not demo_on():
        raise HTTPException(404)
    with db() as c:
        if not c.execute("select 1 from accounts where id = ?", (DEMO[0],)).fetchone():
            store(c, DEMO[0], DEMO[1], DEMO[2], secrets.token_urlsafe(32), demo=1)
    return {"token": token(*DEMO)}
