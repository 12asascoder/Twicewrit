from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest

from agent.mcp_client import InProcessTransport
from tests.conftest import unanimous
from vep import AbstainRequired, DivergenceAlert, EscalationRequired, TaskFrozen
from vep.canonical import CanonicalisationError, canonical_json, idempotency_key, iso_utc, normalise_args
from vep.consensus import ConsensusGate, risk_tier
from vep.guard import VerifiedExecutor

Make = Callable[..., VerifiedExecutor]


def reason(env: dict[str, Any]) -> str:
    return str(env["error"]["reason"])


# ----------------------------------------------------------------- canonicalisation
def test_canonical_json_is_order_independent() -> None:
    assert canonical_json({"b": 1, "a": [1, {"y": 2, "x": 1}]}) == canonical_json({"a": [1, {"x": 1, "y": 2}], "b": 1})


def test_idempotency_key_deterministic_task_and_step_scoped() -> None:
    k1 = idempotency_key("m", {"a": 1, "b": 2}, "t1", 0)
    assert k1 == idempotency_key("m", {"b": 2, "a": 1}, "t1", 0)
    assert k1 != idempotency_key("m", {"a": 1, "b": 2}, "t2", 0)
    assert k1 != idempotency_key("m", {"a": 1, "b": 2}, "t1", 1)  # two intentional identical calls stay distinct


def test_iso_utc() -> None:
    assert iso_utc(" 2026-01-05T10:00:00+01:00 ", "x") == "2026-01-05T09:00:00Z"
    assert iso_utc("2026-01-05T09:00:00.123Z", "x") == "2026-01-05T09:00:00Z"
    with pytest.raises(CanonicalisationError):
        iso_utc("2026-01-05T09:00:00", "x")  # naive
    with pytest.raises(CanonicalisationError):
        iso_utc("next tuesday", "x")


def test_normalise_args() -> None:
    out = normalise_args(
        {"ticket_id": " T-0001 ", "new_status": "In Progress"}, enums={"new_status": ("open", "in_progress")}, datetimes=frozenset()
    )
    assert out == {"ticket_id": "T-0001", "new_status": "in_progress"}


# ----------------------------------------------------------------- admission control
def test_happy_path_canonicalises_and_verifies(make_executor: Make) -> None:
    x = make_executor("assign T-0003 to Aisha")
    r = x.execute("assign_ticket", {"ticket_id": " t-0003".upper(), "engineer_id": "E-003 "}, intent={"assignee": "E-003", "status": "in_progress"})
    assert r["ok"] and r["vep"]["verified"] and r["vep"]["oracle"] == "agree"
    assert all(r["vep"]["postconditions"].values())


@pytest.mark.parametrize(
    ("method", "args", "why"),
    [
        ("drop_database", {}, "UNKNOWN_TOOL"),
        ("get_ticket", {"ticket_id": "T-0001", "evil": 1}, "SCHEMA_VIOLATION"),
        ("get_ticket", {}, "SCHEMA_VIOLATION"),
        ("search_tickets", {"limit": "ten"}, "SCHEMA_VIOLATION"),
        ("get_ticket", {"ticket_id": "ticket one"}, "BAD_FORMAT"),
        ("search_tickets", {"status": "pending"}, "BAD_ARGUMENT"),
        ("update_ticket_status", {"ticket_id": "T-0001", "new_status": "closed", "dry_run": False}, "RESERVED_PARAM"),
        ("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-02-01T09:00:00", "end_at": "2026-02-01T10:00:00Z"}, "BAD_ARGUMENT"),
    ],
)
def test_rejections_are_machine_readable(make_executor: Make, method: str, args: dict[str, Any], why: str) -> None:
    x = make_executor("T-0001 E-002")
    r = x.execute(method, args, intent={"x": "y"})
    assert r["ok"] is False and r["error"]["code"] == "GUARD_REJECTED" and reason(r) == why
    assert "retries_left" in r["error"]


def test_precondition_rejection_does_not_touch_backend(make_executor: Make, transport: InProcessTransport) -> None:
    before = transport.call_method("get_ticket", {"ticket_id": "T-0005"})
    x = make_executor("reopen T-0005")
    r = x.execute("update_ticket_status", {"ticket_id": "T-0005", "new_status": "open"}, intent={"status": "open"})
    assert reason(r) == "PRECONDITION_FAILED" and r["error"]["errors"][0]["condition"] == "transition_allowed"
    assert transport.call_method("get_ticket", {"ticket_id": "T-0005"}) == before


def test_not_permitted_by_policy(make_executor: Make, cfg: dict[str, Any]) -> None:
    c = copy.deepcopy(cfg)
    c["tools"]["allowed_mutations"] = ["add_comment"]
    x = make_executor("assign T-0003", config=c)
    assert reason(x.execute("assign_ticket", {"ticket_id": "T-0003", "engineer_id": "E-001"}, intent={"assignee": "E-001"})) == "NOT_PERMITTED"


def test_missing_intent_and_intent_mismatch(make_executor: Make, transport: InProcessTransport) -> None:
    x = make_executor("assign T-0003 to E-001")
    assert reason(x.execute("assign_ticket", {"ticket_id": "T-0003", "engineer_id": "E-001"})) == "MISSING_INTENT"
    r = x.execute("assign_ticket", {"ticket_id": "T-0003", "engineer_id": "E-001"}, intent={"assignee": "E-002"})
    assert reason(r) == "PREVIEW_MISMATCH"
    assert transport.call_method("get_ticket", {"ticket_id": "T-0003"})["data"]["assignee"] is None


