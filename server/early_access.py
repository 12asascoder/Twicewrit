"""Early access requests.  The product page adds them; only someone with this computer's
database can read them:  python -m server.early_access [--delete EMAIL]   (CSV on stdout)"""

from __future__ import annotations

import argparse
import csv
import sys
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from server.db import database_url, engine, q

router = APIRouter()
LIMIT, WINDOW = 5, 3600
_recent: dict[str, list[float]] = {}  # ponytail: per process and per peer address; use the proxy's limiter once deployed


class Interest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    company: str = Field("", max_length=120)
    note: str = Field("", max_length=1000)
    website: str = Field("", max_length=200)  # hidden from people; only bots fill it in


@router.post("/early-access", status_code=202)
def request_access(body: Interest, request: Request) -> dict[str, bool]:
    peer, now = request.client.host if request.client else "", time.monotonic()
    for key in [k for k, v in _recent.items() if v[-1] < now - WINDOW]:
        del _recent[key]
    recent = [t for t in _recent.get(peer, []) if t > now - WINDOW]
    if len(recent) >= LIMIT:
        raise HTTPException(429, "Too many requests from here. Try again in an hour.")
    _recent[peer] = [*recent, now]
    if not body.website:
        with engine(database_url()).begin() as c:
            # the answer is the same for a repeat, so it never reveals who has asked before
            q(c, "insert into early_access (email, name, company, note) values (:e, :n, :c, :t) on conflict (email) do nothing",
              e=body.email.lower(), n=body.name.strip(), c=body.company.strip(), t=body.note.strip())
    return {"ok": True}


def safe(value: object) -> str:
    """Strangers wrote this, and a spreadsheet would run a cell that starts like a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--delete", metavar="EMAIL")
    a = ap.parse_args()
    with engine(database_url()).begin() as c:
        if a.delete:
            print("deleted" if q(c, "delete from early_access where email = :e returning email", e=a.delete.lower()) else "no such request")
            return
        out = csv.writer(sys.stdout)
        out.writerow(["created_at", "email", "name", "company", "note"])
        out.writerows([safe(v) for v in r.values()] for r in q(c, "select created_at, email, name, company, note from early_access order by created_at"))


if __name__ == "__main__":
    main()
