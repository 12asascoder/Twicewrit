"""Two-Phase Commit: dry_run -> compare -> commit with a deterministic idempotency key.

Phase 1 (preview): call the tool with dry_run=True; the backend validates fully and
returns the exact diff it would apply.
Check: the preview diff must equal (a) the Contract's expected effect and (b) the
agent's stated intent (vep_intent: {field: expected_new_value}).
Phase 2 (commit): call again with dry_run=False and idempotency_key = hash(method +
canonical args + task id). Re-sending the same commit is a backend-side no-op.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from vep.canonical import idempotency_key, normalise_enum
from vep.contracts import PRIORITIES, STATUSES, Contract, Ctx

Caller = Callable[[str, dict[str, Any]], dict[str, Any]]


def effect_problems(expected: list[dict[str, Any]], diff: list[dict[str, Any]]) -> list[str]:
    """Exact structural comparison of a contract's expected effect with a backend diff."""
    if len(expected) != len(diff):
        return [f"expected {len(expected)} change(s), preview has {len(diff)}"]
    problems = []
    for exp, got in zip(expected, diff, strict=True):
        if (exp["op"], exp["table"]) != (got.get("op"), got.get("table")):
            problems.append(f"expected {exp['op']} on {exp['table']}, got {got.get('op')} on {got.get('table')}")
            continue
        if exp["key"] is not None and exp["key"] != got.get("key"):
            problems.append(f"expected key {exp['key']}, got {got.get('key')}")
        got_changes = got.get("changes") or {}
        if set(exp["changes"]) != set(got_changes):
            problems.append(f"changed fields {sorted(got_changes)} != expected {sorted(exp['changes'])}")
            continue
        for f, after in exp["changes"].items():
            if got_changes[f][1] != after:
                problems.append(f"{f}: preview sets {got_changes[f][1]!r}, contract expects {after!r}")
    return problems


def _norm_intent_value(field: str, v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        if field == "status":
            return normalise_enum(v, STATUSES, field)
        if field == "priority":
            return normalise_enum(v, PRIORITIES, field)
    return v


def intent_problems(intent: dict[str, Any] | None, diff: list[dict[str, Any]]) -> list[str]:
    """Every field the agent says it will change must be changed to exactly that value."""
    if not intent:
        return []
    after: dict[str, Any] = {}
    for d in diff:
        for f, (_, new) in (d.get("changes") or {}).items():
            after[f] = new
    problems = []
    for f, v in intent.items():
        try:
            want = _norm_intent_value(f, v)
        except ValueError as e:
            problems.append(f"intent.{f}: {e}")
            continue
        if f not in after:
            problems.append(f"intent says {f} -> {want!r}, but the call does not change {f}")
        elif after[f] != want:
            problems.append(f"intent says {f} -> {want!r}, but the call sets {after[f]!r}")
    return problems


class TwoPhaseCommit:
    def __init__(self, call: Caller, task_id: str) -> None:
        self.call = call
        self.task_id = task_id

    def preview(self, method: str, args: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.call(method, {**args, **(extra or {}), "dry_run": True, "idempotency_key": None})

    def check(self, contract: Contract, ctx: Ctx, preview: dict[str, Any], intent: dict[str, Any] | None) -> list[str]:
        if not preview.get("ok"):
            return [f"dry_run rejected by backend: {preview.get('error')}"]
        diff = preview.get("diff") or []
        expected = contract.effect(ctx) if contract.effect else []
        return effect_problems(expected, diff) + intent_problems(intent, diff)

    def key(self, method: str, args: dict[str, Any], step: int) -> str:
        return idempotency_key(method, args, self.task_id, step)

    def commit(self, method: str, args: dict[str, Any], key: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """``extra`` carries expected_version: the backend rejects the write if the entity
        changed since VEP read its pre-state (optimistic concurrency, no TOCTOU window)."""
        return self.call(method, {**args, **(extra or {}), "dry_run": False, "idempotency_key": key})
