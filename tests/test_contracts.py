from __future__ import annotations

from typing import Any

import pytest

from agent.mcp_client import InProcessTransport, discover_methods
from backend.helpdesk_service import HelpdeskService
from vep import KNOWN_METHODS
from vep.contracts import INVARIANTS, REGISTRY, Ctx, StateView
from vep.twophase import effect_problems
from vep.verify import check_post, check_pre, plan_compensation

VALID: list[tuple[str, dict[str, Any]]] = [
    ("create_ticket", {"title": "Keyboard", "description": "keys stuck", "priority": "low", "requester": "a@b.c"}),
    ("update_ticket_status", {"ticket_id": "T-0001", "new_status": "closed"}),
    ("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}),
    ("update_ticket_status", {"ticket_id": "T-0001", "new_status": "open"}),
    ("assign_ticket", {"ticket_id": "T-0001", "engineer_id": "E-001"}),
    ("assign_ticket", {"ticket_id": "T-0002", "engineer_id": "E-002"}),
    ("assign_ticket", {"ticket_id": "T-0004", "engineer_id": "E-003"}),
    ("add_comment", {"ticket_id": "T-0003", "author": "Aisha", "body": "looking"}),
    ("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-01-07T09:00:00Z", "end_at": "2026-01-07T17:00:00Z"}),
]


def view(t: InProcessTransport) -> StateView:
    return StateView(t.call_method)


def test_registry_covers_every_backend_method() -> None:
    assert set(REGISTRY) == set(discover_methods(HelpdeskService)) == set(KNOWN_METHODS)


def test_mutates_flags_match_signatures() -> None:
    for name, fn in discover_methods(HelpdeskService).items():
        import inspect

        has_dry = "dry_run" in inspect.signature(fn).parameters
        assert REGISTRY[name].mutates == has_dry, name
        if has_dry:
            assert "idempotency_key" in inspect.signature(fn).parameters


@pytest.mark.parametrize(("method", "args"), VALID)
def test_contract_predicts_backend_exactly(transport: InProcessTransport, method: str, args: dict[str, Any]) -> None:
    c = REGISTRY[method]
    ctx = Ctx(args, view(transport).pin(args))
    assert check_pre(c, ctx) == []
    preview = transport.call_method(method, {**args, "dry_run": True})
    assert c.effect is not None
    assert effect_problems(c.effect(ctx), preview["diff"]) == []
    env = transport.call_method(method, args)
    assert env["ok"]
    ctx.post, ctx.result = view(transport), env["data"]
    results = check_post(c, ctx)
    assert all(results.values()), results
    assert {i.name for i in INVARIANTS} <= set(results)


@pytest.mark.parametrize(
    ("method", "args", "failing"),
    [
        ("update_ticket_status", {"ticket_id": "T-0999", "new_status": "closed"}, "ticket_exists"),
        ("update_ticket_status", {"ticket_id": "T-0005", "new_status": "open"}, "transition_allowed"),
        ("assign_ticket", {"ticket_id": "T-0005", "engineer_id": "E-001"}, "ticket_not_closed"),
        ("assign_ticket", {"ticket_id": "T-0001", "engineer_id": "E-077"}, "engineer_exists"),
        ("assign_ticket", {"ticket_id": "T-0001", "engineer_id": "E-005"}, "engineer_available"),
        ("add_comment", {"ticket_id": "T-0005", "author": "a", "body": "b"}, "ticket_not_closed"),
        ("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-01-05T12:00:00Z", "end_at": "2026-01-05T20:00:00Z"}, "no_overlap"),
        ("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-01-09T12:00:00Z", "end_at": "2026-01-09T10:00:00Z"}, "end_after_start"),
        ("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-02-01T00:00:00Z", "end_at": "2026-02-10T00:00:00Z"}, "max_7_days"),
    ],
)
def test_preconditions_reject(transport: InProcessTransport, method: str, args: dict[str, Any], failing: str) -> None:
    errs = check_pre(REGISTRY[method], Ctx(args, view(transport)))
    assert failing in {e["condition"] for e in errs}
    # and the backend agrees the call is invalid
    assert transport.call_method(method, {**args, "dry_run": True})["ok"] is False


def test_postconditions_detect_wrong_effect(transport: InProcessTransport) -> None:
    args = {"ticket_id": "T-0002", "new_status": "resolved"}
    ctx = Ctx(args, view(transport).pin(args))
    transport.call_method("update_ticket_status", args)
    transport.call_method("assign_ticket", {"ticket_id": "T-0002", "engineer_id": "E-001"})  # unexpected side effect
    ctx.post = view(transport)
    res = check_post(REGISTRY["update_ticket_status"], ctx)
    assert res["status_is_new"] and not res["assignee_unchanged"]


def test_invariant_detects_overlapping_slots(transport: InProcessTransport, db: Any) -> None:
    from backend import db as bdb

    with bdb.connect(db) as c:  # corrupt state behind the backend's back
        c.execute("INSERT INTO oncall_slots (id, engineer_id, start_at, end_at) VALUES (9, 'E-002', '2026-01-05T10:00:00Z', '2026-01-05T11:00:00Z')")
    ctx = Ctx({"engineer_id": "E-002"}, view(transport), post=view(transport))
    assert check_post(REGISTRY["get_ticket"], ctx)["oncall_slots_disjoint"] is False


def test_compensation_plans(transport: InProcessTransport) -> None:
    pre = view(transport)
    pre.ticket("T-0004")
    transport.call_method("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"})
    plan = plan_compensation(REGISTRY["update_ticket_status"], pre, view(transport), {"ticket_id": "T-0004"})
    assert plan == [("update_ticket_status", {"ticket_id": "T-0004", "new_status": "resolved"})]
    # inserts cannot be compensated through the public API -> escalate
    assert plan_compensation(REGISTRY["add_comment"], pre, view(transport), {"ticket_id": "T-0004"}) is None


def test_unassigned_restore_impossible(transport: InProcessTransport) -> None:
    pre = view(transport)
    pre.ticket("T-0001")
    transport.call_method("assign_ticket", {"ticket_id": "T-0001", "engineer_id": "E-001"})
    # previous assignee was None and there is no unassign tool -> must escalate
    assert plan_compensation(REGISTRY["assign_ticket"], pre, view(transport), {"ticket_id": "T-0001"}) is None
