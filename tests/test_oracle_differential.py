"""Differential tests: the backend and the independent shadow oracle must agree on every
response and on the resulting state."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent.mcp_client import InProcessTransport
from vep import DivergenceAlert
from vep.canonical import strip_volatile
from vep.contracts import StateView
from vep.guard import VerifiedExecutor
from vep.ledger import replay
from vep.oracle import Oracle, comparable, compare

SCRIPT: list[tuple[str, dict[str, Any]]] = [
    ("create_ticket", {"title": "Dock dead", "description": "No USB", "priority": "high", "requester": "x@y.z"}),
    ("create_ticket", {"title": "", "description": "x", "priority": "high", "requester": "x"}),
    ("create_ticket", {"title": "a", "description": "x", "priority": "urgent", "requester": "x"}),
    ("assign_ticket", {"ticket_id": "T-0013", "engineer_id": "E-002"}),
    ("assign_ticket", {"ticket_id": "T-0013", "engineer_id": "E-005"}),
    ("update_ticket_status", {"ticket_id": "T-0013", "new_status": "resolved"}),
    ("update_ticket_status", {"ticket_id": "T-0013", "new_status": "open"}),
    ("update_ticket_status", {"ticket_id": "T-0013", "new_status": "closed"}),
    ("add_comment", {"ticket_id": "T-0013", "author": "a", "body": "b"}),
    ("add_comment", {"ticket_id": "T-0001", "author": " Priya ", "body": " ok "}),
    ("book_oncall_slot", {"engineer_id": "E-003", "start_at": "2026-01-05T16:00:00Z", "end_at": "2026-01-05T18:00:00Z"}),
    ("book_oncall_slot", {"engineer_id": "E-003", "start_at": "2026-01-05T17:00:00Z", "end_at": "2026-01-06T09:00:00Z"}),
    ("book_oncall_slot", {"engineer_id": "E-003", "start_at": "2026-01-07T00:00:00+05:30", "end_at": "2026-01-07T08:00:00+05:30"}),
    ("search_tickets", {"query": "t", "status": "open", "limit": 3}),
    ("search_tickets", {"assignee": "none"}),
    ("search_tickets", {"assignee": "E-002", "priority": "critical"}),
    ("get_ticket_stats", {}),
    ("list_engineers", {"available_only": True}),
    ("get_ticket", {"ticket_id": "T-0042"}),
    ("add_comment", {"ticket_id": "T-0001", "author": "a", "body": "dup", "idempotency_key": "k"}),
    ("add_comment", {"ticket_id": "T-0001", "author": "a", "body": "dup", "idempotency_key": "k"}),
    ("add_comment", {"ticket_id": "T-0001", "author": "a", "body": "other", "idempotency_key": "k"}),
    ("update_ticket_status", {"ticket_id": "T-0002", "new_status": "closed", "dry_run": True}),
]


def backend_state(t: InProcessTransport) -> dict[str, Any]:
    return dict(strip_volatile(StateView(t.call_method).snapshot()))


def test_seed_state_matches(transport: InProcessTransport) -> None:
    assert backend_state(transport) == Oracle.from_seed().state()


def test_scripted_sequence_agrees(transport: InProcessTransport) -> None:
    o = Oracle.from_seed()
    for method, args in SCRIPT:
        real, shadow = transport.call_method(method, args), o.call(method, args)
        assert compare(method, args, real, shadow) == [], (method, args)
        assert backend_state(transport) == o.state(), (method, args)


def test_oracle_detects_injected_backend_bug(transport: InProcessTransport, monkeypatch: pytest.MonkeyPatch) -> None:
    o = Oracle.from_seed()
    monkeypatch.setenv("HELPDESK_INJECT_BUG", "status_clears_assignee")
    args = {"ticket_id": "T-0004", "new_status": "in_progress"}
    real, shadow = transport.call_method("update_ticket_status", args), o.call("update_ticket_status", args)
    assert comparable(real) != comparable(shadow)
    assert backend_state(transport) != o.state()


def test_demo_bug_caught_and_rolled_back(make_executor: Callable[..., VerifiedExecutor], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Acceptance: a deliberately corrupted backend method is caught and rolled back."""
    x = make_executor("Reopen T-0004", task_id="bug-task")
    before = x.execute("get_ticket", {"ticket_id": "T-0004"})["data"]
    monkeypatch.setenv("HELPDESK_INJECT_BUG", "status_clears_assignee")
    with pytest.raises(DivergenceAlert) as e:
        x.execute("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}, intent={"status": "in_progress"})
    monkeypatch.delenv("HELPDESK_INJECT_BUG")
    p = e.value.payload
    assert p["restored"] is True and "assignee_unchanged" in p["failed_postconditions"]
    assert Path(p["report"]).exists()
    after = x.execute("get_ticket", {"ticket_id": "T-0004"})["data"]
    assert strip_volatile(after) == strip_volatile(before)
    x.finish()
    kinds = [en["kind"] for en in x.ledger.entries()]
    assert "divergence" in kinds and kinds.count("compensation") == 2
    ok, msg = replay("bug-task", x.ledger.path)  # replay (bug-free) reaches the same final state
    assert ok, msg
