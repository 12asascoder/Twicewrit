"""Postgres access. Application code runs as the ``authenticated`` role with the caller's
id set, so row level security applies to the API exactly as it does on Supabase."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import Connection


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "postgresql://localhost:5433/twicewrit")
    return url.replace("postgresql://", "postgresql+psycopg://", 1).replace("postgres://", "postgresql+psycopg://", 1)


@lru_cache
def engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


@contextmanager
def session(user_id: str) -> Iterator[Connection]:
    with engine(database_url()).begin() as c:
        c.execute(text("select set_config('request.jwt.claim.sub', :u, true)"), {"u": user_id})
        c.execute(text("set local role authenticated"))
        yield c


def q(c: Connection, sql: str, /, **params: Any) -> list[dict[str, Any]]:
    res = c.execute(text(sql), params)
    return [dict(r) for r in res.mappings()] if res.returns_rows else []


def one(c: Connection, sql: str, /, **params: Any) -> dict[str, Any] | None:
    rows = q(c, sql, **params)
    return rows[0] if rows else None
