"""AEGIS control plane, inside Twicewrit: same sign-in, companies, roles and row level security.
Gateways authenticate with a per-application key; only its hash is stored."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.engine import Connection

from aegis import anomaly, policy
from server.app import Member
from server.db import database_url, engine, one, q, session

router = APIRouter()
BASE = "/companies/{company_id}/aegis"
RETENTION_DAYS = 30


def audit(c: Connection, m: Member, action: str, detail: str) -> None:
    q(c, "insert into aegis_audit (company_id, actor_id, action, detail) values (:c, :u, :a, :d)", c=m.company_id, u=m.user.id, a=action, d=detail[:500])


def latest(c: Connection, app_id: str) -> dict[str, Any]:
    row = one(c, "select version, config from aegis_policies where app_id = :a order by version desc limit 1", a=app_id)
    assert row
    return row


def own_app(c: Connection, company_id: str, app_id: uuid.UUID) -> str:
    if not one(c, "select 1 as x from aegis_apps where company_id = :c and id = :a", c=company_id, a=str(app_id)):
        raise HTTPException(404, "no such application")
    return str(app_id)


def save_policy(c: Connection, m: Member, app_id: str, config: dict[str, Any], note: str) -> int:
    try:
        clean = policy.validate(config)
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(422, str(e)) from e
    q(c, "select pg_advisory_xact_lock(hashtext('aegis:' || :a))", a=app_id)
    row = one(c, """insert into aegis_policies (company_id, app_id, version, config, note, created_by)
        values (:c, :a, (select coalesce(max(version), 0) + 1 from aegis_policies where app_id = :a), cast(:j as jsonb), :n, :u)
        returning version""", c=m.company_id, a=app_id, j=json.dumps(clean), n=note[:200], u=m.user.id)
    assert row
    audit(c, m, "policy.deployed", f"version {row['version']}: {note}")
    return int(row["version"])


# --------------------------------------------------------------------------- people


class NewApp(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    environment: Literal["development", "staging", "production"] = "development"
    origin_url: str = Field(max_length=300, pattern=r"^https?://[^\s@/]+(:\d+)?/?$")


@router.get(BASE + "/apps")
def apps(m: Member) -> list[dict[str, Any]]:
    m.need("aegis.read")
    with session(m.user.id) as c:
        return q(c, """select a.id, a.name, a.environment, a.origin_url, a.status, a.last_seen_at,
            coalesce(a.last_seen_at > now() - interval '15 seconds', false) as online, p.version, p.config
            from aegis_apps a join lateral (select version, config from aegis_policies where app_id = a.id order by version desc limit 1) p on true
            where a.company_id = :c order by a.name""", c=m.company_id)


@router.post(BASE + "/apps", status_code=201)
def register(body: NewApp, m: Member) -> dict[str, str]:
    """The address is only recorded: this server never connects to it, so it cannot be used to probe our network."""
    m.need("aegis.manage")
    key = "aegis_" + secrets.token_urlsafe(32)
    with session(m.user.id) as c:
        row = one(c, """insert into aegis_apps (company_id, name, environment, origin_url, key_hash)
            values (:c, :n, :e, :o, :k) returning id""", c=m.company_id, n=body.name, e=body.environment, o=body.origin_url,
            k=hashlib.sha256(key.encode()).hexdigest())
        assert row
        save_policy(c, m, str(row["id"]), {}, "initial: monitoring only")
        audit(c, m, "application.registered", body.name)
    return {"id": str(row["id"]), "gateway_key": key}  # shown once


@router.delete(BASE + "/apps/{app_id}")
def remove(app_id: uuid.UUID, m: Member) -> dict[str, bool]:
    """Revokes the gateway key and deletes this application's policies, events and incidents."""
    m.need("aegis.manage")
    with session(m.user.id) as c:
        own_app(c, m.company_id, app_id)
        q(c, "delete from aegis_apps where id = :a", a=str(app_id))
        audit(c, m, "application.removed", str(app_id))
    return {"ok": True}


class PolicyChange(BaseModel):
    config: dict[str, Any]
    note: str = Field("", max_length=200)


