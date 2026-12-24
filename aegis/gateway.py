"""AEGIS data plane: the decoy firewall with versioned policy, risk scores, sandboxed decoys
and telemetry. It never waits for the control plane while handling a request.

    AEGIS_KEY=aegis_... python -m aegis.gateway --upstream http://127.0.0.1:8600 --control http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import signal
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import unquote_plus, urlsplit

from aegis import policy
from aegis.decoys import ROOT, Pool
from firewall import gate as fw

ID_LIKE = re.compile(r"/(?:\d+|[0-9a-fA-F-]{16,}|[A-Za-z]-\d+|[A-Za-z0-9_\-]{24,})(?=/|$)")
QUEUE_LIMIT = 5000


def route(path: str) -> str:
    """A path safe to record: no query string, identifiers replaced."""
    return ID_LIKE.sub("/:id", path)[:160]


class AegisGate(fw.Gate):
    def __init__(self, key: str, pool: Pool, *, cache: Path | None = None, simulated: bool = False, allow: frozenset[str] = frozenset()) -> None:
        super().__init__(fw.Policy(allow=allow))
        self.key, self.pool, self.cache, self.simulated = key, pool, cache, simulated
        # client identifiers in telemetry are keyed hashes, never addresses
        self.client_key = hashlib.sha256(("client:" + key).encode()).digest()
        self.config, self.version, self.blocks = policy.validate({}), 0, {}
        self.risk: dict[str, tuple[float, int]] = {}
        self.queue: deque[dict[str, Any]] = deque(maxlen=QUEUE_LIMIT)  # bounded: oldest is dropped, traffic never waits
        self.dropped = 0
        if cache and cache.exists():
            self.apply(json.loads(cache.read_text()), save=False)  # last known good

    def anonymise(self, client: str) -> str:
        return hmac.new(self.client_key, client.encode(), hashlib.sha256).hexdigest()[:16]

    def apply(self, bundle: dict[str, Any], *, save: bool = True) -> bool:
        try:
            config = policy.validate(bundle["config"])
            blocks = {str(b["client"]): float(b["until"]) for b in bundle.get("blocks", [])}
        except (ValueError, KeyError, TypeError) as e:
            print(f"rejected configuration, keeping version {self.version}: {e}", file=sys.stderr)
            return False
        self.config, self.blocks, self.version = config, blocks, int(bundle.get("version", 0))
        self.policy.rate, self.policy.failures = config["rate_per_minute"], config["failures_per_minute"]
        if save and self.cache:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(bundle))
            tmp.replace(self.cache)
        return True

    def signals(self, client: str, path: str, query: str, headers: dict[str, str], body: bytes = b"") -> list[str]:
        with self.lock:
            count = self._count(self.hits, client)
            guessing = self.fails.get(client)
            refused = sum(1 for t in guessing if t > self.clock() - 60) if guessing else 0
        found = []
        if decoy_token(self.pool.secret, client) in headers.get("authorization", "") + headers.get("x-api-key", ""):
            found.append("honeytoken")
        if fw.TRAPS.match(unquote_plus(path)):
            found.append("trap")
        text = unquote_plus(unquote_plus(f"{path}?{query}"))
        if body and self.config["inspect_body"]:
            text += "\n" + fw.body_text(headers, body)
        if fw.ATTACKS.search(text):
            found.append("attack")
        if len(body) > self.config["max_body_kb"] * 1024:
            found.append("oversize")
        allowed_types = self.config["content_types"]
        if body and allowed_types and headers.get("content-type", "").split(";")[0].strip().lower() not in allowed_types:
            found.append("content_type")
        if fw.SCANNERS.search(headers.get("user-agent", "")):
            found.append("scanner")
        if refused >= self.policy.failures:
            found.append("guessing")
        if count > self.policy.rate:
            found.append("rate")
        elif count > self.policy.rate * 0.8:
            found.append("burst")
        return found

    def act(self, client: str, method: str, path: str, query: str, headers: dict[str, str], body: bytes) -> tuple[fw.Answer | None, Any]:
        if client in self.policy.allow:
            return None, None
        who, now = self.anonymise(client), self.clock()
        signals = self.signals(client, path, query, headers, body)
        decay = self.config["decay_seconds"]
        earlier, at = self.risk.get(who, (0.0, 0))
        history = int(at * max(0.0, 1 - (now - earlier) / decay)) if decay and who in self.risk else 0
        persona = who
        d = policy.decide(self.config, signals, method=method, path=path,
                          credentials="authorization" in headers or "cookie" in headers or "x-api-key" in headers,
                          history=history, blocked=self.blocks.get(who, 0) > time.time(), version=self.version)
        if signals and policy.score(signals) >= history:
            if len(self.risk) > 50_000:
                self.risk.clear()
            self.risk[who] = (now, policy.score(signals))
        event = {"decision": d["id"], "ts": d["ts"], "client": who, "method": method, "route": route(path), "score": d["score"],
                 "action": d["action"], "enforced": d["enforced"], "destination": d["destination"], "reasons": d["reasons"],
                 "signals": signals, "policy_version": d["policy_version"], "credentials": "authorization" in headers or "cookie" in headers,
                 "simulated": self.simulated}
        if not d["enforced"] or d["action"] in ("ALLOW", "MONITOR"):
            return None, event
        answer: fw.Answer | None = None
        if d["action"] == "DECOY":
            # only a path leaves this process: no query, headers, cookies or body
            answer = self.pool.serve(path if path.isascii() else "/", persona)
            if answer is None:  # no verified decoy: deny. Never fall back to the real application.
                event.update(destination="none", reasons=[*event["reasons"], "decoy_unavailable"], action="DENY")
        if answer is None:
            status, message = {"RATE_LIMIT": (429, "too many requests"), "CHALLENGE": (403, "request needs verification"),
                               "REAUTHENTICATE": (401, "sign in again")}.get(event["action"], (403, "request refused"))
            answer = (status, [("Content-Type", "application/json"), ("Cache-Control", "no-store")],
                      json.dumps({"error": message, "reference": d["id"]}).encode())
        self.record({**event, "status": answer[0], "latency_ms": 0.0})
        return answer, None

    def forwarded(self, context: Any, status: int, ms: float) -> None:
        if context:
            self.record({**context, "status": status, "latency_ms": round(ms, 2)})

    def record(self, event: dict[str, Any]) -> None:
        if len(self.queue) == QUEUE_LIMIT:
            self.dropped += 1
        self.queue.append(event)


def decoy_token(secret: bytes, client: str) -> str:
    return fw.decoy.honeytoken(secret, client)


class Agent(threading.Thread):
    """Background link to the control plane: fetch policy, send events, rotate and heal decoys."""

    def __init__(self, gate: AegisGate, control: str, interval: float = 2.0) -> None:
        super().__init__(daemon=True, name="aegis-agent")
        self.gate, self.control, self.interval = gate, control.rstrip("/"), interval
        self.stop = threading.Event()
        self.rotated = time.monotonic()

    def call(self, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(self.control + path, data=None if body is None else json.dumps(body).encode(),  # noqa: S310
                                         headers={"Authorization": f"Bearer {self.gate.key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as r:  # noqa: S310  (operator-configured address)
            return json.loads(r.read())

    def tick(self) -> None:
        gate, rotation = self.gate, self.gate.config["rotation"]
        if not rotation.get("paused") and time.monotonic() - self.rotated >= rotation["interval_seconds"]:
            gate.pool.rotate()
            self.rotated = time.monotonic()
        gate.pool.heal()
        for i in gate.pool.instances:
            i.check()
        batch = [gate.queue.popleft() for _ in range(min(len(gate.queue), 500))]
        try:
            gate.apply(self.call("/aegis/gateway/config"))
            self.call("/aegis/gateway/events", {"events": batch, "status": {**gate.pool.status(), "policy_version": gate.version, "dropped": gate.dropped}})
        except (OSError, ValueError) as e:  # control plane away: keep the policy we have, keep the events
            gate.queue.extendleft(reversed(batch))
            print(f"control plane unreachable: {type(e).__name__}", file=sys.stderr)

    def run(self) -> None:
        while not self.stop.is_set():
            self.tick()
            self.stop.wait(self.interval)


def forbidden_targets(*urls: str) -> list[str]:
    """What a decoy must prove it cannot reach."""
    targets = []
    for url in urls:
        u = urlsplit(url)
        targets.append(f"{u.hostname}:{u.port or (443 if u.scheme == 'https' else 80)}")
    return [*targets, "1.1.1.1:443", "169.254.169.254:80", f"file:{ROOT / 'README.md'}"]


def main() -> None:
    ap = argparse.ArgumentParser(description="AEGIS gateway")
    ap.add_argument("--upstream", required=True)
    ap.add_argument("--control", default="http://127.0.0.1:8000")
    ap.add_argument("--listen", default="127.0.0.1:8601")
    ap.add_argument("--protect", action="append", default=[], help="another address decoys must not reach, e.g. http://127.0.0.1:5433")
    ap.add_argument("--trust-proxy", action="store_true")
    ap.add_argument("--cert", help="TLS certificate chain; with --key, serves https")
    ap.add_argument("--key", help="TLS private key")
    ap.add_argument("--simulated", action="store_true", help="label every event as demonstration traffic")
    a = ap.parse_args()
    if bool(a.cert) != bool(a.key):
        ap.error("--cert and --key go together")
    key = os.environ.get("AEGIS_KEY")
    if not key:
        sys.exit("set AEGIS_KEY to the gateway key shown when the application was registered")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    pool = Pool(forbidden_targets(a.upstream, a.control, *a.protect))
    gate = AegisGate(key, pool, cache=ROOT / "data" / "aegis" / f"{hashlib.sha256(key.encode()).hexdigest()[:12]}.json", simulated=a.simulated)
    pool.on_event = lambda kind, data: gate.record({"decision": secrets.token_hex(16), "ts": time.time(), "kind": kind, "detail": data, "simulated": a.simulated})
    pool.start()
    if pool.active is None:
        print("decoy isolation could not be verified: isolation requests will be DENIED instead", file=sys.stderr)
    Agent(gate, a.control).start()
    host, _, port = a.listen.rpartition(":")
    server = fw.make_server((host, int(port)), a.upstream, gate, trust_proxy=a.trust_proxy, tls=(a.cert, a.key) if a.cert else None)
    print(f"aegis gateway on {a.listen} -> {a.upstream}", file=sys.stderr)
    try:
        server.serve_forever()
    finally:
        pool.stop()


if __name__ == "__main__":
    main()
