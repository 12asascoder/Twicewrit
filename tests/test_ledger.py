from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from tests.conftest import unanimous
from vep.guard import VerifiedExecutor
from vep.ledger import Ledger, replay, verify_chain


def _run(make: Callable[..., VerifiedExecutor]) -> VerifiedExecutor:
    x = make("assign T-0003 to Aisha, comment on T-0003, book Marcus 2026-01-08 09-17 UTC", task_id="task-A",
             proposer=unanimous("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-01-08T09:00:00Z", "end_at": "2026-01-08T17:00:00Z"}))
    x.execute("assign_ticket", {"ticket_id": "T-0003", "engineer_id": "E-003"}, intent={"assignee": "E-003", "status": "in_progress"})
    x.execute("add_comment", {"ticket_id": "T-0003", "author": "agent", "body": "on it"}, intent={"body": "on it"})
    x.execute("book_oncall_slot", {"engineer_id": "E-002", "start_at": "2026-01-08T09:00:00Z", "end_at": "2026-01-08T17:00:00Z"}, intent={"engineer_id": "E-002"})
    x.finish()
    return x


def test_chain_valid(make_executor: Callable[..., VerifiedExecutor], tmp_path: Path) -> None:
    x = _run(make_executor)
    ok, problems = verify_chain(x.ledger.path)
    assert ok, problems
    e = [e for e in x.ledger.entries() if e["kind"] == "commit"][0]
    for field in ("prev_hash", "task_id", "tool", "args", "dry_run_diff", "result", "postconditions", "oracle_verdict", "latency_ms"):
        assert field in e


def test_tamper_edit_detected(make_executor: Callable[..., VerifiedExecutor]) -> None:
    x = _run(make_executor)
    lines = x.ledger.path.read_text().splitlines()
    e = json.loads(lines[2])
    e["args"]["engineer_id"] = "E-001"  # attacker rewrites history
    lines[2] = json.dumps(e, sort_keys=True, separators=(",", ":"))
    x.ledger.path.write_text("\n".join(lines) + "\n")
    ok, problems = verify_chain(x.ledger.path)
    assert not ok and any("hash mismatch" in p for p in problems)


def test_tamper_delete_and_reorder_detected(make_executor: Callable[..., VerifiedExecutor]) -> None:
    x = _run(make_executor)
    lines = x.ledger.path.read_text().splitlines()
    x.ledger.path.write_text("\n".join(lines[:2] + lines[3:]) + "\n")
    assert not verify_chain(x.ledger.path)[0]
    x.ledger.path.write_text("\n".join([lines[1], lines[0], *lines[2:]]) + "\n")
    assert not verify_chain(x.ledger.path)[0]


def test_append_continues_chain(tmp_path: Path) -> None:
    p = tmp_path / "l.jsonl"
    Ledger(p).append("t", "x")
    Ledger(p).append("t", "y")  # a new process re-reads the tail hash
    assert verify_chain(p)[0]


def test_replay_reproduces_final_state(make_executor: Callable[..., VerifiedExecutor]) -> None:
    x = _run(make_executor)
    ok, msg = replay("task-A", x.ledger.path)
    assert ok, msg


def test_replay_refuses_tampered_ledger(make_executor: Callable[..., VerifiedExecutor]) -> None:
    x = _run(make_executor)
    with open(x.ledger.path, "a") as f:
        f.write('{"seq": 999}\n')
    ok, msg = replay("task-A", x.ledger.path)
    assert not ok and "chain invalid" in msg