@router.put(BASE + "/apps/{app_id}/policy")
def deploy_policy(app_id: uuid.UUID, body: PolicyChange, m: Member) -> dict[str, int]:
    m.need("aegis.manage")
    with session(m.user.id) as c:
        return {"version": save_policy(c, m, own_app(c, m.company_id, app_id), body.config, body.note)}


@router.get(BASE + "/apps/{app_id}/versions")
def versions(app_id: uuid.UUID, m: Member) -> list[dict[str, Any]]:
    m.need("aegis.read")
    with session(m.user.id) as c:
        return q(c, "select version, note, config, created_at from aegis_policies where company_id = :c and app_id = :a order by version desc limit 50",
                 c=m.company_id, a=str(app_id))


@router.post(BASE + "/apps/{app_id}/rollback/{version}")
def rollback(app_id: uuid.UUID, version: int, m: Member) -> dict[str, int]:
    m.need("aegis.manage")
    with session(m.user.id) as c:
        row = one(c, "select config from aegis_policies where company_id = :c and app_id = :a and version = :v", c=m.company_id, a=str(app_id), v=version)
        if not row:
            raise HTTPException(404, "no such version")
        return {"version": save_policy(c, m, str(app_id), row["config"], f"rolled back to version {version}")}


@router.post(BASE + "/apps/{app_id}/simulate")
def simulate(app_id: uuid.UUID, body: PolicyChange, m: Member) -> dict[str, Any]:
    """Re-decide recorded requests under a draft. Changes nothing."""
    m.need("aegis.read")
    try:
        draft = policy.validate(body.config)
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(422, str(e)) from e
    with session(m.user.id) as c:
        rows = q(c, """select action, signals, method, route, credentials from aegis_events
            where company_id = :c and app_id = :a and kind = 'traffic' order by ts desc limit 2000""", c=m.company_id, a=str(app_id))
    before: dict[str, int] = {}
    after: dict[str, int] = {}
    changed = 0
    for r in rows:  # history-based risk and blocks are not replayed: this compares the rules on each request's own signals
        d = policy.decide(draft, r["signals"], method=r["method"], path=r["route"], credentials=r["credentials"])
        before[r["action"]] = before.get(r["action"], 0) + 1
        after[d["action"]] = after.get(d["action"], 0) + 1
        changed += d["action"] != r["action"]
    return {"requests": len(rows), "changed": changed, "recorded": before, "with_draft": after}


@router.get(BASE + "/overview")
def overview(m: Member) -> dict[str, Any]:
    m.need("aegis.read")
    with session(m.user.id) as c:
        totals = one(c, """select count(*) as requests, count(*) filter (where destination = 'origin') as allowed,
            count(*) filter (where action = 'DENY' and enforced) as denied,
            count(*) filter (where action in ('CHALLENGE','REAUTHENTICATE','RATE_LIMIT') and enforced) as challenged,
            count(*) filter (where destination = 'decoy') as decoyed, count(*) filter (where simulated) as simulated,
            percentile_cont(0.95) within group (order by latency_ms) filter (where destination = 'origin') as origin_p95_ms
            from aegis_events where company_id = :c and kind = 'traffic' and ts > now() - interval '24 hours'""", c=m.company_id)
        events = q(c, """select e.decision, e.ts, a.name as app, e.client, e.method, e.route, e.score, e.action, e.enforced, e.destination,
            e.status, e.latency_ms, e.reasons, e.policy_version, e.simulated from aegis_events e join aegis_apps a on a.id = e.app_id
            where e.company_id = :c and e.kind = 'traffic' order by e.ts desc limit 100""", c=m.company_id)
        lifecycle = q(c, """select e.ts, e.kind, a.name as app from aegis_events e join aegis_apps a on a.id = e.app_id
            where e.company_id = :c and e.kind <> 'traffic' order by e.ts desc limit 20""", c=m.company_id)
    return {"totals": totals, "events": events, "lifecycle": lifecycle, "explain": policy.EXPLAIN}


