"""One disposable decoy instance ("Nova Twin"). Runs as its own process inside an OS sandbox
and serves invented data only. It is handed a method and a path, never headers or bodies."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from firewall import decoy


def blocked(target: str) -> bool:
    """True if this process cannot reach `target` ("host:port", "unix:/path" or "file:/path")."""
    kind, _, rest = target.partition(":")
    try:
        if kind == "file":
            with Path(rest).open("rb") as f:
                f.read(1)
        elif kind == "unix":
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1)
                s.connect(rest)
        else:
            with socket.create_connection((kind, int(rest)), timeout=1):
                pass
    except PermissionError:
        return True
    except OSError:
        return False  # refused or missing is not proof that the sandbox stopped us
    return False


def serve(port: int, secret: bytes, forbidden: list[str]) -> None:
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args: Any) -> None:
            return

        def reply(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/__probe":
                reachable = [t for t in forbidden if not blocked(t)]
                body = json.dumps({"isolated": bool(forbidden) and not reachable, "checked": len(forbidden), "reachable": reachable})
                return self.reply(200, {"Content-Type": "application/json"}, body.encode())
            client = self.headers.get("X-Decoy-Persona", "anonymous")  # an opaque hash, not an address
            status, headers, body = decoy.respond("attack", secret, client, self.path, "GET")
            headers |= {"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'", "Clear-Site-Data": '"cache"'}
            self.reply(status, headers, body)

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    spec = json.loads(sys.stdin.readline())
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()  # gateway gone
    serve(spec["port"], bytes.fromhex(spec["secret"]), spec["forbidden"])
