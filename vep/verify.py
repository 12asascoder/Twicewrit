"""Post-verification and rollback.

After a commit, re-read state through read-only tools and assert the contract's
``ensures`` plus global ``INVARIANTS``. On failure, plan a compensating action from the
registry (field-level RESTORERS) or escalate to a human with a full evidence bundle.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vep.canonical import VOLATILE_FIELDS, canonical_json, sha256_hex, strip_volatile
from vep.contracts import INVARIANTS, RESTORERS, Contract, Ctx, StateView


def check_post(contract: Contract, ctx: Ctx) -> dict[str, bool]:
    """Evaluate every postcondition and invariant. An exception counts as a failure."""
    out: dict[str, bool] = {}
    for cond in (*contract.ensures, *INVARIANTS):
        try:
            out[cond.name] = bool(cond.check(ctx))
        except Exception:
            out[cond.name] = False
    return out


def check_pre(contract: Contract, ctx: Ctx) -> list[dict[str, Any]]:
    errs = []
    for cond in contract.requires:
        try:
            passed = bool(cond.check(ctx))
        except Exception as e:
            passed, cond_hint = False, f"{cond.hint} ({type(e).__name__})"
        else:
            cond_hint = cond.hint
        if not passed:
            errs.append({"code": "PRECONDITION_FAILED", "condition": cond.name, "message": cond_hint})
    return errs


def plan_compensation(contract: Contract, pre: StateView, post: StateView, args: dict[str, Any]) -> list[tuple[str, dict[str, Any]]] | None:
    """Return the calls that restore the pre-state of the target entity, or None when the
    method has no safe compensation (inserts cannot be undone through the public API)."""
    if contract.compensation != "restore" or "ticket_id" not in args:
        return None
    tid = args["ticket_id"]
    before, after = pre.ticket(tid), post.ticket(tid)
    if before is None or after is None:
        return None
    calls: list[tuple[str, dict[str, Any]]] = []
    for (table, field), build in RESTORERS:
        if table == "tickets" and before[field] != after[field]:
            call = build(tid, before[field])
            if call is None:
                return None
            calls.append(call)
    if any(before[f] != after[f] for f in after if f not in ("assignee", "status", "comments", *VOLATILE_FIELDS)):
        return None  # a field we cannot restore changed
    return calls


def entity_restored(pre: StateView, post: StateView, args: dict[str, Any]) -> bool:
    tid = args.get("ticket_id")
    if tid is None:
        return False
    return bool(strip_volatile(pre.ticket(tid)) == strip_volatile(post.ticket(tid)))


def escalate(reports_dir: Path, task_id: str, evidence: dict[str, Any]) -> Path:
    d = reports_dir / "escalations"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{task_id}-{sha256_hex(canonical_json(evidence))[:8]}.json"
    p.write_text(json.dumps(evidence, indent=2, sort_keys=True, default=str))
    return p
