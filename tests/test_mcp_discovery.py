"""Every public static method of the backend appears as an MCP tool, with a schema
derived from its signature - and no hand-written tool definitions exist anywhere."""

from __future__ import annotations

import inspect
import os
import re
from pathlib import Path

import pytest

from agent.mcp_client import InProcessTransport, discover_methods, parse_envelope, schema_for
from backend.helpdesk_service import HelpdeskService
from vep import KNOWN_METHODS, ToolCatalog

ROOT = Path(__file__).resolve().parent.parent


def test_every_public_static_method_is_a_tool() -> None:
    names = {t["name"].rsplit(".", 1)[-1] for t in InProcessTransport().list_tools()}
    public = {n for n, v in vars(HelpdeskService).items() if isinstance(v, staticmethod) and not n.startswith("_")}
    assert names == public == set(KNOWN_METHODS)


def test_methods_are_typed_for_gg() -> None:
    """Graftcode docs: parameters and return types must be annotated or MCP may mark the
    method unsupported."""
    for name, fn in discover_methods(HelpdeskService).items():
        sig = inspect.signature(fn)
        assert sig.return_annotation is str, name
        assert all(p.annotation is not inspect.Parameter.empty for p in sig.parameters.values()), name
        assert (inspect.getdoc(fn) or "").strip(), f"{name} needs an LLM-oriented docstring"


def test_schema_derived_from_signature() -> None:
    s = schema_for(HelpdeskService.assign_ticket)
    assert s["required"] == ["ticket_id", "engineer_id"]
    assert s["properties"]["dry_run"] == {"type": "boolean", "default": False}
    assert s["properties"]["idempotency_key"]["type"] == ["string", "null"]


@pytest.mark.parametrize("fmt", ["{m}", "HelpdeskService.{m}", "HelpdeskService_{m}", "helpdesk_service.HelpdeskService.{m}"])
def test_catalog_resolves_name_formats(fmt: str) -> None:
    class Fake:
        def list_tools(self) -> list[dict[str, object]]:
            return [{"name": fmt.format(m=m), "inputSchema": {}} for m in KNOWN_METHODS]

        def call(self, tool: str, args: dict[str, object]) -> dict[str, object]:
            return {}

    assert ToolCatalog.discover(Fake()).methods() == sorted(KNOWN_METHODS)


def test_parse_envelope_variants() -> None:
    assert parse_envelope(['{"ok":true,"data":1}'])["data"] == 1
    assert parse_envelope(['"{\\"ok\\":true,\\"data\\":2}"'])["data"] == 2  # double-encoded str
    assert parse_envelope(["not json"])["error"]["code"] == "UNPARSEABLE_RESULT"


def test_no_hand_written_tool_definitions() -> None:
    """No tool schema literals or MCP tool decorators in the code base."""
    offenders = []
    for p in [*ROOT.glob("agent/*.py"), *ROOT.glob("vep/*.py"), *ROOT.glob("backend/*.py")]:
        text = p.read_text()
        for m in KNOWN_METHODS:
            if re.search(rf"[\"']name[\"']\s*:\s*[\"']{m}[\"']", text):
                offenders.append(f"{p.name}: literal tool definition for {m}")
        if "@mcp.tool" in text or "@function_tool" in text:
            offenders.append(f"{p.name}: decorator-defined tool")
    assert not offenders


@pytest.mark.skipif(os.environ.get("VEP_RUN_LIVE") != "1" or not os.environ.get("GG_MCP_URL"), reason="needs running gg (VEP_RUN_LIVE=1, GG_MCP_URL)")
def test_live_gateway_lists_all_tools() -> None:
    from agent.mcp_client import GatewayClient

    c = GatewayClient(os.environ["GG_MCP_URL"])
    try:
        cat = ToolCatalog.discover(c)
        assert set(KNOWN_METHODS) <= set(cat.methods()), cat.methods()
        assert c.call(cat.tool_name("get_ticket_stats"), {})["ok"] is True
    finally:
        c.close()
