from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend import db as bdb
from backend.helpdesk_service import HelpdeskService as H


def j(s: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(s)
    return out


def state(p: Path) -> dict[str, Any]:
    with bdb.connect(p) as c:
        return bdb.dump_state(c)


def test_create_and_get(db: Path) -> None:
    r = j(H.create_ticket("  Mouse broken ", "Left click dead", "Medium ", "zoe@example.com"))
    assert r["ok"] and r["data"]["id"] == "T-0013"
    assert r["data"]["title"] == "Mouse broken" and r["data"]["priority"] == "medium"
    assert r["diff"][0]["op"] == "insert" and r["diff"][0]["changes"]["status"] == [None, "open"]
    g = j(H.get_ticket("T-0013"))
    assert g["data"]["status"] == "open" and g["data"]["assignee"] is None and g["data"]["comments"] == []


def test_get_missing_and_bad_id(db: Path) -> None:
    assert j(H.get_ticket("T-9999"))["error"]["code"] == "NOT_FOUND"
    assert j(H.get_ticket("nope"))["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    ("tid", "new", "code"),
    [
        ("T-0001", "in_progress", None),
        ("T-0001", "closed", None),
        ("T-0001", "resolved", "INVALID_TRANSITION"),
        ("T-0005", "open", "INVALID_TRANSITION"),
        ("T-0004", "in_progress", None),
        ("T-0004", "open", "INVALID_TRANSITION"),
        ("T-0001", "bogus", "VALIDATION_ERROR"),
    ],
)
def test_status_transitions(db: Path, tid: str, new: str, code: str | None) -> None:
    r = j(H.update_ticket_status(tid, new))
    assert (r.get("error") or {}).get("code") == code


def test_same_status_is_noop(db: Path) -> None:
    r = j(H.update_ticket_status("T-0001", "open"))
    assert r["ok"] and r["diff"] == []


def test_assign_rules(db: Path) -> None:
    r = j(H.assign_ticket("T-0001", "E-001"))
    assert r["ok"] and r["data"]["assignee"] == "E-001" and r["data"]["status"] == "in_progress"
    r = j(H.assign_ticket("T-0004", "E-003"))
    assert r["data"]["status"] == "resolved"  # only open -> in_progress
    assert j(H.assign_ticket("T-0005", "E-001"))["error"]["code"] == "TICKET_CLOSED"
    assert j(H.assign_ticket("T-0003", "E-005"))["error"]["code"] == "ENGINEER_UNAVAILABLE"
    assert j(H.assign_ticket("T-0003", "E-099"))["error"]["code"] == "NOT_FOUND"


def test_comment(db: Path) -> None:
    r = j(H.add_comment("T-0001", "Priya", "Logs attached"))
    assert r["ok"] and r["data"]["id"] == 4
    assert j(H.get_ticket("T-0001"))["data"]["comments"][-1]["body"] == "Logs attached"
    assert j(H.add_comment("T-0005", "x", "y"))["error"]["code"] == "TICKET_CLOSED"
    assert j(H.add_comment("T-0001", "x", "   "))["error"]["code"] == "VALIDATION_ERROR"


def test_oncall_overlap_and_tz(db: Path) -> None:
    ok = j(H.book_oncall_slot("E-002", "2026-01-05T17:00:00Z", "2026-01-05T23:00:00Z"))  # touches slot 1
    assert ok["ok"] and ok["data"]["id"] == 3
    clash = j(H.book_oncall_slot("E-003", "2026-01-05T22:00:00+01:00", "2026-01-06T02:00:00+01:00"))
    assert clash["error"]["code"] == "OVERLAP"
    assert j(H.book_oncall_slot("E-003", "2026-02-01T09:00:00", "2026-02-01T10:00:00"))["error"]["code"] == "VALIDATION_ERROR"
    assert j(H.book_oncall_slot("E-003", "2026-02-02T09:00:00Z", "2026-02-01T10:00:00Z"))["error"]["code"] == "VALIDATION_ERROR"
    assert j(H.book_oncall_slot("E-003", "2026-02-01T09:00:00Z", "2026-02-09T10:00:00Z"))["error"]["code"] == "VALIDATION_ERROR"
    assert j(H.book_oncall_slot("E-005", "2026-03-01T09:00:00Z", "2026-03-01T10:00:00Z"))["error"]["code"] == "ENGINEER_UNAVAILABLE"
    norm = j(H.book_oncall_slot("E-003", "2026-03-01T10:00:00+02:00", "2026-03-01T12:00:00+02:00"))
    assert norm["data"]["start_at"] == "2026-03-01T08:00:00Z"


def test_dry_run_never_writes(db: Path) -> None:
    before = state(db)
    calls = [
        lambda: H.create_ticket("a", "b", "low", "c", dry_run=True),
        lambda: H.update_ticket_status("T-0001", "closed", dry_run=True),
        lambda: H.assign_ticket("T-0001", "E-001", dry_run=True),
        lambda: H.add_comment("T-0001", "a", "b", dry_run=True),
        lambda: H.book_oncall_slot("E-002", "2026-04-01T00:00:00Z", "2026-04-01T08:00:00Z", dry_run=True),
    ]
    for c in calls:
        r = j(c())
        assert r["ok"] and r["dry_run"] is True and r["data"] is None and r["diff"]
    assert state(db) == before


def test_dry_run_diff_equals_commit_diff(db: Path) -> None:
    pre = j(H.assign_ticket("T-0003", "E-003", dry_run=True))
    post = j(H.assign_ticket("T-0003", "E-003"))
    assert pre["diff"] == post["diff"]


def test_idempotency(db: Path) -> None:
    a = j(H.add_comment("T-0001", "a", "b", idempotency_key="k-1"))
    b = j(H.add_comment("T-0001", "a", "b", idempotency_key="k-1"))
    assert b["idempotent_replay"] is True and b["data"] == a["data"]
    assert len(j(H.get_ticket("T-0001"))["data"]["comments"]) == 2
    c = j(H.add_comment("T-0001", "a", "DIFFERENT", idempotency_key="k-1"))
    assert c["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_search_and_stats(db: Path) -> None:
    assert [t["id"] for t in j(H.search_tickets(query="VPN"))["data"]] == ["T-0001"]
    assert len(j(H.search_tickets(status="open"))["data"]) == 6
    assert all(t["assignee"] is None for t in j(H.search_tickets(assignee="none"))["data"])
    assert [t["id"] for t in j(H.search_tickets(query="%"))["data"]] == ["T-0006"]  # literal %, not a wildcard
    assert j(H.search_tickets(query="'; DROP TABLE tickets; --"))["ok"]
    s = j(H.get_ticket_stats())["data"]
    assert s["total"] == 12 and s["by_status"]["open"] == 6 and s["unassigned_open"] == 6


def test_list_engineers(db: Path) -> None:
    all_e = j(H.list_engineers())["data"]
    assert len(all_e) == 6 and all_e[0]["oncall_slots"][0]["id"] == 1
    assert all(e["available"] for e in j(H.list_engineers(available_only=True))["data"])


@pytest.mark.parametrize(
    "call",
    [
        lambda: H.create_ticket(None, [], {}, 5),  # type: ignore[arg-type]
        lambda: H.update_ticket_status("T-0001", "closed", dry_run="yes"),  # type: ignore[arg-type]
        lambda: H.assign_ticket("T-0001", "E-001", idempotency_key=""),
        lambda: H.search_tickets(limit=10**9),
        lambda: H.list_engineers(available_only="no"),  # type: ignore[arg-type]
        lambda: H.book_oncall_slot("E-001", "garbage", "\x00"),
    ],
)
def test_never_raises(db: Path, call: Any) -> None:
    before = state(db)
    r = j(call())
    assert r["ok"] is False and r["error"]["code"] == "VALIDATION_ERROR"
    assert state(db) == before


def test_injected_bug_switch(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HELPDESK_INJECT_BUG", "status_clears_assignee")
    r = j(H.update_ticket_status("T-0004", "in_progress"))
    # The backend's own diff hides the bug; only read-back/oracle can see it.
    assert r["diff"] == [{"op": "update", "table": "tickets", "key": "T-0004", "changes": {"status": ["resolved", "in_progress"]}}]
    assert r["data"]["assignee"] is None
