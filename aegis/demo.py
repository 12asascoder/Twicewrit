"""Run the whole slice locally: registers NOVA, starts it and its gateway, then sends
harmless labelled test traffic. Needs the API running with TW_DEMO=1.

    python -m aegis.demo            # start and stay up
    python -m aegis.demo --once     # send the scenarios and exit

Traffic only ever goes to the gateway started here, on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

API = os.environ.get("TW_API", "http://127.0.0.1:8000")
AUTH = os.environ.get("TW_AUTH", "http://127.0.0.1:8098")
NOVA_PORT, GATE_PORT = 8600, 8601
ACME = "00000000-0000-4000-8000-000000000101"


def call(url: str, method: str = "GET", body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=10) as r:  # noqa: S310  (loopback only)
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def register() -> str:
    status, body = call(f"{AUTH}/demo", "POST")
    if status != 200:
        sys.exit("start the sign-in service first: make auth")
    auth = {"Authorization": f"Bearer {json.loads(body)['token']}"}
    base = f"{API}/companies/{ACME}/aegis"
    name = "NOVA demo"
    for old in json.loads(call(f"{base}/apps", headers=auth)[1]):  # one demo application, fresh each run
        if old["name"].startswith(name):
            call(f"{base}/apps/{old['id']}", "DELETE", headers=auth)
    status, body = call(f"{base}/apps", "POST", {"name": name, "origin_url": f"http://127.0.0.1:{NOVA_PORT}"}, auth)
    if status != 201:
        sys.exit(f"could not register the application: {body.decode()}")
    app = json.loads(body)
    config = {"mode": "enforce", "rate_per_minute": 40, "rotation": {"interval_seconds": 10, "paused": False}}
    call(f"{base}/apps/{app['id']}/policy", "PUT", {"config": config, "note": "demo: enforce"}, auth)
    return str(app["gateway_key"])


def history(key: str) -> None:
    """An hour of made-up past traffic, marked simulated, so the anomaly page has a baseline to show."""
    now, events = time.time(), []
    for ago in range(60, 1, -1):
        for n in range(90 if ago == 10 else 4 + ago % 3):
            events.append({"decision": f"synthetic-{ago}-{n}", "ts": now - ago * 60, "client": f"synthetic{n % 7:02d}", "method": "GET",
                           "route": "/api/status", "action": "ALLOW", "destination": "origin", "status": 200, "latency_ms": 1.0, "simulated": True})
    for i in range(0, len(events), 500):
        call(f"{API}/aegis/gateway/events", "POST", {"events": events[i:i + 500]}, {"Authorization": f"Bearer {key}"})
    print(f"SYNTHETIC history: {len(events)} made-up events over the past hour, with one spike")


def scenarios() -> None:
    def send(label: str, path: str, client: str, method: str = "GET", body: Any = None, headers: dict[str, str] | None = None) -> None:
        status, data = call(f"http://127.0.0.1:{GATE_PORT}{path}", method, body, {"X-Forwarded-For": client, **(headers or {})})
        print(f"  {label:<34} {method:<4} {path[:34]:<34} -> {status} {data[:60].decode('utf-8', 'replace')!r}")

    print("SIMULATED traffic (documentation addresses):")
    send("normal visitor", "/api/status", "198.51.100.10")
    send("normal visitor, not signed in", "/api/projects", "198.51.100.10")
    send("probe for a secrets file", "/.env", "203.0.113.20")
    send("same client, looks innocent", "/api/status", "203.0.113.20")
    send("path traversal", "/api/status?file=../../etc/passwd", "203.0.113.30")
    send("attack while signed in", "/api/projects?q=union+select+1", "203.0.113.40", headers={"Cookie": "nova=x"})
    for _ in range(9):
        call(f"http://127.0.0.1:{GATE_PORT}/api/login", "POST", b"wrong", {"X-Forwarded-For": "203.0.113.50"})
    send("after repeated failed sign-ins", "/api/status", "203.0.113.50")
    for _ in range(45):
        call(f"http://127.0.0.1:{GATE_PORT}/api/status", headers={"X-Forwarded-For": "203.0.113.60"})
    send("after a burst of requests", "/api/status", "203.0.113.60")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below
    key = register()
    history(key)
    nova = subprocess.Popen([sys.executable, "-m", "aegis.nova", str(NOVA_PORT)])  # noqa: S603
    gateway = subprocess.Popen([sys.executable, "-m", "aegis.gateway", "--upstream", f"http://127.0.0.1:{NOVA_PORT}", "--control", API,  # noqa: S603
                                "--listen", f"127.0.0.1:{GATE_PORT}", "--protect", "http://127.0.0.1:5433", "--trust-proxy", "--simulated"],
                               env={"AEGIS_KEY": key, "PATH": "/usr/bin:/bin"})
    try:
        for _ in range(100):
            time.sleep(0.2)
            try:
                call(f"http://127.0.0.1:{GATE_PORT}/api/status", headers={"X-Forwarded-For": "198.51.100.1"})
                break
            except OSError:
                pass
        time.sleep(4)  # let the gateway pick up the enforcing policy
        scenarios()
        time.sleep(3 if a.once else 0)
        if not a.once:
            print(f"\nGateway on http://127.0.0.1:{GATE_PORT} (Ctrl+C to stop). Open AEGIS in Twicewrit.")
            gateway.wait()
    except KeyboardInterrupt:
        pass
    finally:
        gateway.terminate()
        nova.terminate()


if __name__ == "__main__":
    main()
