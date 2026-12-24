"""Decoy firewall: a reverse proxy in front of an application. Standard library only.

    python -m firewall.gate --upstream http://127.0.0.1:8000 --listen 127.0.0.1:8080

A client that trips any layer is flagged for a while. Flagged clients are answered by
decoy.py and never reach the application. Put TLS in front, and make the application
reachable only through this process, or it protects nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import re
import secrets
import sys
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from firewall import decoy

MAX_BODY = 1_000_000
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade",
       "content-length", "x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip"}
TRAPS = re.compile(r"(?i)^/(\.env|\.git|\.aws|\.ssh|wp-admin|wp-login\.php|xmlrpc\.php|phpmyadmin|adminer|server-status|actuator|"
                   r"cgi-bin|backup\.(zip|sql|tar)|dump\.sql|config\.(json|yml|php)|internal)(/|\.|$)")
ATTACKS = re.compile(r"(?i)\.\./|\.\.\\|/etc/passwd|union(\s|/\*.*?\*/)+(all\s+)?select|'\s*or\s+'?\d+'?\s*=\s*'?\d|;\s*drop\s+table|"
                     r"<script\b|javascript:|\$\{jndi:|\b(sleep|pg_sleep|benchmark)\s*\(\s*\d|;\s*(cat|wget|curl)\s|\x00")
SCANNERS = re.compile(r"(?i)sqlmap|nikto|nmap|masscan|zgrab|nuclei|dirbuster|gobuster|wpscan|acunetix")


Answer = tuple[int, list[tuple[str, str]], bytes]


@dataclass
class Policy:
    rate: int = 120  # requests per window
    window: float = 60.0
    failures: int = 8  # 401/403 answers from the application per window
    ban: float = 900.0
    monitor: bool = False  # log what would be caught, but forward everything
    allow: frozenset[str] = frozenset()
    inspect_body: bool = False  # off: ticket text often quotes paths and code


@dataclass
class Gate:
    policy: Policy = field(default_factory=Policy)
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    clock: Any = time.monotonic

    def __post_init__(self) -> None:
        self.log: Any = sys.stdout
        self.log_lock = threading.Lock()
        self.lock = threading.Lock()
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.fails: dict[str, deque[float]] = defaultdict(deque)
        self.flagged: dict[str, tuple[float, str]] = {}  # client -> (until, layer)

    def _count(self, table: dict[str, deque[float]], client: str) -> int:
        now = self.clock()
        if len(table) > 50_000:  # ponytail: in-memory and per process; use a shared store to run several
            table.clear()
        q = table[client]
        q.append(now)
        while q and q[0] <= now - self.policy.window:
            q.popleft()
        return len(q)

    def flag(self, client: str, layer: str) -> None:
        with self.lock:
            self.flagged[client] = (self.clock() + self.policy.ban, layer)

    def judge(self, client: str, path: str, query: str, headers: dict[str, str], body: bytes) -> str | None:
        """The layer that applies to this request, or None to let it through."""
        if client in self.policy.allow:
            return None
        with self.lock:
            over = self._count(self.hits, client) > self.policy.rate
            until, layer = self.flagged.get(client, (0.0, ""))
        if decoy.honeytoken(self.secret, client) in headers.get("authorization", "") + headers.get("x-api-key", ""):
            layer = "credentials"
        elif until > self.clock():
            return layer
        else:
            text = unquote_plus(unquote_plus(f"{path}?{query}"))  # twice: catches double encoding
            if self.policy.inspect_body:
                text += unquote_plus(body.decode("utf-8", "replace"))
            if TRAPS.match(unquote_plus(path)):
                layer = "trap"
            elif SCANNERS.search(headers.get("user-agent", "")):
                layer = "scanner"
            elif ATTACKS.search(text):
                layer = "attack"
            elif over:
                layer = "rate"
            else:
                return None
        self.flag(client, layer)
        return layer

    def act(self, client: str, method: str, path: str, query: str, headers: dict[str, str], body: bytes) -> tuple[Answer | None, Any]:
        """(answer, context). No answer means: forward to the application. Extension point for AEGIS."""
        layer = self.judge(client, path, query, headers, body)
        if not layer:
            return None, None
        with self.log_lock:
            print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "client": client, "layer": layer,
                              "method": method, "path": path[:200], "monitor": self.policy.monitor}), file=self.log, flush=True)
        if self.policy.monitor:
            return None, None
        time.sleep(0.5 if layer in ("rate", "guessing") else 0)  # tarpit
        status, extra, payload = decoy.respond(layer, self.secret, client, path, method)
        return (status, list(extra.items()), payload), None

    def forwarded(self, context: Any, status: int, ms: float) -> None:
        """Called with the application's answer to a forwarded request."""

    def answered(self, client: str, status: int) -> None:
        if status in (401, 403) and client not in self.policy.allow:
            with self.lock:
                guessing = self._count(self.fails, client) >= self.policy.failures
            if guessing:
                self.flag(client, "guessing")


