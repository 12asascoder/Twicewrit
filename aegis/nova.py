"""NOVA: a small SaaS-like application to protect in the demo. All data is invented.
The demo password is generated at start and printed once."""

from __future__ import annotations

import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PASSWORD = secrets.token_urlsafe(9)
SESSIONS: set[str] = set()
PROJECTS = [{"id": 1, "name": "Atlas rollout"}, {"id": 2, "name": "Billing refresh"}]
PAGE = b"<!doctype html><title>NOVA</title><h1>NOVA</h1><p>Demo application. <a href=/api/status>status</a></p>"


ThreadingHTTPServer.request_queue_size = 128


class Nova(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        return

    def reply(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "text/html" if isinstance(body, bytes) else "application/json", **(headers or {})}.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def signed_in(self) -> bool:
        return any(s and s in (self.headers.get("Cookie") or "") for s in SESSIONS)

    def do_GET(self) -> None:
        if self.path == "/":
            self.reply(200, PAGE)
        elif self.path == "/api/status":
            self.reply(200, {"service": "nova", "ok": True})
        elif self.path in ("/api/projects", "/api/team", "/api/documents"):
            self.reply(200, {"items": PROJECTS}) if self.signed_in() else self.reply(401, {"error": "sign in"})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000))
        if self.path == "/api/login" and secrets.compare_digest(body.decode("utf-8", "replace"), PASSWORD):
            token = secrets.token_urlsafe(24)
            SESSIONS.add(token)
            return self.reply(200, {"ok": True}, {"Set-Cookie": f"nova={token}; HttpOnly; SameSite=Strict; Path=/"})
        self.reply(401, {"error": "wrong password"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8600
    print(f"NOVA on http://127.0.0.1:{port}  demo password: {PASSWORD}", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", port), Nova).serve_forever()
