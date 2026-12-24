"""The pool of decoy instances: starts them sandboxed, verifies isolation before use,
replaces broken ones and rotates which one receives traffic. Production routing never moves."""

from __future__ import annotations

import contextlib
import http.client
import json
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = shutil.which("sandbox-exec")  # macOS. Elsewhere isolation cannot be verified here, so no decoys.


def profile(port: int) -> str:
    """Deny all outbound network, all writes and all of the user's files except the decoy code."""
    q = json.dumps
    readable = [ROOT / "aegis", ROOT / "firewall", Path(sys.base_prefix)]
    return "\n".join([
        "(version 1)", "(allow default)", "(deny network*)",
        f'(allow network-bind (local ip "localhost:{port}"))',
        f'(allow network-inbound (local ip "localhost:{port}"))',
        "(deny file-write*)",
        f"(deny file-read-data (subpath {q(str(Path.home()))}) (subpath {q(str(ROOT))}))",
        f"(allow file-read-data (literal {q(str(ROOT))}) " + " ".join(f"(subpath {q(str(p))})" for p in readable) + ")",
    ])


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Instance:
    def __init__(self, secret: bytes, forbidden: list[str]) -> None:
        self.port = free_port()
        boot = f"import sys,runpy; sys.path.insert(0, {str(ROOT)!r}); runpy.run_module('aegis.twin', run_name='__main__')"
        command = [str(Path(sys.base_prefix) / "bin" / "python3"), "-I", "-B", "-c", boot]
        if SANDBOX:
            command = [SANDBOX, "-p", profile(self.port), *command]
        # empty environment: no credential of ours can leak into the decoy
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, env={}, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
        assert self.process.stdin
        self.process.stdin.write((json.dumps({"port": self.port, "secret": secret.hex(), "forbidden": forbidden}) + "\n").encode())
        self.process.stdin.flush()  # left open: the decoy exits when this pipe closes, however we die
        self.state = "INITIALIZING"

    def get(self, path: str, persona: str = "") -> tuple[int, list[tuple[str, str]], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request("GET", path, headers={"X-Decoy-Persona": persona})
            r = conn.getresponse()
            keep = ("content-type", "location", "cache-control", "content-security-policy")
            return r.status, [(k, v) for k, v in r.getheaders() if k.lower() in keep], r.read()
        finally:
            conn.close()

    def check(self) -> bool:
        """READY only while the process answers and proves it cannot reach anything forbidden."""
        try:
            ok = json.loads(self.get("/__probe")[2])["isolated"]
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            ok = False
        self.state = "READY" if ok else "QUARANTINED" if self.process.poll() is None else "FAILED"
        return bool(ok)

    def destroy(self) -> None:
        with contextlib.suppress(OSError):
            self.process.kill()
            self.process.wait(timeout=2)
            if self.process.stdin:
                self.process.stdin.close()
        self.state = "DESTROYED"


class Pool:
    def __init__(self, forbidden: list[str], size: int = 3, on_event: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.secret, self.forbidden, self.size = secrets.token_bytes(32), forbidden, size
        self.on_event = on_event or (lambda kind, data: None)
        self.lock = threading.Lock()
        self.instances: list[Instance] = []
        self.active: Instance | None = None
        self.epoch = 0

    def start(self, wait: float = 5.0) -> None:
        self.instances = [Instance(self.secret, self.forbidden) for _ in range(self.size)]
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not all(i.check() for i in self.instances):
            time.sleep(0.1)
        self.rotate()

    def rotate(self) -> bool:
        """Switch to another verified instance. If none qualifies, keep the current one."""
        with self.lock:
            candidates = [i for i in self.instances if i is not self.active and i.check()]
            if not candidates:
                if self.active and not self.active.check():
                    self.active = None
                    self.on_event("rotation.failed", {"epoch": self.epoch})
                return False
            self.active = candidates[self.epoch % len(candidates)]  # one assignment: atomic for readers
            self.epoch += 1
            self.on_event("rotation.completed", {"epoch": self.epoch, "port": self.active.port})
            return True

    def heal(self) -> None:
        """Replace dead or unverifiable instances with clean ones."""
        if not SANDBOX:
            return
        for n, instance in enumerate(self.instances):
            if (instance is not self.active and instance.state in ("FAILED", "QUARANTINED")) or instance.process.poll() is not None:
                instance.destroy()
                self.instances[n] = Instance(self.secret, self.forbidden)
                self.on_event("workload.replaced", {"port": self.instances[n].port})

    def serve(self, path: str, persona: str) -> tuple[int, list[tuple[str, str]], bytes] | None:
        """None when there is no verified decoy: the caller must deny, never fall back to production."""
        active = self.active
        if not active or active.state != "READY":
            return None
        try:
            return active.get(path, persona)
        except (OSError, http.client.HTTPException):
            active.state = "FAILED"
            return None

    def status(self) -> dict[str, Any]:
        return {"epoch": self.epoch, "sandbox": bool(SANDBOX),
                "instances": [{"port": i.port, "state": "ACTIVE" if i is self.active and i.state == "READY" else i.state} for i in self.instances]}

    def stop(self) -> None:
        for i in self.instances:
            i.destroy()
        self.active = None
