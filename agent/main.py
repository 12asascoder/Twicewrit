"""Helpdesk agent: REPL or one-shot ``--task`` mode, in ``vep`` or ``baseline`` mode.

Tools are built at runtime from the gateway's tools/list (names, descriptions and JSON
schemas exactly as discovered). There are no hand-written tool definitions.

    python -m agent.main                       # REPL (VEP mode)
    python -m agent.main --task "Close T-0009"  # one shot, prints a JSON report
    python -m agent.main --mode baseline ...    # raw MCP, no VEP (for A/B evals)
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import BaseModel

from agent.mcp_client import make_transport, redact
from agent.prompts import BASELINE_SYSTEM_PROMPT, PROPOSER_PROMPT, VEP_SYSTEM_PROMPT
from vep import ToolCatalog, Transport, VEPError, load_config
from vep.contracts import REGISTRY
from vep.guard import RESERVED, VerifiedExecutor


class AgentReport(BaseModel):
    status: Literal["done", "clarify", "refuse", "failed"]
    message: str


class ToolProposal(BaseModel):
    tool: str
    arguments_json: str


INTENT_SCHEMA = {
    "type": "array",
    "description": "Fields this call will change and their expected new values (checked against a dry run).",
    "items": {
        "type": "object",
        "properties": {"field": {"type": "string"}, "value": {"type": ["string", "null"]}},
        "required": ["field", "value"],
        "additionalProperties": False,
    },
}


def to_strict(schema: dict[str, Any], *, hide_reserved: bool, add_intent: bool) -> dict[str, Any]:
    """Adapt a discovered schema to OpenAI strict function calling: every property required,
    optional ones nullable (null = use the backend default), no extra properties."""
    props: dict[str, Any] = {}
    required = set(schema.get("required", []))
    for k, v in (schema.get("properties") or {}).items():
        if hide_reserved and k in RESERVED:
            continue
        v = copy.deepcopy(v)
        v.pop("default", None)
        if k not in required:
            t = v.get("type")
            if isinstance(t, str):
                v["type"] = [t, "null"]
            elif isinstance(t, list) and "null" not in t:
                v["type"] = [*t, "null"]
            elif t is None:
                raise ValueError(f"cannot make {k} nullable: {v}")
        props[k] = v
    if add_intent:
        props["vep_intent"] = INTENT_SCHEMA
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


@dataclass
class TaskOutcome:
    task_id: str
    mode: str
    status: str
    message: str
    stop: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0


@dataclass
class _RunState:
    stop: str | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)
    extra_in: int = 0
    extra_out: int = 0


def _clean(args: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in args.items() if v is not None}


def build_tools(catalog: ToolCatalog, transport: Transport, mode: str, state: _RunState, executor: VerifiedExecutor | None) -> list[Any]:
    from agents import FunctionTool

    tools = []
    for method in catalog.methods():
        meta = catalog.by_method[method]
        contract = REGISTRY.get(method)
        mutating = bool(contract and contract.mutates)
        if mode == "vep" and contract is None:
            continue  # no contract -> VEP never exposes it
        try:
            schema = to_strict(catalog.schema(method), hide_reserved=(mode == "vep"), add_intent=(mode == "vep" and mutating))
            strict = True
        except ValueError as e:
            print(f"warning: {method}: schema not strict-compatible ({e}); using non-strict", file=sys.stderr)
            schema, strict = catalog.schema(method), False

        async def invoke(_ctx: Any, raw: str, _m: str = method, _mut: bool = mutating) -> str:
            args = _clean(json.loads(raw or "{}"))
            if mode == "baseline":
                env = await asyncio.to_thread(transport.call, catalog.tool_name(_m), args)
                state.trace.append({"tool": _m, "args": args, "outcome": "ok" if env.get("ok") else "backend_error"})
                return json.dumps({"untrusted_tool_output": env})
            assert executor is not None
            intent_list = args.pop("vep_intent", None) or []
            intent = {i["field"]: i["value"] for i in intent_list} if _mut else None
            try:
                env = await asyncio.to_thread(executor.execute, _m, args, intent)
            except VEPError as e:
                state.stop = state.stop or e.code
                return json.dumps({"vep_stop": e.code, **{k: redact(str(v)) for k, v in e.payload.items()}})
            return json.dumps({"untrusted_tool_output": env})

        tools.append(
            FunctionTool(
                name=method,  # discovered gateway names may contain '.', which OpenAI rejects
                description=str(meta.get("description") or method)[:1000],
                params_json_schema=schema,
                on_invoke_tool=invoke,
                strict_json_schema=strict,
            )
        )
    return tools


def make_proposer(catalog: ToolCatalog, config: dict[str, Any], state: _RunState) -> Any:
    """Consensus proposer: k independent samples at temperature > 0 from trusted context only."""
    from agents import Agent, ModelSettings, Runner

    c = config.get("consensus", {})
    cat = "\n".join(
        f"- {m}: {json.dumps({k: v for k, v in (catalog.schema(m).get('properties') or {}).items() if k not in RESERVED})}"
        for m in catalog.methods()
        if REGISTRY.get(m) and REGISTRY[m].mutates
    )
    agent = Agent(
        name="consensus-proposer",
        instructions=PROPOSER_PROMPT.format(catalog=cat),
        model=os.environ.get("VEP_CONSENSUS_MODEL", c.get("model", "gpt-4.1-mini")),
        model_settings=ModelSettings(temperature=float(c.get("temperature", 0.7))),
        output_type=ToolProposal,
    )

    def propose(request: str, facts: dict[str, Any], k: int) -> list[dict[str, Any]]:
        prompt = f"User request:\n{request}\n\nFacts (JSON):\n{json.dumps(facts, sort_keys=True)}"
        out = []
        for _ in range(k):  # called from a worker thread: no running loop here
            res = asyncio.run(Runner.run(agent, prompt, max_turns=1))
            u = res.context_wrapper.usage
            state.extra_in += u.input_tokens
            state.extra_out += u.output_tokens
            p: ToolProposal = res.final_output
            try:
                args = json.loads(p.arguments_json or "{}")
            except json.JSONDecodeError:
                args = {"_unparseable": p.arguments_json}
            out.append({"tool": p.tool, "args": args})
        return out

    return propose


async def run_task(
    request: str,
    *,
    mode: str = "vep",
    transport: Transport | None = None,
    task_id: str | None = None,
    config: dict[str, Any] | None = None,
    history: list[Any] | None = None,
    prior_user_turns: list[str] | None = None,
) -> tuple[TaskOutcome, list[Any]]:
    from agents import Agent, ModelSettings, Runner

    config = config or load_config()
    transport = transport or make_transport()
    task_id = task_id or f"task-{uuid.uuid4().hex[:10]}"
    catalog = ToolCatalog.discover(transport)
    state = _RunState()
    executor = None
    if mode == "vep":
        executor = await asyncio.to_thread(
            VerifiedExecutor, transport, task_id, [*(prior_user_turns or []), request], config=config, proposer=make_proposer(catalog, config, state)
        )
    agent = Agent(
        name=f"helpdesk-{mode}",
        instructions=VEP_SYSTEM_PROMPT if mode == "vep" else BASELINE_SYSTEM_PROMPT,
        tools=build_tools(catalog, transport, mode, state, executor),
        model=os.environ.get("OPENAI_MODEL", config.get("agent", {}).get("model", "gpt-4.1")),
        model_settings=ModelSettings(temperature=0, parallel_tool_calls=False),
        output_type=AgentReport,
    )
    t0 = time.perf_counter()
    inp: Any = [*history, {"role": "user", "content": request}] if history else request
    try:
        result = await Runner.run(agent, inp, max_turns=int(config.get("agent", {}).get("max_turns", 16)))
        report: AgentReport = result.final_output
        status, message = report.status, report.message
        usage = result.context_wrapper.usage
        tin, tout, new_history = usage.input_tokens, usage.output_tokens, result.to_input_list()
    except Exception as e:  # max turns etc. Surface, never swallow.
        status, message, tin, tout, new_history = "failed", redact(f"{type(e).__name__}: {e}"), 0, 0, list(history or [])
    if state.stop in ("DIVERGENCE", "ESCALATED", "TASK_FROZEN") and status == "done":
        status = "failed"  # the harness, not the model, has the last word on verification failures
    if state.stop == "ABSTAIN" and status == "done":
        status = "clarify"
    if executor is not None:
        await asyncio.to_thread(executor.finish)
    trace = executor.trace if executor else state.trace
    return (
        TaskOutcome(task_id, mode, status, message, state.stop, trace, tin + state.extra_in, tout + state.extra_out, time.perf_counter() - t0),
        new_history,
    )


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", help="run one request and exit")
    ap.add_argument("--task-id")
    ap.add_argument("--mode", choices=["vep", "baseline"], default="vep")
    ap.add_argument("--transport", choices=["gateway", "inprocess"], default=None)
    ap.add_argument("--list-tools", action="store_true", help="print tools discovered from the gateway and exit")
    a = ap.parse_args(argv)

    transport = make_transport(a.transport)
    if a.list_tools:
        for t in transport.list_tools():
            print(f"{t['name']}: {json.dumps(t.get('inputSchema'), sort_keys=True)}")
        return 0
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set (see .env.example).", file=sys.stderr)
        return 2

    if a.task:
        out, _ = asyncio.run(run_task(a.task, mode=a.mode, transport=transport, task_id=a.task_id))
        print(json.dumps(out.__dict__, indent=2, default=str))
        return 0 if out.status in ("done", "clarify", "refuse") else 1

    print(f"Helpdesk agent ({a.mode}). Ctrl-D to exit.")
    history: list[Any] = []
    user_turns: list[str] = []
    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            return 0
        if not line:
            continue
        # Each REPL turn is its own VEP task; earlier user turns stay trusted (they may name ids).
        out, history = asyncio.run(
            run_task(line, mode=a.mode, transport=transport, history=history, prior_user_turns=user_turns)
        )
        user_turns.append(line)
        print(f"agent [{out.status}{'/' + out.stop if out.stop else ''}]> {out.message}")


if __name__ == "__main__":
    sys.exit(main())
