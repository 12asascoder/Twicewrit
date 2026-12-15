"""MCP transports.

* ``GatewayClient`` - the real thing: OpenAI Agents SDK ``MCPServerStreamableHttp``
  talking to Graftcode Gateway's ``/mcp`` endpoint. The async MCP session runs on a
  private event loop thread so the (synchronous, deterministic) VEP core can call it.
* ``InProcessTransport`` - offline stand-in used by tests, replay and keyless runs. It
  derives tool schemas from the backend's signatures with ``inspect`` (the same source
  gg uses), so there is still zero hand-written tool definition anywhere.

Both expose: ``list_tools() -> [{name, description, inputSchema}]`` and
``call(tool_name, args) -> envelope dict``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import threading
import types
import typing
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

_SECRET_ENV = ("OPENAI_API_KEY", "GC_PROJECT_KEY", "MCP_AUTH_TOKEN")
_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)")


def redact(text: str) -> str:
    """Remove secrets from any string before it is logged or shown."""
    for name in _SECRET_ENV:
        v = os.environ.get(name)
        if v and len(v) >= 6:
            text = text.replace(v, f"<{name}:redacted>")
    return _SECRET_RE.sub("<redacted>", text)


def parse_envelope(texts: list[str]) -> dict[str, Any]:
    """Backend methods return a JSON string. gg returns it as MCP text content.
    TODO(verify): whether gg wraps a ``str`` return value as raw text or JSON-encodes it
    again (we accept both)."""
    raw = "".join(texts).strip()
    try:
        v: Any = json.loads(raw)
        if isinstance(v, str):
            v = json.loads(v)
    except json.JSONDecodeError:
        return {"ok": False, "error": {"code": "UNPARSEABLE_RESULT", "message": redact(raw[:500])}}
    if not isinstance(v, dict) or "ok" not in v:
        return {"ok": False, "error": {"code": "UNEXPECTED_RESULT", "message": redact(str(v)[:500])}}
    return v


# --------------------------------------------------------------------------- live gateway


class GatewayClient:
    def __init__(self, url: str, token: str | None = None, timeout: float = 30.0) -> None:
        from agents.mcp import MCPServerStreamableHttp

        self.url = url
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-loop", daemon=True)
        self._thread.start()
        params: dict[str, Any] = {"url": url}
        if token:
            # gg documents no auth for /mcp; this header is for a reverse proxy you put in front.
            params["headers"] = {"Authorization": f"Bearer {token}"}
        self._server = MCPServerStreamableHttp(
            params=params,  # type: ignore[arg-type]
            name="graftcode-gateway",
            cache_tools_list=True,
            client_session_timeout_seconds=timeout,
        )
        self._run(self._server.connect())

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def list_tools(self) -> list[dict[str, Any]]:
        tools = self._run(self._server.list_tools())
        return [{"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema} for t in tools]

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            res = self._run(self._server.call_tool(tool, args))
        except Exception as e:  # transport failure must surface, never pass silently
            return {"ok": False, "error": {"code": "TRANSPORT_ERROR", "message": redact(f"{type(e).__name__}: {e}")}}
        texts = [str(getattr(c, "text", "")) for c in res.content if getattr(c, "type", "") == "text"]
        if getattr(res, "isError", False):
            return {"ok": False, "error": {"code": "MCP_ERROR", "message": redact(" ".join(texts)[:500])}}
        return parse_envelope(texts)

    def close(self) -> None:
        try:
            self._run(self._server.cleanup())
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)


# --------------------------------------------------------------------------- in-process


def _json_type(t: Any) -> dict[str, Any]:
    simple = {str: "string", int: "integer", bool: "boolean", float: "number"}
    if t in simple:
        return {"type": simple[t]}
    if isinstance(t, types.UnionType) or typing.get_origin(t) is typing.Union:
        inner = [a for a in typing.get_args(t) if a is not type(None)]
        if len(inner) == 1 and inner[0] in simple:
            return {"type": [simple[inner[0]], "null"]}
    raise TypeError(f"unsupported parameter type {t!r}")


def discover_methods(cls: type) -> dict[str, Any]:
    """Public static methods of ``cls`` - the same surface gg exposes."""
    return {
        name: getattr(cls, name)
        for name, raw in vars(cls).items()
        if isinstance(raw, staticmethod) and not name.startswith("_")
    }


def schema_for(fn: Any) -> dict[str, Any]:
    hints = typing.get_type_hints(fn)
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, p in inspect.signature(fn).parameters.items():
        props[name] = _json_type(hints[name])
        if p.default is inspect.Parameter.empty:
            required.append(name)
        else:
            props[name]["default"] = p.default
    return {"type": "object", "properties": props, "required": required}


class InProcessTransport:
    """Calls HelpdeskService directly against a given SQLite file.
    ponytail: sets HELPDESK_DB_PATH process-wide per call; one DB per process at a time."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        from backend.helpdesk_service import HelpdeskService

        self.cls = HelpdeskService
        self.db_path = str(db_path) if db_path else None
        self.methods = discover_methods(HelpdeskService)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": f"{self.cls.__name__}.{n}", "description": inspect.getdoc(fn) or "", "inputSchema": schema_for(fn)}
            for n, fn in sorted(self.methods.items())
        ]

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.call_method(tool.rsplit(".", 1)[-1], args)

    def call_method(self, method: str, args: dict[str, Any]) -> dict[str, Any]:
        fn = self.methods.get(method)
        if fn is None:
            return {"ok": False, "error": {"code": "UNKNOWN_TOOL", "message": method}}
        old = os.environ.get("HELPDESK_DB_PATH")
        if self.db_path:
            os.environ["HELPDESK_DB_PATH"] = self.db_path
        try:
            out = fn(**args)
        except TypeError as e:  # wrong argument names: what a gateway would reject
            return {"ok": False, "error": {"code": "INVALID_ARGUMENTS", "message": str(e)}}
        finally:
            if self.db_path:
                if old is None:
                    os.environ.pop("HELPDESK_DB_PATH", None)
                else:
                    os.environ["HELPDESK_DB_PATH"] = old
        return parse_envelope([out])


def make_transport(mode: str | None = None) -> Any:
    """``gateway`` (default when GG_MCP_URL is set) or ``inprocess``."""
    mode = mode or ("gateway" if os.environ.get("GG_MCP_URL") else "inprocess")
    if mode == "gateway":
        url = os.environ.get("GG_MCP_URL", "http://localhost:8080/mcp")
        return GatewayClient(url, token=os.environ.get("MCP_AUTH_TOKEN") or None)
    return InProcessTransport(os.environ.get("HELPDESK_DB_PATH"))
