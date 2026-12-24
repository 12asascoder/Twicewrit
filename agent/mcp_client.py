"""MCP transports.

* ``McpHttpTransport`` - a Streamable HTTP MCP server (ours, or Graftcode gg).
* ``FailoverTransport`` - ours first, Graftcode gg only when ours is unreachable.
* ``InProcessTransport`` - no server: used by tests, replay and keyless runs.

All expose: ``list_tools() -> [{name, description, inputSchema}]`` and
``call(tool_name, args) -> envelope dict``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import sys
import types
import typing
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from vep import ToolCatalog
from vep.contracts import REGISTRY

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


# --------------------------------------------------------------------------- MCP over HTTP


class McpHttpTransport:
    """Any Streamable HTTP MCP server: ours (backend/server.py) or Graftcode gg.
    ponytail: one session per call; pool sessions if latency ever matters."""

    def __init__(self, url: str, token: str | None = None, timeout: float = 30.0) -> None:
        self.url, self.token, self.timeout = url, token, timeout

    def _run(self, fn: Callable[[Any], Awaitable[T]]) -> T:
        import httpx2
        from mcp.client import Client
        from mcp.client.streamable_http import streamable_http_client

        async def go() -> T:
            headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
            async with httpx2.AsyncClient(headers=headers, timeout=self.timeout) as http:  # noqa: SIM117
                async with Client(streamable_http_client(self.url, http_client=http)) as client:
                    return await fn(client)

        return asyncio.run(go())

    def list_tools(self) -> list[dict[str, Any]]:
        res = self._run(lambda c: c.list_tools())
        return [{"name": t.name, "description": t.description or "", "inputSchema": t.input_schema} for t in res.tools]

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            res = self._run(lambda c: c.call_tool(tool, args))
        except Exception as e:  # transport failure must surface, never pass silently
            return {"ok": False, "error": {"code": "TRANSPORT_ERROR", "message": redact(f"{type(e).__name__}: {e}")}}
        texts = [str(getattr(c, "text", "")) for c in res.content if getattr(c, "type", "") == "text"]
        if res.is_error:
            return {"ok": False, "error": {"code": "MCP_ERROR", "message": redact(" ".join(texts)[:500])}}
        return parse_envelope(texts)


# --------------------------------------------------------------------------- failover


class FailoverTransport:
    """Primary first, backups only when the transport itself fails. Business errors are
    answers, not failures. A write is re-sent to a backup only if re-sending is harmless
    (dry run, or an idempotency key the shared database de-duplicates)."""

    def __init__(self, backends: list[tuple[str, Any]]) -> None:
        self.backends = backends
        self._catalogs: dict[str, ToolCatalog] = {}

    def _warn(self, name: str, why: str) -> None:
        print(f"WARNING: MCP backend {name!r} failed: {redact(why)}", file=sys.stderr)

    def _catalog(self, name: str, transport: Any) -> ToolCatalog:
        if name not in self._catalogs:
            self._catalogs[name] = ToolCatalog.discover(transport)
        return self._catalogs[name]

    def list_tools(self) -> list[dict[str, Any]]:
        errors = []
        for name, t in self.backends:
            try:
                cat = self._catalog(name, t)
            except Exception as e:
                self._warn(name, f"{type(e).__name__}: {e}")
                errors.append(f"{name}: {e}")
                continue
            return [{**cat.by_method[m], "name": m} for m in cat.methods()]  # stable names across backends
        raise ConnectionError(redact("every MCP backend failed: " + "; ".join(errors)))

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        contract = REGISTRY.get(tool)
        resend_safe = (contract is not None and not contract.mutates) or args.get("dry_run") is True or bool(args.get("idempotency_key"))
        env: dict[str, Any] = {"ok": False, "error": {"code": "TRANSPORT_ERROR", "message": "no MCP backend reachable"}}
        for name, t in self.backends:
            try:
                real = self._catalog(name, t).tool_name(tool)
            except Exception as e:  # nothing was sent, so trying the next backend is always safe
                self._warn(name, f"{type(e).__name__}: {e}")
                continue
            env = t.call(real, args)
            if (env.get("error") or {}).get("code") != "TRANSPORT_ERROR":
                return env
            self._warn(name, str(env["error"].get("message")))
            if not resend_safe:
                return env
        return env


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
    """``mcp``: our server, with Graftcode gg as backup when GG_MCP_URL is set.
    ``inprocess``: no server. Default: ``mcp`` if either URL is set."""
    ours, gg = os.environ.get("VEP_MCP_URL"), os.environ.get("GG_MCP_URL")
    mode = mode or ("mcp" if ours or gg else "inprocess")
    if mode == "inprocess":
        return InProcessTransport(os.environ.get("HELPDESK_DB_PATH"))
    token = os.environ.get("MCP_AUTH_TOKEN") or None
    backends = [("own", McpHttpTransport(ours or "http://127.0.0.1:8090/mcp", token))]
    if gg:
        backends.append(("graftcode", McpHttpTransport(gg, token)))
    return FailoverTransport(backends)
