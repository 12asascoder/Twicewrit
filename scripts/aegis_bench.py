"""Latency of a small local request, directly and through the AEGIS gateway.  python -m scripts.aegis_bench"""

from __future__ import annotations

import http.client
import io
import json
import platform
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from aegis.decoys import Pool, free_port
from aegis.gateway import AegisGate
from firewall.gate import make_server

N = 3000


def one(port: int) -> float:
    started = time.perf_counter()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/api/status", headers={"Connection": "close"})
    assert c.getresponse().read()
    c.close()
    return (time.perf_counter() - started) * 1000


def measure(port: int, workers: int) -> dict[str, float]:
    started = time.perf_counter()
    with ThreadPoolExecutor(workers) as pool:
        times = sorted(pool.map(lambda _: one(port), range(N)))
    return {"p50": round(statistics.median(times), 2), "p95": round(times[int(N * 0.95)], 2), "p99": round(times[int(N * 0.99)], 2),
            "rps": round(N / (time.perf_counter() - started))}


def main() -> None:
    upstream = free_port()
    nova = subprocess.Popen([sys.executable, "-m", "aegis.nova", str(upstream)], stderr=subprocess.DEVNULL)  # noqa: S603
    gate = AegisGate("aegis_bench", Pool([]))
    gate.apply({"version": 1, "config": {"mode": "enforce", "rate_per_minute": 100_000}})
    server = make_server(("127.0.0.1", 0), f"http://127.0.0.1:{upstream}", gate, log=io.StringIO())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        time.sleep(1)
        print(json.dumps({"machine": f"{platform.system()} {platform.machine()}", "python": platform.python_version(), "requests": N}))
        for workers in (1, 16):
            for name, port in (("direct", upstream), ("gateway", server.server_address[1])):
                print(json.dumps({"path": name, "concurrency": workers, **measure(port, workers)}))
    finally:
        server.shutdown()
        nova.terminate()


if __name__ == "__main__":
    main()
