"""Scheduled consistency and asset checks. Fixed rules, no model, no fixes: each problem
becomes a pending finding that an admin turns into a ticket, or rejects."""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
import ssl
import tempfile
import threading
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from server import selfcheck
from server.db import database_url, engine, one, q
from server.service import one_execution_at_a_time
from vep.ledger import verify_chain

Finding = tuple[str, str, str, str, str]  # fingerprint, category, severity, title, detail
WARN_DAYS, REVIEW_DAYS = 30, 90


def check_url(url: str) -> list[tuple[str, str, str]]:
    """(rule, severity, detail) for one registered address. One HEAD request, nothing intrusive.
    Only public addresses unless TW_SCAN_PRIVATE=1, so a tenant cannot probe our own network;
    we connect to the address we checked, and never follow redirects."""
    u = urlsplit(url)
    host, secure = u.hostname or "", u.scheme == "https"
    try:
        port = u.port or (443 if secure else 80)
        ip = str(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0])
    except (OSError, ValueError):
        return [("unreachable", "high", f"{host} could not be resolved")]
    if os.environ.get("TW_SCAN_PRIVATE") != "1" and not ipaddress.ip_address(ip).is_global:
        return []  # not checked; the report says so
    out: list[tuple[str, str, str]] = []
    try:
        with socket.create_connection((ip, port), timeout=5) as raw:
            s = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if secure else raw
            if isinstance(s, ssl.SSLSocket) and (cert := s.getpeercert()):
                days = int((ssl.cert_time_to_seconds(str(cert["notAfter"])) - datetime.now(UTC).timestamp()) // 86400)
                if days < WARN_DAYS:
                    out.append(("cert-expiring", "high", f"TLS certificate expires in {days} days"))
            s.sendall(f"HEAD {u.path or '/'} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: twicewrit-scan\r\nConnection: close\r\n\r\n".encode())
            head = s.recv(8192).decode("latin-1").lower()
    except ssl.SSLCertVerificationError as e:
        return [("cert-invalid", "critical", f"TLS certificate is not valid: {e.verify_message}")]
    except OSError as e:
        return [("unreachable", "high", f"no response from {host}:{port} ({type(e).__name__})")]
    status = head.split(" ", 2)[1] if head.startswith("http/") else ""
    if not status or status.startswith("5"):
        out.append(("server-error", "high", f"server answered {status or 'nothing'}"))
    if not secure:
        out.append(("no-https", "medium", "address does not use HTTPS"))
    elif "strict-transport-security:" not in head:
        out.append(("no-hsts", "low", "no Strict-Transport-Security header"))
    return out


def asset_findings(asset: dict[str, Any], today: date) -> list[Finding]:
    name, key = asset["name"], f"asset:{asset['id']}"
    out: list[Finding] = []

    def add(rule: str, severity: str, detail: str) -> None:
        out.append((f"{key}:{rule}", asset["kind"], severity, f"{name}: {rule.replace('-', ' ')}", detail))

    if asset["expires_on"] and (days := (asset["expires_on"] - today).days) < WARN_DAYS:
        add("expiry", "critical" if days < 0 else "high", f"expires on {asset['expires_on']} ({days} days)")
    if not asset["owner"]:
        add("no-owner", "low", "nobody is recorded as responsible")
    if not asset["reviewed_on"] or (today - asset["reviewed_on"]).days > REVIEW_DAYS:
        add("review-due", "medium", f"not reviewed in the last {REVIEW_DAYS} days")
    if asset["url"]:
        for rule, severity, detail in check_url(asset["url"]):
            add(rule, severity, detail)
    return out


def collect(company_id: str) -> list[Finding]:
    with engine(database_url()).begin() as c:  # system read, always filtered by company
        chain = [r["entry"] for r in q(c, "select entry from audit_ledger where company_id = :c order by seq", c=company_id)]
        unavailable = q(c, """select t.number, coalesce(nullif(p.full_name,''), p.email) as who from tickets t
            join company_members m on m.id = t.assignee_id join profiles p on p.id = m.user_id
            where t.company_id = :c and not m.available and t.status not in ('resolved','closed')""", c=company_id)
        late = q(c, "select number, title, priority from tickets where company_id = :c and sla_due_at < now() and status not in ('resolved','closed')", c=company_id)
        untracked = q(c, """select t.number from tickets t where t.company_id = :c and t.updated_at > interval '5 seconds' +
            coalesce((select max(h.created_at) from ticket_history h where h.ticket_id = t.id), t.created_at)""", c=company_id)
        assets = q(c, "select * from assets where company_id = :c", c=company_id)
    found: list[Finding] = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "chain.jsonl"
        path.write_text("".join(line + "\n" for line in chain))
        ok, problems = verify_chain(path) if chain else (True, [])
    if not ok:  # covers both a broken hash chain and a change with no recorded outcome
        found.append(("ledger", "integrity", "critical", "Verification ledger has problems", "; ".join(problems[:5])))
    found += [(f"unavailable:{r['number']}", "workload", "medium", f"T-{r['number']:04d} is assigned to an unavailable engineer", f"assigned to {r['who']}") for r in unavailable]
    found += [(f"sla:{r['number']}", "sla", "high" if r["priority"] in ("high", "critical") else "medium", f"T-{r['number']:04d} is past its SLA", r["title"]) for r in late]
    found += [(f"untracked:{r['number']}", "integrity", "high", f"T-{r['number']:04d} changed without a history record", "the ticket is newer than its last history entry") for r in untracked]
    today = date.today()
    for a in assets:
        found += asset_findings(a, today)
    return found + selfcheck.company(company_id) + selfcheck.host()


def scan(company_id: str) -> dict[str, int]:
    with one_execution_at_a_time(company_id):  # never read a half-finished change
        found = collect(company_id)
        new = 0
        with engine(database_url()).begin() as c:
            for fp, category, severity, title, detail in found:
                # raised again only if it had gone away, or its ticket was finished and it is still there
                row = one(c, """insert into findings as f (company_id, fingerprint, category, severity, title, detail)
                    values (:c, :fp, :k, :s, :t, :d)
                    on conflict (company_id, fingerprint) do update set last_seen = now(), severity = :s, title = :t, detail = :d,
                      status = case when f.status = 'resolved' or (f.status = 'approved' and exists (select 1 from tickets x
                        where x.company_id = :c and x.number = f.ticket_number and x.status in ('resolved','closed'))) then 'pending' else f.status end
                    returning (xmax = 0) as inserted""", c=company_id, fp=fp, k=category, s=severity, t=title[:200], d=detail[:2000])
                new += bool(row and row["inserted"])
            c.execute(text("update findings set status = 'resolved' where company_id = :c and status <> 'resolved' and not fingerprint = any(:f)"),
                      {"c": company_id, "f": [f[0] for f in found]})
            q(c, "insert into scan_runs (company_id, found, new) values (:c, :f, :n)", c=company_id, f=len(found), n=new)
    return {"found": len(found), "new": new}


def start_schedule(stop: threading.Event) -> None:
    """Scan every company every TW_SCAN_MINUTES (default 60, 0 turns it off)."""
    minutes = float(os.environ.get("TW_SCAN_MINUTES", "60"))
    if minutes <= 0:
        return

    def loop() -> None:
        while not stop.is_set():
            try:
                with engine(database_url()).connect() as c:
                    companies = [str(r["id"]) for r in q(c, "select id from companies")]
                for company in companies:
                    scan(company)
            except Exception:  # keep the schedule alive; the failure is logged and retried next time
                logging.getLogger(__name__).exception("scheduled scan failed")
            stop.wait(minutes * 60)

    threading.Thread(target=loop, name="twicewrit-scan", daemon=True).start()
