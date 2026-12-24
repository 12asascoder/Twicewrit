"""Regression tests for the audit's P0 fixes: optimistic concurrency (P3/P3b),
version-pinned compensation, and write-ahead ledger + crash reconciliation (P5)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from backend.helpdesk_service import HelpdeskService as H
from vep import DivergenceAlert
from vep.guard import VerifiedExecutor
from vep.ledger import Ledger, replay, verify_chain

Make = Callable[..., VerifiedExecutor]
REOPEN = ("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"})


def _write(db: Path, sql: str) -> None:
    c = sqlite3.connect(db)
    c.execute(sql)
    c.commit()
    c.close()


def _ticket(tid: str) -> dict[str, Any]:
    return json.loads(H.get_ticket(tid))["data"]  # type: ignore[no-any-return]


def _race_before_commit(x: VerifiedExecutor, db: Path, sql: str) -> None:
    real = x.tpc.commit

    def commit(method: str, args: dict[str, Any], key: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        _write(db, sql)  # another client writes between preview and commit
        return real(method, args, key, extra)

    x.tpc.commit = commit  # type: ignore[method-assign]


@pytest.mark.parametrize("sql", ["UPDATE tickets SET priority='high' WHERE id='T-0004'", "UPDATE tickets SET assignee='E-003' WHERE id='T-0004'"])
def test_concurrent_writer_is_rejected_not_clobbered(make_executor: Make, db: Path, sql: str) -> None:
    """P3/P3b: the commit is refused (STALE_STATE); the other writer's change survives;
    no false backend-divergence alert, mutations are not frozen."""
    x = make_executor("Reopen ticket T-0004")
    _race_before_commit(x, db, sql)
    r = x.execute(*REOPEN, intent={"status": "in_progress"})
    assert r["error"]["reason"] == "STALE_STATE"
    t = _ticket("T-0004")
    assert t["status"] == "resolved"  # our change was not applied over theirs
    assert t["priority"] == "high" or t["assignee"] == "E-003"  # theirs survived
    assert not x.frozen
    x.tpc.commit = type(x.tpc).commit.__get__(x.tpc)  # type: ignore[method-assign]
    assert x.execute(*REOPEN, intent={"status": "in_progress"})["ok"]  # retry after re-read succeeds


def test_compensation_never_overwrites_a_later_writer(make_executor: Make, db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Backend bug wipes the assignee; before VEP can undo it, someone else assigns E-003.
    The undo is pinned to the version our commit produced, so it is refused and escalated."""
    monkeypatch.setenv("HELPDESK_INJECT_BUG", "status_clears_assignee")
    x = make_executor("Reopen ticket T-0004")
    real = x.tpc.commit

    def commit(method: str, args: dict[str, Any], key: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        env = real(method, args, key, extra)
        _write(db, "UPDATE tickets SET assignee='E-003' WHERE id='T-0004'")  # lands after our commit
        return env

    x.tpc.commit = commit  # type: ignore[method-assign]
    with pytest.raises(DivergenceAlert) as ei:
        x.execute(*REOPEN, intent={"status": "in_progress"})
    assert ei.value.payload["restored"] is False and ei.value.payload["escalation"]
    assert _ticket("T-0004")["assignee"] == "E-003"
    comps = [e for e in x.ledger.entries() if e["kind"] == "compensation"]
    assert comps and comps[0]["result"]["error"]["code"] == "VERSION_CONFLICT"


def test_crash_between_commit_and_ledger_is_detected_and_reconciled(make_executor: Make, tmp_path: Path) -> None:
    """P5: write-ahead intent makes the gap visible; the next executor resolves it."""
    x = make_executor("Reopen ticket T-0004", task_id="crashy")
    orig = x.ledger.append

    def crashing(task_id: str, kind: str, **f: Any) -> dict[str, Any]:
        if kind == "commit":
            raise SystemExit("power loss")
        return orig(task_id, kind, **f)

    x.ledger.append = crashing  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        x.execute(*REOPEN, intent={"status": "in_progress"})
    assert _ticket("T-0004")["status"] == "in_progress"  # the DB did commit
    path = tmp_path / "ledger.jsonl"
    ok, problems = verify_chain(path)
    assert not ok and "no outcome" in problems[0]

    y = make_executor("Close T-0001", task_id="next")  # start-up reconciles
    rec = [e for e in Ledger(path).entries() if e.get("recovered")]
    assert len(rec) == 1 and rec[0]["committed"] is True and rec[0]["task_id"] == "crashy"
    y.finish()
    assert verify_chain(path)[0]
    ok, msg = replay("next", path)
    assert ok, msg


def test_crash_before_backend_commit_reconciles_as_not_applied(make_executor: Make, tmp_path: Path) -> None:
    x = make_executor("Reopen ticket T-0004", task_id="early")

    def dies(method: str, args: dict[str, Any], key: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        raise SystemExit("crash before the backend saw the commit")

    x.tpc.commit = dies  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        x.execute(*REOPEN, intent={"status": "in_progress"})
    make_executor("anything", task_id="next")
    rec = [e for e in Ledger(tmp_path / "ledger.jsonl").entries() if e.get("recovered")]
    assert len(rec) == 1 and rec[0]["committed"] is False
    assert _ticket("T-0004")["status"] == "resolved"