def make_server(listen: tuple[str, int], upstream: str, gate: Gate, *, trust_proxy: bool = False, log: Any = None) -> ThreadingHTTPServer:
    target = urlsplit(upstream)
    gate.log = log or sys.stdout

    class Handler(BaseHTTPRequestHandler):
        timeout = 10  # slow senders are cut off
        server_version, sys_version = "web", ""

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except (ConnectionError, TimeoutError):
                self.close_connection = True

        def log_message(self, *args: Any) -> None:  # our own JSON log instead
            return

        def client(self) -> str:
            # trust_proxy: only the address our own proxy appended (the last one), never what the client claimed
            forwarded = self.headers.get("x-forwarded-for", "") if trust_proxy else ""
            return forwarded.rsplit(",", 1)[-1].strip() or str(self.client_address[0])

        def send(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
            self.send_response(status)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            self.close_connection = True

        def proxy(self) -> None:
            lengths = self.headers.get_all("content-length") or []
            # ambiguous framing is how requests get smuggled past a proxy
            if self.headers.get("transfer-encoding") or len(lengths) > 1 or not all(x.isdigit() for x in lengths):
                return self.send(400, [], b"")
            size = int(lengths[0]) if lengths else 0
            if size > MAX_BODY:
                return self.send(413, [], b"")
            body = self.rfile.read(size)
            client, url = self.client(), urlsplit(self.path)
            if not self.path.startswith("/"):
                return self.send(400, [], b"")
            headers = {k.lower(): v for k, v in self.headers.items()}
            answer, context = gate.act(client, self.command, url.path, url.query, headers, body)
            if answer:
                return self.send(*answer)
            forward = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            forward["X-Forwarded-For"] = client
            conn_type = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
            conn = conn_type(target.hostname or "", target.port, timeout=60)
            started = time.perf_counter()
            try:
                conn.request(self.command, self.path, body=body or None, headers=forward)
                res = conn.getresponse()
                payload = res.read()  # ponytail: buffers the whole answer; no streaming or websockets
                gate.answered(client, res.status)
                gate.forwarded(context, res.status, (time.perf_counter() - started) * 1000)
                self.send(res.status, [(k, v) for k, v in res.getheaders() if k.lower() not in HOP | {"server", "date"}], payload)
            except OSError:
                self.send(502, [], b"")
            finally:
                with contextlib.suppress(OSError):
                    conn.close()

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = proxy

    return ThreadingHTTPServer(listen, Handler)


def main() -> None:
    ap = argparse.ArgumentParser(description="Decoy firewall in front of one application.")
    ap.add_argument("--upstream", required=True, help="the protected application, e.g. http://127.0.0.1:8000")
    ap.add_argument("--listen", default="127.0.0.1:8080")
    ap.add_argument("--allow", default="", help="comma-separated addresses that are never judged")
    ap.add_argument("--rate", type=int, default=Policy.rate, help="requests per minute per address")
    ap.add_argument("--ban", type=float, default=Policy.ban, help="seconds a flagged address sees decoys")
    ap.add_argument("--monitor", action="store_true", help="log only, block nothing")
    ap.add_argument("--inspect-body", action="store_true", help="also match attack patterns in request bodies")
    ap.add_argument("--trust-proxy", action="store_true", help="take the client address from X-Forwarded-For set by your own proxy")
    a = ap.parse_args()
    host, _, port = a.listen.rpartition(":")
    policy = Policy(rate=a.rate, ban=a.ban, monitor=a.monitor, inspect_body=a.inspect_body, allow=frozenset(filter(None, a.allow.split(","))))
    server = make_server((host, int(port)), a.upstream, Gate(policy), trust_proxy=a.trust_proxy)
    print(f"gate on {a.listen} -> {a.upstream} ({'monitor' if a.monitor else 'enforce'})", file=sys.stderr)
    server.serve_forever()


if __name__ == "__main__":
    main()