@router.get(BASE + "/anomalies")
def anomalies(m: Member) -> list[dict[str, Any]]:
    """Computed when asked, from the last 24 hours of events. Advisory: nothing is enforced from this."""
    m.need("aegis.read")
    out = []
    with session(m.user.id) as c:
        now = one(c, "select floor(extract(epoch from now()) / 60)::bigint as m")
        assert now
        for app in q(c, "select id, name from aegis_apps where company_id = :c order by name", c=m.company_id):
            rows = q(c, """select floor(extract(epoch from ts) / 60)::bigint as minute, count(*) as requests, count(distinct client) as clients,
                count(*) filter (where score >= 25) as suspicious, count(*) filter (where status >= 500) as errors, bool_or(simulated) as simulated
                from aegis_events where app_id = :a and kind = 'traffic' and ts > now() - interval '24 hours' group by 1""", a=app["id"])
            buckets = {int(r["minute"]): r for r in rows}
            busy = q(c, """select client, count(*) as n from aegis_events where app_id = :a and kind = 'traffic'
                and ts > now() - interval '1 hour' group by client""", a=app["id"])
            out.append({"app": app["name"], "minutes_of_history": int(now["m"]) - min(buckets) if buckets else 0,
                        "needed": anomaly.MIN_HISTORY, "simulated": any(r["simulated"] for r in rows),
                        "unusual": [{**x, "at": datetime.fromtimestamp(x["minute"] * 60, UTC)} for x in anomaly.series(buckets, int(now["m"]))][::-1][:50],
                        "clients": anomaly.outliers({r["client"]: int(r["n"]) for r in busy})[:10]})
    return out


@router.get(BASE + "/incidents")
def incidents(m: Member) -> list[dict[str, Any]]:
    m.need("aegis.read")
    with session(m.user.id) as c:
        return q(c, """select i.id, i.app_id, a.name as app, i.client, i.title, i.severity, i.status, i.note, i.events, i.simulated,
            i.first_seen, i.last_seen, coalesce(nullif(p.full_name,''), p.email) as assignee,
            exists (select 1 from aegis_blocks b where b.app_id = i.app_id and b.client = i.client and b.until > now()) as blocked
            from aegis_incidents i join aegis_apps a on a.id = i.app_id left join profiles p on p.id = i.assignee_id
            where i.company_id = :c order by i.status = 'resolved', i.last_seen desc limit 200""", c=m.company_id)


class IncidentChange(BaseModel):
    action: Literal["assign_to_me", "resolve", "block", "unblock"]
    note: str = Field("", max_length=1000)
    minutes: int = Field(60, ge=1, le=24 * 60)  # containment is always temporary


@router.post(BASE + "/incidents/{incident_id}")
def change_incident(incident_id: uuid.UUID, body: IncidentChange, m: Member) -> dict[str, bool]:
    m.need("aegis.manage")
    with session(m.user.id) as c:
        i = one(c, "select app_id, client, status from aegis_incidents where company_id = :c and id = :i for update", c=m.company_id, i=str(incident_id))
        if not i:
            raise HTTPException(404, "no such incident")
        if body.action == "assign_to_me" and i["status"] != "resolved":
            q(c, "update aegis_incidents set status = 'assigned', assignee_id = :u where id = :i", u=m.user.id, i=str(incident_id))
        elif body.action == "resolve":
            q(c, "update aegis_incidents set status = 'resolved', note = :n where id = :i", n=body.note, i=str(incident_id))
        elif body.action == "block":
            q(c, """insert into aegis_blocks (company_id, app_id, client, until, created_by) values (:c, :a, :cl, now() + make_interval(mins => :m), :u)
                on conflict (app_id, client) do update set until = excluded.until""", c=m.company_id, a=i["app_id"], cl=i["client"], m=body.minutes, u=m.user.id)
        elif body.action == "unblock":
            q(c, "delete from aegis_blocks where app_id = :a and client = :cl", a=i["app_id"], cl=i["client"])
        audit(c, m, f"incident.{body.action}", str(incident_id))
    return {"ok": True}


@router.get(BASE + "/audit")
def audit_log(m: Member) -> list[dict[str, Any]]:
    m.need("aegis.read")
    with session(m.user.id) as c:
        return q(c, """select a.created_at, a.action, a.detail, coalesce(nullif(p.full_name,''), p.email) as who
            from aegis_audit a left join profiles p on p.id = a.actor_id where a.company_id = :c order by a.id desc limit 50""", c=m.company_id)