def test_retries_then_escalate(make_executor: Make, tmp_path: Any) -> None:
    x = make_executor("look at T-0001")
    for _ in range(3):
        x.execute("get_ticket", {"ticket_id": "bad"})
    with pytest.raises(EscalationRequired) as e:
        x.execute("get_ticket", {"ticket_id": "bad"})
    assert (tmp_path / "reports" / "escalations").exists() and e.value.payload["evidence"]


def test_mutation_budget(make_executor: Make, cfg: dict[str, Any]) -> None:
    c = copy.deepcopy(cfg)
    c["task"]["max_mutations_per_task"] = 1
    x = make_executor("comment on T-0001 twice", config=c)
    assert x.execute("add_comment", {"ticket_id": "T-0001", "author": "a", "body": "1"}, intent={"body": "1"})["ok"]
    assert reason(x.execute("add_comment", {"ticket_id": "T-0001", "author": "a", "body": "2"}, intent={"body": "2"})) == "BUDGET_EXHAUSTED"


# ----------------------------------------------------------------- two-phase / idempotency
def test_identical_calls_in_one_task_both_apply(make_executor: Make, transport: InProcessTransport) -> None:
    """Regression (audit P4): an intentional repeat is a new step, not a silent dedupe."""
    x = make_executor("on T-0001 post the comment 'same' twice")
    args = {"ticket_id": "T-0001", "author": "a", "body": "same"}
    first = x.execute("add_comment", args, intent={"body": "same"})
    second = x.execute("add_comment", args, intent={"body": "same"})
    assert first["ok"] and second["ok"] and not second.get("idempotent_replay")
    assert [c["body"] for c in transport.call_method("get_ticket", {"ticket_id": "T-0001"})["data"]["comments"]].count("same") == 2
    commits = [e for e in x.ledger.entries() if e["kind"] == "commit"]
    assert [e["committed"] for e in commits] == [True, True]
    assert commits[0]["idempotency_key"] != commits[1]["idempotency_key"]


def test_resent_step_is_noop_and_flagged(make_executor: Make, transport: InProcessTransport) -> None:
    """A retry of the SAME step (same key) writes nothing and is reported as a replay, not as fresh."""
    x = make_executor("comment on T-0001")
    args = {"ticket_id": "T-0001", "author": "a", "body": "same"}
    assert x.execute("add_comment", args, intent={"body": "same"})["ok"]
    x.step = 0  # simulate a resumed task replaying step 0
    again = x.execute("add_comment", args, intent={"body": "same"})
    assert again["idempotent_replay"] is True and again["vep"] == {"verified": False, "idempotent_replay": True}
    assert len(transport.call_method("get_ticket", {"ticket_id": "T-0001"})["data"]["comments"]) == 2


# ----------------------------------------------------------------- consensus
def test_risk_tiers(cfg: dict[str, Any]) -> None:
    assert risk_tier("update_ticket_status", {"new_status": "closed"}, cfg) == "high"
    assert risk_tier("update_ticket_status", {"new_status": "resolved"}, cfg) == "medium"
    assert risk_tier("book_oncall_slot", {}, cfg) == "high"
    assert risk_tier("add_comment", {}, cfg) == "low"


def test_high_risk_without_proposer_fails_closed(make_executor: Make) -> None:
    x = make_executor("close T-0009")
    with pytest.raises(AbstainRequired):
        x.execute("update_ticket_status", {"ticket_id": "T-0009", "new_status": "closed"}, intent={"status": "closed"})


def test_high_risk_disagreement_abstains(make_executor: Make, transport: InProcessTransport) -> None:
    def split(_r: str, _f: dict[str, Any], k: int) -> list[dict[str, Any]]:
        return [{"tool": "update_ticket_status", "args": {"ticket_id": "T-0009", "new_status": "closed"}}] * (k - 1) + [
            {"tool": "update_ticket_status", "args": {"ticket_id": "T-0009", "new_status": "resolved"}}
        ]

    x = make_executor("close T-0009", proposer=split)
    with pytest.raises(AbstainRequired):
        x.execute("update_ticket_status", {"ticket_id": "T-0009", "new_status": "closed"}, intent={"status": "closed"})
    assert transport.call_method("get_ticket", {"ticket_id": "T-0009"})["data"]["status"] == "open"


def test_high_risk_unanimous_commits(make_executor: Make) -> None:
    args = {"ticket_id": "T-0009", "new_status": "closed"}
    x = make_executor("close T-0009", proposer=unanimous("update_ticket_status", {"ticket_id": "T-0009", "new_status": "Closed "}))
    assert x.execute("update_ticket_status", args, intent={"status": "closed"})["ok"]


def test_gate_k_validation() -> None:
    with pytest.raises(ValueError):
        ConsensusGate(None, k=0)


# ----------------------------------------------------------------- divergence freeze
def test_divergence_freezes_task(make_executor: Make, monkeypatch: pytest.MonkeyPatch) -> None:
    x = make_executor("reopen T-0004 and comment on T-0004")
    monkeypatch.setenv("HELPDESK_INJECT_BUG", "status_clears_assignee")
    with pytest.raises(DivergenceAlert) as e:
        x.execute("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}, intent={"status": "in_progress"})
    assert e.value.payload["restored"] is True
    monkeypatch.delenv("HELPDESK_INJECT_BUG")
    with pytest.raises(TaskFrozen):
        x.execute("add_comment", {"ticket_id": "T-0004", "author": "a", "body": "b"}, intent={"body": "b"})
    assert x.execute("get_ticket", {"ticket_id": "T-0004"})["ok"]  # reads still allowed
