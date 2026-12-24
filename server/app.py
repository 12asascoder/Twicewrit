"""Twicewrit API.  uvicorn server.app:app --port 8000

company_id comes from the URL and is only ever honoured after the signed-in user's
membership in it has been read from the database.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.exc import DBAPIError

from server import auth, scan, service
from server.db import one, q, session
from server.ledger import PgLedger
from server.permissions import can, permissions
from server.tools import CORE, ecode, tcode
from vep.contracts import REGISTRY

load_dotenv()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    stop = threading.Event()
    scan.start_schedule(stop)
    yield
    stop.set()


app = FastAPI(title="Twicewrit API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("TW_WEB_ORIGIN", "http://localhost:3000").split(","),
                   allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])


@app.exception_handler(DBAPIError)
def db_error(_: Request, e: DBAPIError) -> JSONResponse:
    code = getattr(e.orig, "sqlstate", "") or ""
    if code == "42501":
        return JSONResponse({"detail": "not permitted"}, 403)
    if code.startswith("23") or code.startswith("22"):
        return JSONResponse({"detail": "invalid or duplicate value"}, 409)
    return JSONResponse({"detail": "database error"}, 500)


@app.exception_handler(service.Refused)
def refused(_: Request, e: service.Refused) -> JSONResponse:
    return JSONResponse({"detail": str(e)}, e.status)


# --------------------------------------------------------------------------- identity


@dataclass
class User:
    id: str
    email: str


def current_user(authorization: Annotated[str, Header()] = "") -> User:
    try:
        claims = auth.verify(authorization.removeprefix("Bearer ").strip())
        user = User(str(uuid.UUID(claims["sub"])), str(claims.get("email", "")))
    except (jwt.PyJWTError, ValueError, KeyError) as e:
        raise HTTPException(401, "sign in required") from e
    with session(user.id) as c:
        q(c, "insert into profiles (id, email, full_name) values (:i, :e, :n) on conflict (id) do update set email = excluded.email",
          i=user.id, e=user.email, n=str((claims.get("user_metadata") or {}).get("full_name", "")))
    return user


Me = Annotated[User, Depends(current_user)]


@dataclass
class Ctx:
    user: User
    company_id: str
    role: str

    def need(self, permission: str) -> None:
        if not can(self.role, permission):
            raise HTTPException(403, f"your role cannot do this ({permission})")


def membership(company_id: uuid.UUID, user: Me) -> Ctx:
    with session(user.id) as c:
        row = one(c, "select tw_role(:c) as role", c=str(company_id))
    if not row or not row["role"]:
        raise HTTPException(404, "no such workspace")  # do not reveal that it exists
    return Ctx(user, str(company_id), row["role"])


Member = Annotated[Ctx, Depends(membership)]


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "demo": auth.demo_enabled()}


@app.post("/auth/demo")
def demo_login() -> dict[str, str]:
    if not auth.demo_enabled():
        raise HTTPException(404)
    from server.seed import DEMO_USER

    return {"token": auth.demo_token(DEMO_USER["id"], DEMO_USER["email"])}


@app.get("/me")
def me(user: Me) -> dict[str, Any]:
    with session(user.id) as c:
        profile = one(c, "select email, full_name, last_company_id from profiles where id = :i", i=user.id)
        companies = q(c, """select co.id, co.name, co.slug, m.role from company_members m join companies co on co.id = m.company_id
                            where m.user_id = :i order by co.name""", i=user.id)
    for co in companies:
        co["permissions"] = permissions(co["role"])
    return {"id": user.id, "profile": profile, "companies": companies, "demo": auth.demo_enabled()}


# --------------------------------------------------------------------------- companies


class NewCompany(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")
    industry: str = Field("", max_length=80)
    size: str = Field("", max_length=40)
    departments: list[str] = Field(default_factory=list, max_length=30)


@app.post("/companies", status_code=201)
def create_company(body: NewCompany, user: Me) -> dict[str, str]:
    with session(user.id) as c:
        row = one(c, "select tw_create_company(:n, :s) as id", n=body.name, s=body.slug)
        assert row
        cid = str(row["id"])
        q(c, "update companies set industry = :i, size = :z where id = :c", i=body.industry, z=body.size, c=cid)
        for name in {d.strip()[:60] for d in body.departments if d.strip()}:
            q(c, "insert into departments (company_id, name) values (:c, :n)", c=cid, n=name)
    return {"id": cid}


@app.put("/companies/{company_id}/active")
def set_active(m: Member) -> dict[str, bool]:
    with session(m.user.id) as c:
        q(c, "update profiles set last_company_id = :c where id = :u", c=m.company_id, u=m.user.id)
    return {"ok": True}


@app.get("/companies/{company_id}/team")
def team(m: Member) -> dict[str, Any]:
    m.need("members.read")
    with session(m.user.id) as c:
        members = q(c, """select cm.id, cm.role, cm.engineer_no, cm.available, coalesce(nullif(p.full_name,''), p.email) as name, p.email
                          from company_members cm join profiles p on p.id = cm.user_id where cm.company_id = :c order by name""", c=m.company_id)
        departments = q(c, "select id, name from departments where company_id = :c order by name", c=m.company_id)
        invitations = q(c, """select id, email, role, expires_at, accepted_at, revoked_at from company_invitations
                              where company_id = :c order by created_at desc""", c=m.company_id) if can(m.role, "members.manage") else []
    for x in members:
        x["code"] = ecode(x["engineer_no"]) if x["engineer_no"] else None
    return {"members": members, "departments": departments, "invitations": invitations}


class Invite(BaseModel):
    email: EmailStr
    role: Literal["admin", "it_manager", "engineer", "employee", "auditor"]
    days: int = Field(7, ge=0, le=30)


@app.post("/companies/{company_id}/invitations", status_code=201)
def invite(body: Invite, m: Member) -> dict[str, str]:
    m.need("members.manage")
    token = secrets.token_urlsafe(32)
    with session(m.user.id) as c:
        q(c, """insert into company_invitations (company_id, email, role, token_hash, invited_by, expires_at)
                values (:c, :e, :r, :h, :u, now() + make_interval(days => :d))""",
          c=m.company_id, e=body.email, r=body.role, h=hashlib.sha256(token.encode()).hexdigest(), u=m.user.id, d=body.days)
    return {"token": token}  # shown once; only its hash is stored


@app.delete("/companies/{company_id}/invitations/{invitation_id}")
def revoke(invitation_id: uuid.UUID, m: Member) -> dict[str, bool]:
    m.need("members.manage")
    with session(m.user.id) as c:
        q(c, "update company_invitations set revoked_at = now() where company_id = :c and id = :i", c=m.company_id, i=str(invitation_id))
    return {"ok": True}


class Accept(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@app.post("/invitations/accept")
def accept(body: Accept, user: Me) -> dict[str, str]:
    with session(user.id) as c:
        row = one(c, "select tw_accept_invitation(:h) as id", h=hashlib.sha256(body.token.encode()).hexdigest())
    assert row
    return {"company_id": str(row["id"])}


class RoleChange(BaseModel):
    role: Literal["owner", "admin", "it_manager", "engineer", "employee", "auditor"]


@app.patch("/companies/{company_id}/members/{member_id}")
def change_role(member_id: uuid.UUID, body: RoleChange, m: Member) -> dict[str, bool]:
    m.need("members.manage")
    with session(m.user.id) as c:
        rows = q(c, """update company_members set role = :r, engineer_no = case
                 when engineer_no is null and :r in ('owner','admin','it_manager','engineer')
                 then (select coalesce(max(engineer_no),0)+1 from company_members where company_id = :c) else engineer_no end
               where company_id = :c and id = :i returning id""", r=body.role, c=m.company_id, i=str(member_id))
    if not rows:
        raise HTTPException(404, "no such member")
    return {"ok": True}


# --------------------------------------------------------------------------- tickets

TICKET_COLUMNS = """t.id, t.number, t.title, t.description, t.priority, t.status, t.requester, t.category, t.sla_due_at,
    t.lock_version, t.created_at, t.updated_at, m.engineer_no, coalesce(nullif(p.full_name,''), p.email) as assignee,
    (t.sla_due_at < now() and t.status not in ('resolved','closed')) as sla_breached"""
TICKET_FROM = "tickets t left join company_members m on m.id = t.assignee_id left join profiles p on p.id = m.user_id"


def shape(t: dict[str, Any]) -> dict[str, Any]:
    t["code"] = tcode(t["number"])
    t["assignee_code"] = ecode(t["engineer_no"]) if t["engineer_no"] else None
    return t


@app.get("/companies/{company_id}/tickets")
def tickets(m: Member, search: str = "", status: str = "", priority: str = "", mine: bool = False,
            sort: Literal["newest", "oldest", "priority", "sla"] = "newest", page: int = 1) -> dict[str, Any]:
    order = {"newest": "t.number desc", "oldest": "t.number", "sla": "t.sla_due_at nulls last",
             "priority": "array_position(array['critical','high','medium','low'], t.priority), t.number desc"}[sort]
    where = """t.company_id = :c and (:s = '' or t.title ilike '%' || :s || '%' or 'T-' || lpad(t.number::text, 4, '0') ilike '%' || :s || '%')
        and (:st = '' or t.status = :st or (:st = 'active' and t.status not in ('resolved','closed'))) and (:p = '' or t.priority = :p)
        and (not :mine or t.requester_id = :u or m.user_id = :u)"""
    args = dict(c=m.company_id, s=search[:200], st=status, p=priority, mine=mine, u=m.user.id)
    with session(m.user.id) as c:
        total = one(c, f"select count(*) as n from {TICKET_FROM} where {where}", **args)
        rows = q(c, f"select {TICKET_COLUMNS} from {TICKET_FROM} where {where} order by {order} limit 25 offset :o", o=(max(page, 1) - 1) * 25, **args)
    assert total
    return {"items": [shape(r) for r in rows], "total": total["n"], "page_size": 25}


def load_ticket(m: Ctx, number: int) -> dict[str, Any]:
    with session(m.user.id) as c:  # row level security hides other companies' and, for employees, other people's tickets
        t = one(c, f"select {TICKET_COLUMNS} from {TICKET_FROM} where t.company_id = :c and t.number = :n", c=m.company_id, n=number)
    if not t:
        raise HTTPException(404, "no such ticket")
    return shape(t)


@app.get("/companies/{company_id}/tickets/{number}")
def ticket(number: int, m: Member) -> dict[str, Any]:
    t = load_ticket(m, number)
    with session(m.user.id) as c:
        t["comments"] = q(c, "select author, body, internal, created_at from ticket_comments where ticket_id = :t order by created_at", t=t["id"])
        t["history"] = q(c, "select event, created_at from ticket_history where ticket_id = :t order by created_at desc", t=t["id"])
    return t


class NewTicket(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    priority: Literal["low", "medium", "high", "critical"] = "medium"


def my_name(m: Ctx) -> str:
    with session(m.user.id) as c:
        r = one(c, "select coalesce(nullif(full_name,''), email) as n from profiles where id = :i", i=m.user.id)
    assert r
    return str(r["n"])


@app.post("/companies/{company_id}/tickets", status_code=201)
def new_ticket(body: NewTicket, m: Member) -> dict[str, Any]:
    m.need("tickets.create")
    args = {**body.model_dump(), "requester": my_name(m)}
    if m.role == "employee":
        return _employee_ticket(m, args)
    return service.execute(m.company_id, m.user.id, m.role, "create_ticket", args, {"title": body.title.strip()})


def _employee_ticket(m: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    """Employees cannot read other tickets, so they cannot run the executor's full-state
    check. Their insert is a plain, row-level-secured write with a history record."""
    with service.one_execution_at_a_time(m.company_id), session(m.user.id) as c:
        q(c, "select pg_advisory_xact_lock(hashtext(:c))", c=m.company_id)
        row = one(c, """insert into tickets (company_id, number, title, description, priority, status, requester, requester_id, sla_due_at)
            values (:c, tw_next_ticket(:c), :title, :description, :priority, 'open', :requester, :u,
              now() + make_interval(hours => (select hours from sla_policies where company_id = :c and priority = :priority)))
            returning id, number""", c=m.company_id, u=m.user.id, **args)
        assert row
        q(c, "insert into ticket_history (company_id, ticket_id, actor_id, event) values (:c, :t, :u, 'Ticket created')", c=m.company_id, t=row["id"], u=m.user.id)
    return {"ok": True, "status": "done", "data": {"id": tcode(row["number"])}}


class Action(BaseModel):
    action: Literal["assign", "status", "comment", "note", "triage", "wait", "reopen"]
    version: int
    value: str = Field("", max_length=4000)


@app.post("/companies/{company_id}/tickets/{number}/actions")
def act(number: int, body: Action, m: Member) -> dict[str, Any]:
    t = load_ticket(m, number)
    if body.version != t["lock_version"]:
        raise HTTPException(409, "this ticket changed; reload it and try again")
    code, core = t["code"], CORE[t["status"]]
    a = body.action
    if a == "assign":
        m.need("tickets.assign")
        intent = {"assignee": body.value}
        return service.execute(m.company_id, m.user.id, m.role, "assign_ticket", {"ticket_id": code, "engineer_id": body.value}, intent)
    if a == "status":
        m.need("tickets.update")
        return service.execute(m.company_id, m.user.id, m.role, "update_ticket_status", {"ticket_id": code, "new_status": body.value}, {"status": body.value})
    if a == "comment" and m.role != "employee":
        m.need("comments.add")
        args = {"ticket_id": code, "author": my_name(m), "body": body.value}
        return service.execute(m.company_id, m.user.id, m.role, "add_comment", args, {"body": body.value.strip()})
    # sub-states inside one core status, internal notes, and employee actions on their own ticket
    with service.one_execution_at_a_time(m.company_id), session(m.user.id) as c:
        if a in ("comment", "note"):
            m.need("comments.internal" if a == "note" else "comments.add")
            if not body.value.strip() or core == "closed":
                raise HTTPException(422, "comment is empty or the ticket is closed")
            q(c, "select pg_advisory_xact_lock(hashtext(:c))", c=m.company_id)
            q(c, """insert into ticket_comments (company_id, ticket_id, number, author, body, internal)
                    values (:c, :t, tw_next_comment(:c), :a, :b, :i)""", c=m.company_id, t=t["id"], a=my_name(m), b=body.value.strip(), i=a == "note")
            status, event = t["status"], "Internal note added" if a == "note" else "Comment added"
        elif a == "triage" and t["status"] in ("open", "reopened"):
            m.need("tickets.update")
            status, event = "triaged", "Triaged"
        elif a == "wait" and core == "in_progress":
            m.need("tickets.update")
            status, event = "waiting_for_user", "Waiting for user"
        elif a == "reopen" and core in ("resolved",):
            m.need("tickets.reopen")
            status, event = "reopened", "Reopen requested"
        else:
            raise HTTPException(422, f"cannot {a} a ticket that is {t['status']}")
        changed = q(c, "update tickets set status = :s, lock_version = lock_version + 1, updated_at = now() where id = :i and lock_version = :v returning id",
                    s=status, i=t["id"], v=body.version)
        if not changed:
            raise HTTPException(409, "this ticket changed; reload it and try again")
        q(c, "insert into ticket_history (company_id, ticket_id, actor_id, event) values (:c, :t, :u, :e)", c=m.company_id, t=t["id"], u=m.user.id, e=event)
    return {"ok": True, "status": "done"}


# --------------------------------------------------------------------------- AI, approvals, audit


class Ask(BaseModel):
    request: str = Field(min_length=1, max_length=1000)


@app.post("/companies/{company_id}/agent")
def agent(body: Ask, m: Member) -> dict[str, Any]:
    m.need("ai.execute")
    with session(m.user.id) as c:
        s = one(c, "select ai_enabled from company_settings where company_id = :c", c=m.company_id)
    if s and not s["ai_enabled"]:
        raise HTTPException(403, "AI actions are turned off for this workspace")
    return service.ask_agent(m.company_id, m.user.id, m.role, body.request)


@app.get("/companies/{company_id}/approvals")
def approvals(m: Member) -> list[dict[str, Any]]:
    m.need("approvals.read")
    with session(m.user.id) as c:
        return q(c, """select a.id, a.method, a.args, a.diff, a.risk, a.expires_at, a.created_at, a.requested_by,
            case when a.status = 'pending' and a.expires_at < now() then 'expired' else a.status end as status,
            coalesce(nullif(p.full_name,''), p.email) as requester
            from approval_requests a join profiles p on p.id = a.requested_by where a.company_id = :c order by a.created_at desc limit 100""", c=m.company_id)


class Decision(BaseModel):
    approve: bool


@app.post("/companies/{company_id}/approvals/{approval_id}")
def decide(approval_id: uuid.UUID, body: Decision, m: Member) -> dict[str, Any]:
    return service.decide(m.company_id, m.user.id, m.role, str(approval_id), body.approve)


@app.get("/companies/{company_id}/executions")
def executions(m: Member) -> list[dict[str, Any]]:
    m.need("approvals.read")
    with session(m.user.id) as c:
        return q(c, """select id, task_id, request, status, outcome, message, duration_ms, created_at,
            (select string_agg(tool, ', ' order by position) from execution_steps s where s.execution_id = e.id) as tools
            from agent_executions e where company_id = :c order by created_at desc limit 100""", c=m.company_id)


@app.get("/companies/{company_id}/ledger")
def ledger(m: Member, task_id: str = "") -> dict[str, Any]:
    m.need("ledger.read")
    chain = PgLedger(m.company_id, m.user.id)
    ok, problems = chain.verify()
    entries = [json.loads(x) for x in chain._lines()]
    if task_id:
        entries = [e for e in entries if e["task_id"] == task_id]
    return {"ok": ok, "problems": problems, "entries": entries[-300:]}


@app.get("/companies/{company_id}/contracts")
def contracts(m: Member) -> list[dict[str, Any]]:
    return [{"tool": k, "mutates": v.mutates, "requires": [x.name for x in getattr(v, "requires", [])],
             "ensures": [x.name for x in getattr(v, "ensures", [])]} for k, v in REGISTRY.items()]


@app.get("/companies/{company_id}/analytics")
def analytics(m: Member) -> dict[str, Any]:
    with session(m.user.id) as c:  # counts are whatever this member is allowed to see
        t = one(c, """select count(*) filter (where status not in ('resolved','closed')) as active,
            count(*) filter (where priority = 'critical' and status not in ('resolved','closed')) as critical,
            count(*) filter (where sla_due_at < now() and status not in ('resolved','closed')) as sla_breaches,
            count(*) as total, avg(extract(epoch from updated_at - created_at) / 3600) filter (where status in ('resolved','closed')) as avg_resolution_hours
            from tickets where company_id = :c""", c=m.company_id)
        by_status = q(c, "select status, count(*) as n from tickets where company_id = :c group by status", c=m.company_id)
        ex = one(c, """select count(*) filter (where outcome = 'verified' or (status = 'done' and outcome is null)) as verified,
            count(*) filter (where status in ('failed','refuse','clarify')) as blocked,
            count(*) filter (where outcome = 'DIVERGENCE') as diverged, count(*) filter (where outcome = 'ESCALATED') as escalated
            from agent_executions where company_id = :c""", c=m.company_id)
        compensated = one(c, "select count(*) as n from audit_ledger where company_id = :c and kind = 'compensation'", c=m.company_id)
        pending = one(c, "select count(*) as n from approval_requests where company_id = :c and status = 'pending' and expires_at > now()", c=m.company_id)
        workload = q(c, f"""select coalesce(nullif(p.full_name,''), p.email, 'Unassigned') as name, count(*) as n from {TICKET_FROM}
            where t.company_id = :c and t.status not in ('resolved','closed') group by 1 order by 2 desc""", c=m.company_id)
    assert t and ex and compensated and pending
    hours = t.pop("avg_resolution_hours")
    return {**t, "avg_resolution_hours": float(hours) if hours is not None else None, "by_status": by_status, **ex,
            "compensated": compensated["n"], "awaiting_approval": pending["n"], "workload": workload}


class Settings(BaseModel):
    approval_rules: list[Literal["close_critical", "close_any", "book_oncall"]]
    ai_enabled: bool


@app.get("/companies/{company_id}/settings")
def get_settings(m: Member) -> dict[str, Any]:
    with session(m.user.id) as c:
        return one(c, "select approval_rules, ai_enabled from company_settings where company_id = :c", c=m.company_id) or {}


@app.put("/companies/{company_id}/settings")
def put_settings(body: Settings, m: Member) -> dict[str, bool]:
    m.need("policies.manage")
    with session(m.user.id) as c:
        q(c, "update company_settings set approval_rules = cast(:r as jsonb), ai_enabled = :a, updated_at = now() where company_id = :c",
          r=json.dumps(body.approval_rules), a=body.ai_enabled, c=m.company_id)
    return {"ok": True}


# --------------------------------------------------------------------------- scan, assets, report


class Asset(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["product", "server", "console", "network", "service", "licence", "process"]
    url: str = Field("", max_length=500, pattern=r"^$|^https?://[^\s@]+$")  # no credentials in addresses
    owner: str = Field("", max_length=120)
    expires_on: date | None = None
    reviewed_on: date | None = None
    notes: str = Field("", max_length=2000)


@app.get("/companies/{company_id}/assets")
def list_assets(m: Member) -> list[dict[str, Any]]:
    m.need("analytics.read")
    with session(m.user.id) as c:
        return q(c, "select * from assets where company_id = :c order by kind, name", c=m.company_id)


@app.post("/companies/{company_id}/assets", status_code=201)
def add_asset(body: Asset, m: Member) -> dict[str, str]:
    m.need("assets.manage")
    with session(m.user.id) as c:
        row = one(c, """insert into assets (company_id, name, kind, url, owner, expires_on, reviewed_on, notes)
            values (:c, :name, :kind, :url, :owner, :expires_on, :reviewed_on, :notes) returning id""", c=m.company_id, **body.model_dump())
    assert row
    return {"id": str(row["id"])}


@app.delete("/companies/{company_id}/assets/{asset_id}")
def remove_asset(asset_id: uuid.UUID, m: Member) -> dict[str, bool]:
    m.need("assets.manage")
    with session(m.user.id) as c:
        q(c, "delete from assets where company_id = :c and id = :i", c=m.company_id, i=str(asset_id))
    return {"ok": True}


@app.post("/companies/{company_id}/scan")
def run_scan(m: Member) -> dict[str, int]:
    m.need("approvals.decide")
    return scan.scan(m.company_id)


@app.get("/companies/{company_id}/findings")
def list_findings(m: Member) -> list[dict[str, Any]]:
    m.need("analytics.read")
    with session(m.user.id) as c:
        return q(c, """select id, category, severity, title, detail, status, ticket_number, first_seen, last_seen from findings
            where company_id = :c order by status <> 'pending', array_position(array['critical','high','medium','low'], severity), first_seen""", c=m.company_id)


class Verdict(BaseModel):
    approve: bool


@app.post("/companies/{company_id}/findings/{finding_id}")
def decide_finding(finding_id: uuid.UUID, body: Verdict, m: Member) -> dict[str, Any]:
    m.need("approvals.decide")
    with session(m.user.id) as c:  # claiming the row first stops a double click making two tickets
        f = one(c, """update findings set status = :s, decided_by = :u where company_id = :c and id = :i and status = 'pending'
            returning severity, title, detail""", s="approved" if body.approve else "rejected", u=m.user.id, c=m.company_id, i=str(finding_id))
    if not f:
        raise HTTPException(409, "this finding is no longer waiting for a decision")
    if not body.approve:
        return {"status": "rejected"}
    args = {"title": f["title"], "description": f"Raised by the system scan. {f['detail']}", "priority": f["severity"], "requester": "System scan"}
    result = service.execute(m.company_id, m.user.id, m.role, "create_ticket", args, {"title": f["title"].strip()})
    number = int(result["data"]["id"].split("-")[1]) if result.get("ok") else None
    with session(m.user.id) as c:
        q(c, "update findings set status = :s, ticket_number = :n where id = :i",
          s="approved" if number else "pending", n=number, i=str(finding_id))
    if not number:
        raise HTTPException(409, result.get("error", {}).get("message", "the ticket was not created"))
    return {"status": "approved", "ticket": result["data"]["id"]}


@app.get("/companies/{company_id}/report")
def report(m: Member) -> dict[str, Any]:
    m.need("analytics.read")
    with session(m.user.id) as c:
        company = one(c, "select name from companies where id = :c", c=m.company_id)
        last = one(c, "select found, new, created_at from scan_runs where company_id = :c order by created_at desc limit 1", c=m.company_id)
    assert company
    ok, problems = PgLedger(m.company_id, m.user.id).verify()
    return {"company": company["name"], "generated_at": datetime.now(UTC), "generated_by": my_name(m), "last_scan": last,
            "stats": analytics(m), "findings": [f for f in list_findings(m) if f["status"] != "resolved"],
            "assets": list_assets(m), "ledger": {"ok": ok, "problems": problems[:5]}}


# AEGIS uses the sign-in and membership checks above, so it is attached last
from server import aegis_api  # noqa: E402

app.include_router(aegis_api.router)
