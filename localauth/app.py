"""The sign-in service.  uvicorn localauth.app:app --port 8098   (localhost only)"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field

from localauth import home, token

# The one account that holds the sample data. Same id as the seeded demo person.
DEMO = ("00000000-0000-4000-8000-000000000001", "alex@example.com", "Alex Morgan")
MAX_FAILURES, WINDOW = 5, 900
_failures: dict[str, list[float]] = {}  # ponytail: in memory, so a restart clears lockouts

app = FastAPI(title="Twicewrit sign-in")
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("TW_WEB_ORIGIN", "http://localhost:3000").split(","),
                   allow_methods=["POST", "GET"], allow_headers=["Content-Type"])


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(home() / "accounts.db")
    try:
        with c:
            c.execute("create table if not exists accounts (id text primary key, email text not null unique, name text not null, "
                      "salt blob not null, hash blob not null, demo int not null default 0, created_at real not null)")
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


@app.post("/login")
def login(body: Login) -> dict[str, str]:
    email, now = body.email.lower(), time.monotonic()
    recent = [t for t in _failures.get(email, []) if t > now - WINDOW]
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(429, "too many attempts, try again later")
    with db() as c:
        row = c.execute("select id, name, salt, hash, demo from accounts where email = ?", (email,)).fetchone()
    # hash even when the account is unknown, so timing does not say which emails exist
    ok = hmac.compare_digest(hashed(body.password, row[2] if row else b"x" * 16), row[3] if row else b"")
    if not row or not ok or row[4]:
        _failures[email] = [*recent, now]
        raise HTTPException(401, "wrong email or password")
    _failures.pop(email, None)
    return {"token": token(row[0], email, row[1])}


@app.post("/demo")
def demo() -> dict[str, str]:
    """One click, no password, only when demo sign-in is on. The account can do nothing else."""
    if not demo_on():
        raise HTTPException(404)
    with db() as c:
        if not c.execute("select 1 from accounts where id = ?", (DEMO[0],)).fetchone():
            store(c, DEMO[0], DEMO[1], DEMO[2], secrets.token_urlsafe(32), demo=1)
    return {"token": token(*DEMO)}
