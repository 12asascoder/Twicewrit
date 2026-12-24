"""Company-scoped tool backend.

Each call loads ONLY this company's rows into a scratch SQLite file, runs the unchanged
HelpdeskService on it, and writes the resulting diff back to Postgres in the same
transaction. Business rules, diffs, versions and idempotency therefore stay identical to
the single-tenant backend, so the contracts and the shadow oracle apply as they are.

The company and actor are fixed by the server when the transport is built. No tool
argument can name a tenant.
ponytail: loads all of a company's tickets per call; load by ticket id past ~1k tickets.
"""

from __future__ import annotations

import inspect
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Connection

from agent.mcp_client import discover_methods, parse_envelope, schema_for
from backend import db as sqlite_db
from backend.helpdesk_service import HelpdeskService
from server.db import one, q, session

CORE = {
    "open": "open", "triaged": "open", "reopened": "open",
    "assigned": "in_progress", "in_progress": "in_progress", "waiting_for_user": "in_progress", "pending_approval": "in_progress",
    "resolved": "resolved", "closed": "closed",
}


def product_status(method: str, before: str | None, after: str) -> str:
    """Core (VEP) status -> product status. Documented in docs/platform.md."""
    if after == "in_progress" and before == "resolved":
        return "reopened" if method == "reopen" else "in_progress"
    if after == "in_progress" and method == "assign_ticket":
        return "assigned"
    return after


def ecode(n: int) -> str:
    return f"E-{n:03d}"


def tcode(n: int) -> str:
    return f"T-{n:04d}"


