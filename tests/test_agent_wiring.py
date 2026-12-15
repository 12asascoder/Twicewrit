"""Offline checks of agent/main.py's tool wiring (no LLM): the FunctionTools built from
tools/list route through VEP, hide reserved params, require vep_intent, and turn VEP stops
into structured results instead of exceptions."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

from agent.main import _RunState, build_tools, to_strict
from agent.mcp_client import InProcessTransport
from vep import ToolCatalog
from vep.guard import VerifiedExecutor


def _tools(transport: InProcessTransport, x: VerifiedExecutor, state: _RunState) -> dict[str, Any]:
    return {t.name: t for t in build_tools(ToolCatalog.discover(transport), transport, "vep", state, x)}


def _call(tool: Any, args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(asyncio.run(tool.on_invoke_tool(None, json.dumps(args))))
    return out


def test_vep_tools_hide_reserved_and_require_intent(transport: InProcessTransport, make_executor: Callable[..., VerifiedExecutor]) -> None:
    tools = _tools(transport, make_executor("assign T-0003 to Aisha"), _RunState())
    schema = tools["assign_ticket"].params_json_schema
    assert "dry_run" not in schema["properties"] and "idempotency_key" not in schema["properties"]
    assert "vep_intent" in schema["required"] and tools["assign_ticket"].strict_json_schema
    assert "vep_intent" not in tools["get_ticket"].params_json_schema["properties"]


def test_vep_tool_commits_with_intent(transport: InProcessTransport, make_executor: Callable[..., VerifiedExecutor]) -> None:
    tools = _tools(transport, make_executor("assign T-0003 to Aisha"), _RunState())
    out = _call(tools["assign_ticket"], {"ticket_id": "T-0003", "engineer_id": "E-003",
                                         "vep_intent": [{"field": "assignee", "value": "E-003"}, {"field": "status", "value": "in_progress"}]})
    assert out["untrusted_tool_output"]["vep"]["verified"] is True


def test_vep_stop_is_reported_not_raised(transport: InProcessTransport, make_executor: Callable[..., VerifiedExecutor]) -> None:
    state = _RunState()
    tools = _tools(transport, make_executor("close T-0009"), state)  # no proposer -> high risk fails closed
    out = _call(tools["update_ticket_status"], {"ticket_id": "T-0009", "new_status": "closed", "vep_intent": [{"field": "status", "value": "closed"}]})
    assert out["vep_stop"] == "ABSTAIN" and state.stop == "ABSTAIN"


def test_optional_params_become_nullable() -> None:
    s = to_strict({"properties": {"q": {"type": "string", "default": ""}, "id": {"type": "string"}}, "required": ["id"]}, hide_reserved=True, add_intent=False)
    assert s["properties"]["q"] == {"type": ["string", "null"]} and s["required"] == ["id", "q"] and s["additionalProperties"] is False
