"""Our MCP server over real HTTP, and the Graftcode-as-backup rules. A second copy of our
server stands in for gg, which is not needed to test the switching."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent.mcp_client import FailoverTransport, McpHttpTransport
from vep import KNOWN_METHODS, REPO_ROOT, ToolCatalog


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def url(db: Path) -> Iterator[str]:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.server"], cwd=REPO_ROOT, env={**os.environ, "VEP_MCP_PORT": str(port)},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        proc.terminate()
        proc.wait()


def test_server_exposes_backend(url: str) -> None:
    t = McpHttpTransport(url)
    cat = ToolCatalog.discover(t)
    assert set(KNOWN_METHODS) <= set(cat.methods())
    assert t.call("get_ticket", {"ticket_id": "T-0001"})["data"]["id"] == "T-0001"


def test_backup_answers_when_primary_is_down(url: str) -> None:
    t = FailoverTransport([("own", McpHttpTransport(f"http://127.0.0.1:{_free_port()}/mcp")), ("graftcode", McpHttpTransport(url))])
    assert t.list_tools()
    assert t.call("get_ticket_stats", {})["ok"] is True


class _Dies:
    """Lists tools, then loses the connection on every call."""

    def list_tools(self) -> list[dict[str, Any]]:
        return [{"name": "add_comment"}]

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": {"code": "TRANSPORT_ERROR", "message": "gone"}}


class _Records(_Dies):
    def __init__(self) -> None:
        self.calls = 0

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        return {"ok": True}


def test_unkeyed_write_is_never_resent() -> None:
    backup = _Records()
    t = FailoverTransport([("own", _Dies()), ("graftcode", backup)])
    assert t.call("add_comment", {"dry_run": False})["ok"] is False and backup.calls == 0
    assert t.call("add_comment", {"dry_run": False, "idempotency_key": "k"})["ok"] is True and backup.calls == 1
