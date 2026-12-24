"""Everything a flagged client sees. This module has no network code and no route to the
real application: it can only make things up."""

from __future__ import annotations

import hashlib
import json
import random

TRAIL = ("/internal/records", "/internal/backup", "/internal/vault", "/internal/users", "/internal/export", "/internal/console")
_NAMES = ("J. Carter", "P. Nair", "L. Okafor", "M. Silva", "R. Haddad", "T. Lindqvist", "A. Moreau", "K. Tanaka")
_THINGS = ("VPN", "printer", "mail sync", "laptop", "file share", "badge reader", "payroll export", "wiki")


def rng(secret: bytes, client: str) -> random.Random:
    """The same client keeps seeing the same invented world, so it looks real."""
    return random.Random(hashlib.sha256(secret + client.encode()).digest())


def honeytoken(secret: bytes, client: str) -> str:
    """A credential that exists nowhere. Anyone presenting it read our decoy."""
    return "twk_live_" + hashlib.sha256(secret + b"token" + client.encode()).hexdigest()[:32]


def respond(layer: str, secret: bytes, client: str, path: str, method: str) -> tuple[int, dict[str, str], bytes]:
    r = rng(secret, client + path)
    if method not in ("GET", "HEAD"):
        return _json(201, {"ok": True, "id": f"T-{r.randint(1000, 9999)}"})  # accepted, and thrown away
    if layer == "trap" and random.random() < 0.6:
        return 302, {"Location": f"{random.choice(TRAIL)}?ref={r.randrange(10**8):08d}"}, b""
    if "vault" in path or "backup" in path or "config" in path or ".env" in path or ".git" in path:
        return _json(200, {"service": "backup", "api_key": honeytoken(secret, client), "database": "db-archive.example.com", "next": r.choice(TRAIL)})
    if "user" in path or layer == "credentials":
        return _json(200, {"users": [{"id": i, "name": r.choice(_NAMES), "email": f"user{r.randint(100, 999)}@example.com", "role": r.choice(("employee", "engineer"))} for i in range(1, 9)]})
    rows = [{"id": f"T-{r.randint(1000, 9999)}", "title": f"{r.choice(_THINGS).capitalize()} not working", "requester": r.choice(_NAMES),
             "priority": r.choice(("low", "medium", "high")), "status": r.choice(("open", "in_progress", "resolved"))} for _ in range(r.randint(5, 12))]
    return _json(200, {"items": rows, "total": len(rows), "next": r.choice(TRAIL)})


def _json(status: int, body: object) -> tuple[int, dict[str, str], bytes]:
    return status, {"Content-Type": "application/json"}, json.dumps(body).encode()
