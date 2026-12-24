"""Twicewrit looking for weaknesses in itself that an attacker could use. Read-only: it reads
its own files, settings and database and lists this machine's listening ports. It sends
nothing to anyone and fixes nothing; findings wait for an admin like every other scan result."""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import stat
import subprocess
from pathlib import Path
from typing import Any

import localauth
from scripts.check_secrets import find as find_secrets
from server.db import database_url, engine, q

ROOT = Path(__file__).resolve().parent.parent
# our ports: web, API, sign-in, databases, gateways, demo app, tool and model servers
PORTS = {3000: "web app", 8000: "API", 8098: "sign-in", 5432: "Postgres", 5433: "Postgres", 8080: "firewall",
         8600: "demo app", 8601: "gateway", 8090: "tool server", 8095: "model server"}
Finding = tuple[str, str, str, str, str]


def _finding(key: str, severity: str, title: str, detail: str) -> Finding:
    return (f"security:{key}", "security", severity, title, detail)


def exposed_ports(lsof_output: str) -> list[Finding]:
    """Services of ours that other machines on the network can connect to."""
    out = {}
    for line in lsof_output.splitlines():
        if m := re.search(r"\sTCP (\S+):(\d+) \(LISTEN\)", line):
            address, port = m.group(1), int(m.group(2))
            if port in PORTS and address not in ("127.0.0.1", "[::1]", "localhost"):
                out[port] = _finding(f"port:{port}", "high", f"The {PORTS[port]} is reachable from the network",
                                     f"port {port} listens on {address}. Bind it to localhost unless other machines must use it.")
    return list(out.values())


def loose_files(root: Path) -> list[Finding]:
    paths = [root / ".env", root / "web" / ".env.local", root / "data" / "auth" / "signing.key", root / "data" / "auth" / "accounts.db",
             *(root / "data" / "aegis").glob("*.pem")]
    found = [_finding(f"mode:{p.relative_to(root)}", "medium", f"{p.name} can be read by other users of this computer",
                      f"run: chmod 600 {p.relative_to(root)}") for p in paths if p.is_file() and stat.S_IMODE(p.stat().st_mode) & 0o077
             and not p.name.endswith("cert.pem")]
    public = root / "web" / "public"
    found += [_finding(f"public:{p.name}", "critical", f"{p.name} is served to anyone who asks", f"move it out of web/public: {p.relative_to(root)}")
              for p in public.rglob("*") if p.is_file() and ((p.name.startswith(".") and p.name != ".DS_Store") or p.suffix in (".env", ".sql", ".pem", ".key", ".db"))]
    return found


def host() -> list[Finding]:
    """This machine and this copy of the code. Off unless TW_HOST_CHECKS=1: every company's
    admins would see the results, which only suits a computer you run yourself."""
    if os.environ.get("TW_HOST_CHECKS") != "1" or os.environ.get("TW_ENV") == "production":
        return []
    found = loose_files(ROOT)
    # where and what kind only: the value itself is never read into a finding
    found += [_finding(f"secret:{hit}", "critical", "A secret is written in the source code", f"{hit}. Remove it and revoke the key.") for hit in find_secrets()]
    if git := shutil.which("git"):
        tracked = subprocess.run([git, "-C", str(ROOT), "ls-files", ".env", "web/.env.local", "data"], capture_output=True, text=True, timeout=10).stdout  # noqa: S603
        found += [_finding(f"tracked:{f}", "critical", f"{f} is committed to git", "anyone with the repository can read it") for f in tracked.split() if not f.endswith(".gitkeep")]
    if lsof := shutil.which("lsof"):
        found += exposed_ports(subprocess.run([lsof, "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True, timeout=20).stdout)  # noqa: S603
    if os.environ.get("TW_DEMO") == "1":
        found.append(_finding("demo", "medium", "Demo sign-in is on", "anyone who can reach the sign-in service gets the demo account without a password. Set TW_DEMO=0 for real use."))
    try:
        with engine(database_url()).connect() as c:
            trust = q(c, "select 1 from pg_hba_file_rules where auth_method = 'trust' limit 1")
    except Exception:  # only a superuser may read this view; not being able to is not a finding
        trust = []
    if trust:
        found.append(_finding("pg-trust", "medium", "Postgres accepts local connections without a password",
                              "any program on this computer can read every company's data. Use scram-sha-256 in pg_hba.conf."))
    return found


def company(company_id: str) -> list[Finding]:
    with engine(database_url()).begin() as c:  # system read, always filtered by company
        admins = q(c, """select p.id, p.email from company_members m join profiles p on p.id = m.user_id
                         where m.company_id = :c and m.role in ('owner','admin')""", c=company_id)
        apps: list[dict[str, Any]] = q(c, """select a.id, a.name, p.config->>'mode' as mode,
            coalesce(a.last_seen_at > now() - interval '1 minute', false) as online from aegis_apps a
            join lateral (select config from aegis_policies where app_id = a.id order by version desc limit 1) p on true
            where a.company_id = :c""", c=company_id)
    found = []
    accounts = localauth.home() / "accounts.db"
    if accounts.exists():
        db = sqlite3.connect(f"file:{accounts}?mode=ro", uri=True)
        try:
            for a in admins:
                uid = str(a["id"])
                local = db.execute("select 1 from accounts where id = ? and demo = 0", (uid,)).fetchone()
                if local and not db.execute("select 1 from totp where account_id = ? and enabled = 1 union select 1 from passkeys where account_id = ?", (uid, uid)).fetchone():
                    found.append(_finding(f"mfa:{uid}", "medium", f"Administrator {a['email']} has no second factor", "add authenticator codes or a passkey under Account security"))
        except sqlite3.OperationalError:
            pass  # an account file from before second factors existed
        finally:
            db.close()
    for app in apps:
        if not app["online"]:
            found.append(_finding(f"gateway:{app['id']}", "high", f"{app['name']}: its gateway is not running", "requests are not being checked, or the application is down"))
        elif app["mode"] != "enforce":
            found.append(_finding(f"monitor:{app['id']}", "low", f"{app['name']}: protection only monitors", "nothing is blocked until the policy is set to enforce"))
    return found