def changes(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for table in ("engineers", "tickets", "comments", "oncall_slots"):
        old = {r["id"]: r for r in before[table]}
        new = {r["id"]: r for r in after[table]}
        if set(old) - set(new) or (table != "tickets" and any(old[k] != new[k] for k in old)):
            raise RuntimeError(f"unmapped change to {table}")  # no tool deletes or edits these
        for key, row in new.items():
            changed = {f: [old.get(key, {}).get(f), v] for f, v in row.items() if f != "id" and old.get(key, {}).get(f) != v}
            if changed:
                out.append({"op": "update" if key in old else "insert", "table": table, "key": key, "changes": changed})
    return out


class TenantTransport:
    def __init__(self, company_id: str, user_id: str) -> None:
        self.company_id, self.user_id = company_id, user_id
        self.methods = discover_methods(HelpdeskService)

    def list_tools(self) -> list[dict[str, Any]]:
        return [{"name": n, "description": inspect.getdoc(f) or "", "inputSchema": schema_for(f)} for n, f in sorted(self.methods.items())]

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        fn = self.methods.get(tool)
        if fn is None:
            return {"ok": False, "error": {"code": "UNKNOWN_TOOL", "message": tool}}
        with session(self.user_id) as c, tempfile.TemporaryDirectory() as tmp:
            # one writer per company: ids, overlaps and versions are checked against what we write
            q(c, "select pg_advisory_xact_lock(hashtext(:c))", c=self.company_id)
            path = Path(tmp) / "tenant.db"
            key = args.get("idempotency_key")
            self._load(c, path, key)
            with sqlite_db.connect(path) as db:
                before = sqlite_db.dump_state(db)
            token = sqlite_db.DB_OVERRIDE.set(path)
            try:
                env = parse_envelope([fn(**args)])
            except TypeError as e:
                return {"ok": False, "error": {"code": "INVALID_ARGUMENTS", "message": str(e)}}
            finally:
                sqlite_db.DB_OVERRIDE.reset(token)
            if env.get("ok") and env.get("dry_run") is False and not env.get("idempotent_replay"):
                # persist what the backend DID, not what it reported: an unreported change must reach
                # Postgres so the oracle and postconditions can see it and compensate
                with sqlite_db.connect(path) as db:
                    self._save(c, tool, changes(before, sqlite_db.dump_state(db)))
                if key:
                    with sqlite_db.connect(path) as s:
                        r = s.execute("select * from idempotency where key = ?", (key,)).fetchone()
                    q(c, "insert into idempotency_keys (company_id, key, method, args_hash, response) values (:c, :k, :m, :h, :r)",
                      c=self.company_id, k=key, m=r["method"], h=r["args_hash"], r=r["response"])
            return env

    def _load(self, c: Connection, path: Path, key: str | None) -> None:
        cid = self.company_id
        with sqlite_db.connect(path) as s:
            for e in q(c, """select m.engineer_no n, coalesce(nullif(p.full_name, ''), p.email) name, p.email, m.available
                             from company_members m join profiles p on p.id = m.user_id
                             where m.company_id = :c and m.engineer_no is not null""", c=cid):
                s.execute("insert into engineers values (?, ?, ?, '', ?)", (ecode(e["n"]), e["name"], e["email"], int(e["available"])))
            for t in q(c, """select t.*, m.engineer_no from tickets t left join company_members m on m.id = t.assignee_id
                             where t.company_id = :c""", c=cid):
                s.execute("insert into tickets values (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    tcode(t["number"]), t["title"], t["description"], t["priority"], CORE[t["status"]], t["requester"],
                    ecode(t["engineer_no"]) if t["engineer_no"] else None, t["created_at"].isoformat(), t["updated_at"].isoformat()))
            for m in q(c, """select c.number, t.number tn, c.author, c.body, c.created_at from ticket_comments c
                             join tickets t on t.id = c.ticket_id where c.company_id = :c and not c.internal""", c=cid):
                s.execute("insert into comments values (?, ?, ?, ?, ?)", (m["number"], tcode(m["tn"]), m["author"], m["body"], m["created_at"].isoformat()))
            for o in q(c, """select o.number, m.engineer_no n, o.start_at, o.end_at from oncall_slots o
                             join company_members m on m.id = o.member_id where o.company_id = :c""", c=cid):
                s.execute("insert into oncall_slots values (?, ?, ?, ?)", (o["number"], ecode(o["n"]), o["start_at"], o["end_at"]))
            if key and (r := one(c, "select * from idempotency_keys where company_id = :c and key = :k", c=cid, k=key)):
                s.execute("insert into idempotency values (?, ?, ?, ?)", (key, r["method"], r["args_hash"], r["response"]))

    def _member(self, c: Connection, code: str | None) -> str | None:
        if code is None:
            return None
        r = one(c, "select id from company_members where company_id = :c and engineer_no = :n", c=self.company_id, n=int(code[2:]))
        return str(r["id"]) if r else None

    def _save(self, c: Connection, tool: str, diff: list[dict[str, Any]]) -> None:
        cid = self.company_id
        for d in diff:
            new = {k: v[1] for k, v in d["changes"].items()}
            if d["table"] == "tickets" and d["op"] == "insert":
                number = int(d["key"][2:])
                row = one(c, """insert into tickets (company_id, number, title, description, priority, status, requester, requester_id, sla_due_at)
                    values (:c, :n, :title, :description, :priority, :status, :requester, :u,
                      now() + make_interval(hours => (select hours from sla_policies where company_id = :c and priority = :priority)))
                    returning id""", c=cid, n=number, u=self.user_id, **{k: new[k] for k in ("title", "description", "priority", "status", "requester")})
                assert row
                self._history(c, row["id"], "Ticket created")
            elif d["table"] == "tickets":
                t = one(c, "select id, status from tickets where company_id = :c and number = :n for update", c=cid, n=int(d["key"][2:]))
                assert t
                status = product_status(tool, CORE[t["status"]], new["status"]) if "status" in new else t["status"]
                member = self._member(c, new.get("assignee"))
                q(c, """update tickets set status = :s, assignee_id = case when :set_a then cast(:a as uuid) else assignee_id end,
                        lock_version = lock_version + 1, updated_at = now() where id = :id""",
                  s=status, set_a="assignee" in new, a=member, id=t["id"])
                if "assignee" in new and member:
                    q(c, "insert into ticket_assignments (company_id, ticket_id, member_id) values (:c, :t, :m)", c=cid, t=t["id"], m=member)
                self._history(c, t["id"], "; ".join(f"{k}: {v[0]} -> {v[1]}" for k, v in d["changes"].items()))
            elif d["table"] == "comments":
                t = one(c, "select id from tickets where company_id = :c and number = :n", c=cid, n=int(new["ticket_id"][2:]))
                assert t
                # internal notes are not loaded into the tool view, so number from the real table
                q(c, """insert into ticket_comments (company_id, ticket_id, number, author, body)
                        values (:c, :t, greatest(:n, tw_next_comment(:c)), :a, :b)""",
                  c=cid, t=t["id"], n=d["key"], a=new["author"], b=new["body"])
                q(c, "update tickets set lock_version = lock_version + 1, updated_at = now() where id = :id", id=t["id"])
                self._history(c, t["id"], f"Comment by {new['author']}")
            elif d["table"] == "oncall_slots":
                q(c, "insert into oncall_slots (company_id, number, member_id, start_at, end_at) values (:c, :n, :m, :s, :e)",
                  c=cid, n=d["key"], m=self._member(c, new["engineer_id"]), s=new["start_at"], e=new["end_at"])
            else:
                raise RuntimeError(f"unmapped diff table {d['table']!r}")  # never drop a write silently

    def _history(self, c: Connection, ticket_id: Any, event: str) -> None:
        q(c, "insert into ticket_history (company_id, ticket_id, actor_id, event) values (:c, :t, :u, :e)",
          c=self.company_id, t=ticket_id, u=self.user_id, e=event)