# --------------------------------------------------------------------------- gateways


def gateway_app(authorization: str) -> dict[str, Any]:
    key = authorization.removeprefix("Bearer ").strip()
    with engine(database_url()).begin() as c:  # system connection; the key alone selects exactly one application
        row = one(c, "select id, company_id from aegis_apps where key_hash = :k", k=hashlib.sha256(key.encode()).hexdigest()) if key.startswith("aegis_") else None
    if not row:
        raise HTTPException(401, "unknown gateway")
    return row


@router.get("/aegis/gateway/config")
def gateway_config(authorization: Annotated[str, Header()] = "") -> dict[str, Any]:
    app = gateway_app(authorization)
    with engine(database_url()).begin() as c:
        p = latest(c, str(app["id"]))
        blocks = q(c, "select client, extract(epoch from until) as until from aegis_blocks where app_id = :a and until > now()", a=app["id"])
    return {"version": p["version"], "config": p["config"], "blocks": [{"client": b["client"], "until": float(b["until"])} for b in blocks]}


class Event(BaseModel):
    decision: str = Field(max_length=64)
    ts: float
    kind: Literal["traffic", "rotation.completed", "rotation.failed", "workload.replaced"] = "traffic"
    client: str = Field("", max_length=64)
    method: str = Field("", max_length=10)
    route: str = Field("", max_length=200)
    score: int = Field(0, ge=0, le=100)
    action: str = Field("", max_length=20)
    enforced: bool = False
    destination: str = Field("", max_length=10)
    status: int | None = None
    latency_ms: float | None = None
    reasons: list[str] = Field(default_factory=list, max_length=20)
    signals: list[str] = Field(default_factory=list, max_length=20)
    policy_version: int = 0
    credentials: bool = False
    simulated: bool = False


class Batch(BaseModel):
    events: list[Event] = Field(max_length=500)
    status: dict[str, Any] = Field(default_factory=dict)


@router.post("/aegis/gateway/events")
def gateway_events(body: Batch, authorization: Annotated[str, Header()] = "") -> dict[str, int]:
    app = gateway_app(authorization)
    ids = {"c": app["company_id"], "a": app["id"]}
    stored = 0
    with engine(database_url()).begin() as c:
        q(c, "update aegis_apps set last_seen_at = now(), status = cast(:s as jsonb) where id = :a", s=json.dumps(body.status)[:4000], a=app["id"])
        for e in body.events:
            row = {**e.model_dump(), **ids, "ts": datetime.fromtimestamp(e.ts, UTC), "reasons": json.dumps(e.reasons), "signals": json.dumps(e.signals)}
            new = one(c, """insert into aegis_events (company_id, app_id, decision, ts, kind, client, method, route, score, action, enforced,
                destination, status, latency_ms, reasons, signals, policy_version, credentials, simulated)
                values (:c, :a, :decision, :ts, :kind, :client, :method, :route, :score, :action, :enforced, :destination, :status, :latency_ms,
                cast(:reasons as jsonb), cast(:signals as jsonb), :policy_version, :credentials, :simulated)
                on conflict do nothing returning 1 as x""", **row)
            if not new:
                continue  # a resent batch must not count twice
            stored += 1
            if e.kind == "traffic" and e.score >= 75:  # one open incident per client, however many requests
                q(c, """insert into aegis_incidents (company_id, app_id, client, title, severity, events, simulated)
                    values (:c, :a, :cl, :t, :s, 1, :sim)
                    on conflict (app_id, client) where status <> 'resolved' do update set events = aegis_incidents.events + 1, last_seen = now(),
                      severity = case when :s = 'critical' then 'critical' else aegis_incidents.severity end""",
                  **ids, cl=e.client, t=policy.EXPLAIN.get(e.reasons[0] if e.reasons else "", "high risk activity"),
                  s="critical" if e.score >= 90 else "high", sim=e.simulated)
        q(c, "delete from aegis_events where app_id = :a and ts < now() - make_interval(days => :d)", a=app["id"], d=RETENTION_DAYS)
    return {"stored": stored}
