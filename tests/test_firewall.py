"""The decoy firewall against a fake application that records every request reaching it."""

from __future__ import annotations

import http.client
import io
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from firewall import decoy
from firewall.gate import Gate, Policy, make_server

REAL = b'{"secret": "REAL-CUSTOMER-DATA"}'
reached: list[str] = []


class App(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None: ...

    def do_GET(self) -> None:
        reached.append(self.path)
        status = 401 if self.path == "/login" else 200
        self.send_response(status)
        self.send_header("Content-Length", str(len(REAL)))
        self.end_headers()
        self.wfile.write(REAL)

    do_POST = do_GET


def serve(server: ThreadingHTTPServer) -> int:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


@pytest.fixture
def stack() -> Iterator[Any]:
    reached.clear()
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), App)]
    upstream = serve(servers[0])
    log = io.StringIO()

    def start(**policy: Any) -> Any:
        gate = Gate(Policy(**policy))
        servers.append(make_server(("127.0.0.1", 0), f"http://127.0.0.1:{upstream}", gate, trust_proxy=True, log=log))
        port = serve(servers[-1])

        def call(path: str, client: str = "203.0.113.5", method: str = "GET", headers: dict[str, str] | None = None, body: bytes | None = None) -> tuple[int, bytes]:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request(method, path, body=body, headers={"X-Forwarded-For": client, **(headers or {})})
            r = c.getresponse()
            return r.status, r.read()

        return call, gate, log, port

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def test_normal_traffic_reaches_the_application(stack: Any) -> None:
    call, *_ = stack()
    assert call("/companies/1/tickets?search=printer%20is%20broken") == (200, REAL)
    # ticket text that quotes an attack is not an attack
    assert call("/tickets", method="POST", body=b'{"description": "error in ../logs <script>"}') == (200, REAL)
    assert len(reached) == 2


@pytest.mark.parametrize("path", ["/.env", "/wp-admin/", "/a?f=../../etc/passwd", "/a?q=1%27%20OR%201%3D1",
                                  "/a?q=union+select+password", "/a?f=%252e%252e%252fetc", "/x?c=%24%7Bjndi:ldap%7D"])
def test_attacks_never_reach_the_application_and_stay_flagged(stack: Any, path: str) -> None:
    call, _, log, _ = stack()
    status, body = call(path)
    assert status in (200, 302) and b"REAL" not in body
    status, body = call("/companies/1/tickets")  # an innocent-looking follow-up from the same address
    assert b"REAL" not in body and (status == 302 or json.loads(body))  # a decoy record or a trip round the maze
    assert reached == []
    assert json.loads(log.getvalue().splitlines()[0])["client"] == "203.0.113.5"
    assert call("/companies/1/tickets", client="203.0.113.99") == (200, REAL)  # others are unaffected


def test_guessing_flooding_and_scanners_are_diverted(stack: Any) -> None:
    call, *_ = stack(failures=3, rate=5)
    for _ in range(3):
        call("/login", client="a")
    assert b"REAL" not in call("/data", client="a")[1]
    for _ in range(5):
        assert call("/data", client="b") == (200, REAL)
    assert b"REAL" not in call("/data", client="b")[1]
    assert b"REAL" not in call("/data", client="c", headers={"User-Agent": "sqlmap/1.8"})[1]


def test_decoy_writes_are_swallowed_and_honeytoken_is_recognised(stack: Any) -> None:
    call, gate, log, _ = stack()
    leaked = decoy.honeytoken(gate.secret, "d")
    assert b"REAL" not in call("/data", client="d", headers={"Authorization": f"Bearer {leaked}"})[1]
    assert call("/tickets", client="d", method="POST", body=b"{}")[0] == 201
    assert reached == [] and '"credentials"' in log.getvalue()


def test_monitor_mode_and_allow_list_block_nothing(stack: Any) -> None:
    call, _, log, _ = stack(monitor=True)
    assert call("/.env") == (200, REAL) and '"monitor": true' in log.getvalue()
    allowed, *_ = stack(allow=frozenset({"office"}))
    assert allowed("/.env", client="office") == (200, REAL)


def test_a_flag_expires(stack: Any) -> None:
    now = [0.0]
    call, gate, *_ = stack(ban=10)
    gate.clock = lambda: now[0]
    call("/.env")
    assert b"REAL" not in call("/data")[1]
    now[0] = 11
    assert call("/data") == (200, REAL)


def test_ambiguous_framing_is_refused(stack: Any) -> None:
    *_, port = stack()
    for head in (b"Content-Length: 1\r\nContent-Length: 2", b"Transfer-Encoding: chunked", b"Content-Length: -1"):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\n" + head + b"\r\n\r\n")
            assert s.recv(64).split()[1] == b"400"
    assert reached == []
