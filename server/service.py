"""Authorized execution: every ticket write, whether a person or the agent asked for it,
goes through VerifiedExecutor on a company-bound transport and ledger."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import text

from agent.main import run_task
from agent.models import Chat
from server.db import database_url, engine, one, q, session
from server.ledger import PgLedger
from server.permissions import TOOL_PERMISSION, can
from server.tools import TenantTransport
from vep import REPO_ROOT, ApprovalRequired, VEPError, load_config
from vep.guard import VerifiedExecutor

APPROVAL_TTL_HOURS = 24


@contextmanager
def one_execution_at_a_time(company_id: str) -> Iterator[None]:
    """Recovery and ledger reconciliation assume no other execution is mid-commit.
    ponytail: per-company lock; make reconciliation age-aware if throughput matters."""
    with engine(database_url()).connect() as c:
        c.execute(text("select pg_advisory_lock(hashtext('exec:' || :c))"), {"c": company_id})
        try:
            yield
        finally:
            c.execute(text("select pg_advisory_unlock(hashtext('exec:' || :c))"), {"c": company_id})


def company_config(role: str, *, human: bool) -> dict[str, Any]:
    cfg = load_config()
    cfg["tools"]["allowed_mutations"] = [t for t, p in TOOL_PERMISSION.items() if can(role, p)]
    cfg["reports_dir"] = str(REPO_ROOT / "logs" / "platform")
    if human:  # the consensus gate checks an LLM's reading of a request; here a person chose the exact call
        cfg["consensus"]["risk_tiers"] = {}
        cfg["task"]["scope_mode"] = "strict"
    return cfg


def _needs_approval(rules: list[str], method: str, args: dict[str, Any], ticket: dict[str, Any] | None) -> bool:
    if method == "book_oncall_slot":
        return "book_oncall" in rules
    if method == "update_ticket_status" and args.get("new_status") == "closed":
        return "close_any" in rules or ("close_critical" in rules and bool(ticket) and ticket["priority"] == "critical")  # type: ignore[index]
    return False


def approval_hook(company_id: str, user_id: str, request_text: str, transport: TenantTransport) -> Any:
    def hook(method: str, args: dict[str, Any], diff: list[dict[str, Any]], intent: dict[str, Any] | None) -> None:
        ticket = transport.call("get_ticket", {"ticket_id": args["ticket_id"]}).get("data") if "ticket_id" in args else None
        with session(user_id) as c:
            settings = one(c, "select approval_rules from company_settings where company_id = :c", c=company_id)
            if not _needs_approval(settings["approval_rules"] if settings else [], method, args, ticket):
                return
            row = one(c, """insert into approval_requests (company_id, requested_by, method, args, intent, diff, ticket_version, request_text, expires_at)
                values (:c, :u, :m, cast(:a as jsonb), cast(:i as jsonb), cast(:d as jsonb), :v, :r, now() + make_interval(hours => :h))
                returning id""", c=company_id, u=user_id, m=method, a=json.dumps(args), i=json.dumps(intent), d=json.dumps(diff),
                v=(ticket or {}).get("version"), r=request_text, h=APPROVAL_TTL_HOURS)
        assert row
        raise ApprovalRequired("held for human approval", approval_id=str(row["id"]))

    return hook


def _record(company_id: str, user_id: str, task_id: str, request: str, status: str, outcome: str | None,
            message: str, ms: int, trace: list[dict[str, Any]], ledger: PgLedger) -> str:
    entries = [e for e in ledger.entries() if e["task_id"] == task_id and e["kind"] == "commit"]
    with session(user_id) as c:
        row = one(c, """insert into agent_executions (company_id, user_id, task_id, request, status, outcome, message, duration_ms)
            values (:c, :u, :t, :r, :s, :o, :m, :d) returning id""",
            c=company_id, u=user_id, t=task_id, r=request[:2000], s=status, o=outcome, m=message[:2000], d=ms)
        assert row
        for i, step in enumerate(trace):
            q(c, "insert into execution_steps (company_id, execution_id, position, tool, outcome, detail) values (:c, :e, :p, :t, :o, cast(:d as jsonb))",
              c=company_id, e=row["id"], p=i, t=step["tool"], o=step["outcome"], d=json.dumps(step, default=str))
        for e in entries:
            q(c, "insert into verification_results (company_id, execution_id, oracle, postconditions) values (:c, :e, :o, cast(:p as jsonb))",
              c=company_id, e=row["id"], o=e.get("oracle_verdict", "n/a"), p=json.dumps(e.get("postconditions") or {}))
    return str(row["id"])


def execute(company_id: str, user_id: str, role: str, method: str, args: dict[str, Any], intent: dict[str, Any],
            *, approved: bool = False) -> dict[str, Any]:
    """One operation a person asked for in the UI."""
    transport, ledger = TenantTransport(company_id, user_id), PgLedger(company_id, user_id)
    request = f"{method} {json.dumps(args, sort_keys=True)}"
    task_id, t0 = f"ui-{uuid.uuid4().hex[:12]}", time.perf_counter()
    with one_execution_at_a_time(company_id):
        x = VerifiedExecutor(
            transport, task_id, [request], config=company_config(role, human=True), ledger=ledger,
            reports_dir=Path(REPO_ROOT / "logs" / "platform" / company_id),
            approve=None if approved else approval_hook(company_id, user_id, request, transport),
        )
        try:
            env = x.execute(method, args, intent)
        except VEPError as e:
            env = {"ok": False, "error": e.payload}
        x.finish()
    error = env.get("error") or {}
    status = "done" if env.get("ok") else "pending" if error.get("code") == "APPROVAL_REQUIRED" else "failed"
    _record(company_id, user_id, task_id, request, status, error.get("code") or "verified",
            error.get("message", ""), int((time.perf_counter() - t0) * 1000), x.trace, ledger)
    return {**env, "task_id": task_id, "status": status}


def ask_agent(company_id: str, user_id: str, role: str, request: str, *, chat: Chat | None = None, proposer_chat: Chat | None = None) -> dict[str, Any]:
    transport, ledger = TenantTransport(company_id, user_id), PgLedger(company_id, user_id)
    with one_execution_at_a_time(company_id):
        out, _ = run_task(
            request, transport=transport, config=company_config(role, human=False), ledger=ledger,
            approve=approval_hook(company_id, user_id, request, transport), chat=chat, proposer_chat=proposer_chat,
        )
    execution_id = _record(company_id, user_id, out.task_id, request, out.status, out.stop, out.message,
                           int(out.latency_s * 1000), out.trace, ledger)
    return {"execution_id": execution_id, "task_id": out.task_id, "status": out.status, "stop": out.stop,
            "message": out.message, "trace": out.trace}


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def decide(company_id: str, user_id: str, role: str, approval_id: str, approve: bool) -> dict[str, Any]:
    if not can(role, "approvals.decide"):
        raise Refused(403, "you cannot decide approvals")
    with session(user_id) as c:
        a = one(c, "select *, expires_at < now() expired from approval_requests where company_id = :c and id = :i for update", c=company_id, i=approval_id)
        if a is None:
            raise Refused(404, "no such approval")
        if a["status"] != "pending":
            raise Refused(409, f"already {a['status']}")
        if str(a["requested_by"]) == user_id:
            raise Refused(403, "someone else must approve your own request")
        new = "expired" if a["expired"] else "approved" if approve else "rejected"
        # claimed here, so a second click or worker cannot execute it again
        q(c, "update approval_requests set status = :s, decided_by = :u where id = :i", s=new, u=user_id, i=approval_id)
    ledger = PgLedger(company_id, user_id)
    ledger.append(f"approval-{approval_id}", "approval", decision=new, method=a["method"], args=a["args"], requested_by=str(a["requested_by"]))
    if new != "approved":
        return {"status": new}
    if a["ticket_version"]:
        now = TenantTransport(company_id, user_id).call("get_ticket", {"ticket_id": a["args"]["ticket_id"]}).get("data") or {}
        if now.get("version") != a["ticket_version"]:
            with session(user_id) as c:
                q(c, "update approval_requests set status = 'invalidated' where id = :i", i=approval_id)
            return {"status": "invalidated", "message": "the ticket changed after this was requested"}
    result = execute(company_id, user_id, role, a["method"], a["args"], a["intent"] or {}, approved=True)
    if not result.get("ok"):
        with session(user_id) as c:
            q(c, "update approval_requests set status = 'failed' where id = :i", i=approval_id)
        return {"status": "failed", "error": result.get("error")}
    return {"status": "approved", "task_id": result["task_id"]}
