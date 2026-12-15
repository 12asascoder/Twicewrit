"""Domain constants and pydantic v2 input models for the IT Helpdesk backend.

These are the *backend's* rules. The VEP shadow oracle (vep/oracle.py) re-implements
the same rules independently on purpose (N-version programming): if the two disagree,
one of them is wrong and we want to know.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

PRIORITIES: tuple[str, ...] = ("low", "medium", "high", "critical")
STATUSES: tuple[str, ...] = ("open", "in_progress", "resolved", "closed")

# Allowed status transitions. "closed" is terminal.
TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "closed"}),
    "in_progress": frozenset({"open", "resolved", "closed"}),
    "resolved": frozenset({"in_progress", "closed"}),
    "closed": frozenset(),
}

TICKET_ID_RE = r"^T-[0-9]{4,}$"
ENGINEER_ID_RE = r"^E-[0-9]{3}$"
MAX_SLOT = timedelta(days=7)

TicketId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=TICKET_ID_RE)]
EngineerId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=ENGINEER_ID_RE)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def parse_utc(value: str) -> datetime:
    """Parse ISO-8601 with an explicit offset; return an aware UTC datetime."""
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must include a timezone offset, e.g. 2026-01-05T09:00:00Z")
    return dt.astimezone(UTC).replace(microsecond=0)


def fmt_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateTicketIn(_In):
    title: ShortText
    description: LongText
    priority: str
    requester: ShortText

    @field_validator("priority")
    @classmethod
    def _prio(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in PRIORITIES:
            raise ValueError(f"priority must be one of {list(PRIORITIES)}")
        return v


class UpdateStatusIn(_In):
    ticket_id: TicketId
    new_status: str

    @field_validator("new_status")
    @classmethod
    def _status(cls, v: str) -> str:
        v = v.strip().lower().replace(" ", "_").replace("-", "_")
        if v not in STATUSES:
            raise ValueError(f"new_status must be one of {list(STATUSES)}")
        return v


class AssignIn(_In):
    ticket_id: TicketId
    engineer_id: EngineerId


class CommentIn(_In):
    ticket_id: TicketId
    author: ShortText
    body: Body


class SlotIn(_In):
    engineer_id: EngineerId
    start_at: str
    end_at: str

    @field_validator("start_at", "end_at")
    @classmethod
    def _ts(cls, v: str) -> str:
        return fmt_utc(parse_utc(v))


class SearchIn(_In):
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    status: str = ""
    priority: str = ""
    assignee: str = ""
    limit: int = Field(default=20, ge=1, le=500)

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        v = v.strip().lower().replace(" ", "_").replace("-", "_")
        if v and v not in STATUSES:
            raise ValueError(f"status must be empty or one of {list(STATUSES)}")
        return v

    @field_validator("priority")
    @classmethod
    def _prio(cls, v: str) -> str:
        v = v.strip().lower()
        if v and v not in PRIORITIES:
            raise ValueError(f"priority must be empty or one of {list(PRIORITIES)}")
        return v

    @field_validator("assignee")
    @classmethod
    def _assignee(cls, v: str) -> str:
        return v.strip()
