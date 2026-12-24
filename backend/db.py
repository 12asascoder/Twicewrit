"""SQLite storage. stdlib sqlite3 only, parameterised SQL only."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
VOLATILE_FIELDS = frozenset({"created_at", "updated_at"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS engineers (
    id        TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    email     TEXT NOT NULL,
    skills    TEXT NOT NULL DEFAULT '',
    available INTEGER NOT NULL CHECK (available IN (0, 1))
);
CREATE TABLE IF NOT EXISTS tickets (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT NOT NULL,
    priority    TEXT NOT NULL CHECK (priority IN ('low','medium','high','critical')),
    status      TEXT NOT NULL CHECK (status IN ('open','in_progress','resolved','closed')),
    requester   TEXT NOT NULL,
    assignee    TEXT REFERENCES engineers(id),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY,
    ticket_id  TEXT NOT NULL REFERENCES tickets(id),
    author     TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oncall_slots (
    id          INTEGER PRIMARY KEY,
    engineer_id TEXT NOT NULL REFERENCES engineers(id),
    start_at    TEXT NOT NULL,
    end_at      TEXT NOT NULL,
    CHECK (end_at > start_at)
);
CREATE TABLE IF NOT EXISTS idempotency (
    key       TEXT PRIMARY KEY,
    method    TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    response  TEXT NOT NULL
);
"""


# Per-request database (multi-tenant server); contexts do not leak between threads.
DB_OVERRIDE: ContextVar[Path | None] = ContextVar("helpdesk_db", default=None)


def db_path() -> Path:
    if override := DB_OVERRIDE.get():
        return override
    raw = os.environ.get("HELPDESK_DB_PATH")
    return Path(raw) if raw else REPO_ROOT / "data" / "helpdesk.db"


@contextmanager
def connect(path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: we issue BEGIN IMMEDIATE / COMMIT ourselves.
    conn = sqlite3.connect(str(p), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.executescript(SCHEMA)
        yield conn
    finally:
        conn.close()


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def dump_state(conn: sqlite3.Connection, *, include_volatile: bool = False) -> dict[str, Any]:
    """Full business state, ordered deterministically. Used by tests and replay."""

    def strip(d: dict[str, Any]) -> dict[str, Any]:
        return d if include_volatile else {k: v for k, v in d.items() if k not in VOLATILE_FIELDS}

    out: dict[str, Any] = {}
    for table in ("engineers", "tickets", "comments", "oncall_slots"):
        rows = conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()  # noqa: S608 - fixed table names
        out[table] = [strip(dict(r)) for r in rows]
    for e in out["engineers"]:
        e["available"] = bool(e["available"])
    return out
