"""Guard: agent-side middleware wrapping the MCP client.

``Guard`` does per-call admission control:
  1. policy: the tool exists, has a contract, and (if mutating) is whitelisted;
  2. canonicalisation: trim, normalise enums, ISO-8601 -> UTC;
  3. JSON-schema validation against the schema DISCOVERED from the gateway;
  4. contract parameter rules (id formats);
  5. semantic preconditions via read-only MCP calls;
  6. prompt-injection scope: mutations may only target entities the *user* named.
Rejections are machine-readable so the LLM can self-correct; after ``max_retries``
rejections in a task the task escalates to a human.

``VerifiedExecutor`` chains every VEP layer for one task:
Guard -> Consensus (high risk) -> Two-Phase Commit -> Shadow Oracle -> Post-Verify /
Rollback, recording everything in the tamper-evident Ledger.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from vep import (
    REPO_ROOT,
    AbstainRequired,
    ApprovalRequired,
    DivergenceAlert,
    EscalationRequired,
    GuardRejection,
    TaskFrozen,
    ToolCatalog,
    Transport,
    load_config,
)
from vep.canonical import CanonicalisationError, canonical_json, idempotency_key, normalise_args, sha256_hex, strip_volatile
from vep.consensus import ConsensusGate, Proposer, risk_tier
from vep.contracts import REGISTRY, Contract, Ctx, StateView
from vep.ledger import Ledger, reconcile
from vep.oracle import Oracle, compare, write_report
from vep.twophase import TwoPhaseCommit
from vep.verify import check_post, check_pre, entity_restored, escalate, plan_compensation

# (method, args, dry-run diff, intent) -> None, or raise ApprovalRequired
Approve = Callable[[str, dict[str, Any], list[dict[str, Any]], dict[str, Any] | None], None]

RESERVED = ("dry_run", "idempotency_key", "expected_version")
FREE_TEXT = ("title", "description", "comments", "body", "requester", "email")


@dataclass(frozen=True)
class Policy:
    allowed_mutations: frozenset[str]
    max_retries: int
    max_mutations: int
    scope_mode: str
    require_intent: bool

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> Policy:
        t = cfg.get("task", {})
        return cls(
            allowed_mutations=frozenset(cfg.get("tools", {}).get("allowed_mutations", [])),
            max_retries=int(t.get("max_retries", 3)),
            max_mutations=int(t.get("max_mutations_per_task", 5)),
            scope_mode=str(t.get("scope_mode", "strict")),
            require_intent=bool(t.get("require_intent", True)),
        )


def fingerprint(snapshot: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(strip_volatile(snapshot)))


class Guard:
    def __init__(self, catalog: ToolCatalog, policy: Policy) -> None:
        self.catalog = catalog
        self.policy = policy

    def contract(self, method: str) -> Contract:
        if method not in REGISTRY or method not in self.catalog.by_method:
            raise GuardRejection(f"unknown tool {method!r}", reason="UNKNOWN_TOOL", known=self.catalog.methods())
        return REGISTRY[method]

    def authorize(self, contract: Contract) -> None:
        if contract.mutates and contract.method not in self.policy.allowed_mutations:
            raise GuardRejection(f"{contract.method} is not permitted for this agent", reason="NOT_PERMITTED")

    def canonicalise(self, method: str, raw: dict[str, Any]) -> dict[str, Any]:
        contract = self.contract(method)
        if not isinstance(raw, dict):
            raise GuardRejection("arguments must be a JSON object", reason="SCHEMA_VIOLATION")
        bad = [k for k in RESERVED if k in raw]
        if bad:
            raise GuardRejection("dry_run / idempotency_key / expected_version are controlled by VEP; omit them", reason="RESERVED_PARAM", fields=bad)
        try:
            args = normalise_args(raw, enums=contract.enums, datetimes=contract.datetimes)
        except CanonicalisationError as e:
            raise GuardRejection(e.message, reason="BAD_ARGUMENT", field=e.field) from e
        schema = self.catalog.schema(method)
        props = {k: v for k, v in (schema.get("properties") or {}).items() if k not in RESERVED}
        unknown = sorted(set(args) - set(props))
        if unknown:
            raise GuardRejection(f"unknown argument(s) {unknown}", reason="SCHEMA_VIOLATION", allowed=sorted(props))
        checked = {**schema, "properties": props, "required": [r for r in schema.get("required", []) if r not in RESERVED]}
        errors = sorted(Draft202012Validator(checked).iter_errors(args), key=lambda x: list(x.path))
        if errors:
            first = errors[0]
            raise GuardRejection(first.message, reason="SCHEMA_VIOLATION", field=".".join(str(p) for p in first.path) or None)
        fmt = contract.check_params(args)
        if fmt:
            raise GuardRejection(fmt[0]["message"], reason="BAD_FORMAT", field=fmt[0]["field"])
        return args

    def scope(self, contract: Contract, args: dict[str, Any], trusted: list[str], created: set[str], view: StateView) -> None:
        """Mutations may only target entities named in the USER's messages (or created in
        this task). Tool results are untrusted, so text inside them can never widen scope."""
        if self.policy.scope_mode == "off" or contract.target is None:
            return
        tgt = contract.target(args)
        if tgt is None:
            return
        kind, ident = tgt
        text = "\n".join(trusted)
        if ident in created:
            return
        if kind == "ticket":
            m = re.match(r"^T-0*(\d+)$", ident)
            if m and re.search(rf"\bT-?0*{m.group(1)}\b", text, re.IGNORECASE):
                return
        if kind == "engineer":
            if re.search(rf"\b{re.escape(ident)}\b", text, re.IGNORECASE):
                return
            e = view.engineer(ident)
            if e and any(re.search(rf"\b{re.escape(n)}\b", text, re.IGNORECASE) for n in (e["name"], e["name"].split()[0])):
                return
        raise GuardRejection(
            f"{kind} {ident} was not named by the user",
            reason="OUT_OF_SCOPE",
            target=ident,
            hint="Only modify entities the user explicitly referenced. Ask the user to confirm the exact id.",
        )


class VerifiedExecutor:
    """One instance per task. Not thread-safe (one task = one sequential agent loop)."""

    def __init__(
        self,
        transport: Transport,
        task_id: str,
        trusted_text: list[str],
        *,
        config: dict[str, Any] | None = None,
        ledger: Ledger | None = None,
        proposer: Proposer | None = None,
        reports_dir: Path | None = None,
        approve: Approve | None = None,
    ) -> None:
        self.approve = approve
        self.config = config or load_config()
        self.transport = transport
        self.task_id = task_id
        self.trusted = list(trusted_text)
        self.catalog = ToolCatalog.discover(transport)
        self.policy = Policy.from_config(self.config)
        self.guard = Guard(self.catalog, self.policy)
        self.ledger = ledger or Ledger(REPO_ROOT / self.config.get("ledger", {}).get("path", "logs/ledger.jsonl"))
        self.reports_dir = reports_dir or REPO_ROOT / self.config.get("reports_dir", "logs")
        c = self.config.get("consensus", {})
        self.gate = ConsensusGate(proposer, k=int(c.get("k", 3)))
        self.tpc = TwoPhaseCommit(self._raw, task_id)
        self.frozen = False
        self.rejections = 0
        self.mutations = 0
        self.step = 0  # index of the next commit attempt; part of its idempotency key
        self.created: set[str] = set()
        self.trace: list[dict[str, Any]] = []
        recovered = reconcile(self.ledger, self._raw)  # crash recovery for earlier tasks
        if recovered:
            self.ledger.append(task_id, "reconciled", intents=recovered)
        snap = StateView(self._raw).snapshot()
        self.oracle = Oracle.from_snapshot(snap)
        self.ledger.append(task_id, "task_start", state_fingerprint=fingerprint(snap), request_sha=sha256_hex("\n".join(self.trusted)))

    # ------------------------------------------------------------------ plumbing
    def _raw(self, method: str, args: dict[str, Any]) -> dict[str, Any]:
        return self.transport.call(self.catalog.tool_name(method), args)

    def add_user_message(self, text: str) -> None:
        """Only the user's own words are trusted; they may widen the mutation scope."""
        self.trusted.append(text)

    def _ms(self, t0: float) -> float:
        return round((time.perf_counter() - t0) * 1000, 2)

    # ------------------------------------------------------------------ entry point
    def execute(self, method: str, raw_args: dict[str, Any], intent: dict[str, Any] | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            out = self._execute(method, raw_args, intent, t0)
            self.trace.append({"tool": method, "args": raw_args, "outcome": "ok" if out.get("ok") else "backend_error"})
            return out
        except GuardRejection as r:
            self.rejections += 1
            self.trace.append({"tool": method, "args": raw_args, "outcome": "rejected", "error": r.payload})
            self.ledger.append(self.task_id, "reject", tool=method, args=raw_args, error=r.payload, latency_ms=self._ms(t0))
            if self.rejections > self.policy.max_retries:
                path = escalate(self.reports_dir, self.task_id, {"reason": "too many rejected calls", "trace": self.trace})
                self.ledger.append(self.task_id, "escalation", reason="max_retries", evidence=str(path))
                raise EscalationRequired("too many rejected tool calls; escalated to a human", evidence=str(path)) from r
            return {"ok": False, "error": {**r.payload, "retries_left": self.policy.max_retries - self.rejections}}
        except (AbstainRequired, ApprovalRequired, DivergenceAlert, EscalationRequired, TaskFrozen) as e:
            self.trace.append({"tool": method, "args": raw_args, "outcome": e.code, "error": e.payload})
            raise

    def _execute(self, method: str, raw_args: dict[str, Any], intent: dict[str, Any] | None, t0: float) -> dict[str, Any]:
        contract = self.guard.contract(method)
        self.guard.authorize(contract)
        args = self.guard.canonicalise(method, raw_args)

        if not contract.mutates:
            env = self._raw(method, args)
            problems = compare(method, args, env, self.oracle.call(method, args))
            self.ledger.append(
                self.task_id, "read", tool=method, args=args, result_sha=sha256_hex(canonical_json(env)),
                oracle_verdict="agree" if not problems else "diverge", latency_ms=self._ms(t0),
            )
            if problems:
                self._diverge(method, args, problems)
            return env

        if self.frozen:
            raise TaskFrozen("mutations are frozen for this task after a divergence alert")
        if self.mutations >= self.policy.max_mutations:
            raise GuardRejection("mutation budget for this task exhausted", reason="BUDGET_EXHAUSTED")
        if self.policy.require_intent and not intent:
            raise GuardRejection("mutating calls must state vep_intent {field: new_value}", reason="MISSING_INTENT")

        pre = StateView(self._raw).pin(args)
        ctx = Ctx(args, pre)
        errs = check_pre(contract, ctx)
        if errs:
            raise GuardRejection("precondition failed", reason="PRECONDITION_FAILED", errors=errs)
        self.guard.scope(contract, args, self.trusted, self.created, pre)

        if risk_tier(method, args, self.config) == "high":
            facts = {**self._facts(args, pre), "step": {"tool": method, "target": list(contract.target(args) or ()) if contract.target else []}}
            verdict = self.gate.vote(method, args, "\n".join(self.trusted), facts, self.guard.canonicalise)
            self.ledger.append(self.task_id, "consensus", tool=method, args=args, agreed=verdict.agreed, votes=verdict.votes, reason=verdict.reason)
            if not verdict.agreed:
                raise AbstainRequired(f"high-risk call not confirmed: {verdict.reason}. Ask the user to confirm.", votes=verdict.votes)

        # Phase 1: preview (pinned to the version VEP read, so a concurrent write is caught here or at commit)
        extra = self._version_arg(method, args, pre)
        preview = self.tpc.preview(method, args, extra)
        if _code(preview) == "VERSION_CONFLICT":
            self._stale()
        problems = self.tpc.check(contract, ctx, preview, intent)
        if problems:
            raise GuardRejection("dry-run preview does not match contract/intent", reason="PREVIEW_MISMATCH", problems=problems, preview=preview.get("diff"))
        prev_div = compare(method, args, preview, self.oracle.call(method, {**args, "dry_run": True}))
        if prev_div:
            self._diverge(method, args, prev_div)

        if self.approve:  # human approval sits between preview and commit; raises to hold the write
            self.approve(method, args, preview.get("diff") or [], intent)

        # Phase 2: commit (write-ahead intent first, so a crash before the outcome entry is recoverable)
        key = self.tpc.key(method, args, self.step)
        self.step += 1
        self.ledger.append(self.task_id, "commit_intent", phase="commit", tool=method, args=args, idempotency_key=key)
        env = self.tpc.commit(method, args, key, extra)
        self.mutations += 1
        replayed = bool(env.get("idempotent_replay"))
        committed = bool(env.get("ok")) and not replayed
        if not committed:
            self.ledger.append(
                self.task_id, "commit", tool=method, args=args, idempotency_key=key, dry_run_diff=preview.get("diff"),
                result=env, postconditions={}, oracle_verdict="n/a", latency_ms=self._ms(t0), committed=False, replayed=replayed,
            )
            if _code(env) == "VERSION_CONFLICT":
                self._stale()
            if replayed:  # this exact step already committed earlier (resumed task): say so, never pass it off as fresh
                return {**env, "vep": {"verified": False, "idempotent_replay": True}}
            return env

        oracle_problems = compare(method, args, env, self.oracle.call(method, {**args, "dry_run": False, "idempotency_key": key}))
        if env.get("diff") != preview.get("diff"):
            oracle_problems.append("commit diff differs from dry_run preview")
        post = StateView(self._raw)
        ctx.post, ctx.result = post, env.get("data")
        oracle_problems += self._state_divergence(method, args, env, post)
        postconds = check_post(contract, ctx)
        failed = sorted(k for k, ok in postconds.items() if not ok)
        oracle_verdict = "agree" if not oracle_problems else "diverge"
        entry = self.ledger.append(
            self.task_id, "commit", tool=method, args=args, idempotency_key=key, dry_run_diff=preview.get("diff"),
            result=env, postconditions=postconds, oracle_verdict=oracle_verdict, oracle_problems=oracle_problems,
            latency_ms=self._ms(t0), committed=True,
        )
        data = env.get("data")
        if method == "create_ticket" and isinstance(data, dict):
            self.created.add(str(data.get("id")))
        if failed or oracle_problems:
            return self._recover(contract, method, args, pre, post, env, failed, oracle_problems)
        return {**env, "vep": {"verified": True, "postconditions": postconds, "oracle": oracle_verdict, "ledger_seq": entry["seq"]}}

    # ------------------------------------------------------------------ helpers
    def _version_arg(self, method: str, args: dict[str, Any], view: StateView) -> dict[str, Any]:
        """expected_version for ticket writes, when the backend offers it (optimistic lock)."""
        if "expected_version" not in (self.catalog.schema(method).get("properties") or {}) or "ticket_id" not in args:
            return {}
        t = view.ticket(args["ticket_id"])
        return {"expected_version": t["version"]} if t and t.get("version") else {}

    def _stale(self) -> None:
        self.oracle = Oracle.from_snapshot(StateView(self._raw).snapshot())  # someone else wrote: resync, do not blame the backend
        raise GuardRejection("the ticket changed since it was read (another writer); re-read it and retry", reason="STALE_STATE")

    def _facts(self, args: dict[str, Any], view: StateView) -> dict[str, Any]:
        """Structured facts for consensus proposers. Free-text fields are removed because
        they are attacker-controllable (prompt-injection carriers)."""
        facts: dict[str, Any] = {"engineers": [{k: e[k] for k in ("id", "name", "available")} for e in view.engineers()]}
        facts["oncall_slots"] = view.slots()
        if "ticket_id" in args and (t := view.ticket(args["ticket_id"])):
            facts["ticket"] = {k: v for k, v in t.items() if k not in FREE_TEXT}
        return facts

    def _state_divergence(self, method: str, args: dict[str, Any], env: dict[str, Any], post: StateView) -> list[str]:
        out = []
        tids = [args["ticket_id"]] if "ticket_id" in args else []
        if method == "create_ticket" and isinstance(env.get("data"), dict):
            tids.append(env["data"]["id"])
        for tid in tids:
            a, b = strip_volatile(post.ticket(tid)), strip_volatile(self.oracle.tickets.get(tid))
            if a != b:
                out.append(f"state of {tid}: backend={canonical_json(a)} oracle={canonical_json(b)}")
        if "engineer_id" in args and method == "book_oncall_slot":
            a, b = (post.engineer(args["engineer_id"]) or {}).get("oncall_slots"), self.oracle.engineers.get(args["engineer_id"], {}).get("oncall_slots")
            if a != b:
                out.append(f"oncall slots of {args['engineer_id']}: backend={a} oracle={b}")
        return out

    def _diverge(self, method: str, args: dict[str, Any], problems: list[str]) -> None:
        self.frozen = True
        report = write_report(self.reports_dir, self.task_id, {"task_id": self.task_id, "tool": method, "args": args, "problems": problems})
        self.ledger.append(self.task_id, "divergence", tool=method, args=args, problems=problems, report=str(report))
        raise DivergenceAlert("backend and shadow oracle disagree; mutations frozen", report=str(report), problems=problems)

    def _recover(
        self, contract: Contract, method: str, args: dict[str, Any], pre: StateView, post: StateView,
        env: dict[str, Any], failed: list[str], oracle_problems: list[str],
    ) -> dict[str, Any]:
        plan = plan_compensation(contract, pre, post, args)
        restored = False
        if plan is not None:
            # Each undo is pinned to the version OUR commit produced: if anyone wrote after us,
            # the backend refuses and we escalate instead of overwriting their change.
            data = env.get("data")
            version = data.get("version") if isinstance(data, dict) else None
            for i, (m, a) in enumerate(plan):
                k = idempotency_key("compensate:" + m, a, self.task_id, f"{self.step - 1}.{i}")
                pin = {"expected_version": version} if version and "expected_version" in (self.catalog.schema(m).get("properties") or {}) else {}
                self.ledger.append(self.task_id, "commit_intent", phase="compensation", tool=m, args=a, idempotency_key=k)
                res = self._raw(m, {**a, **pin, "dry_run": False, "idempotency_key": k})
                self.ledger.append(
                    self.task_id, "compensation", tool=m, args=a, idempotency_key=k, result=res,
                    committed=bool(res.get("ok")) and not res.get("idempotent_replay"),
                )
                if not res.get("ok"):
                    break
                rd = res.get("data")
                version = rd.get("version") if isinstance(rd, dict) else None
            restored = entity_restored(pre, StateView(self._raw), args)
        self.oracle = Oracle.from_snapshot(StateView(self._raw).snapshot())  # resync with reality
        evidence = {
            "task_id": self.task_id, "tool": method, "args": args, "result": env, "failed_postconditions": failed,
            "oracle_problems": oracle_problems, "compensation_plan": plan, "restored": restored,
            "pre_target": pre.ticket(args["ticket_id"]) if "ticket_id" in args else None, "trace": self.trace,
        }
        if oracle_problems:
            self.frozen = True
            report = write_report(self.reports_dir, self.task_id, evidence)
            esc = None if restored else str(escalate(self.reports_dir, self.task_id, evidence))
            self.ledger.append(self.task_id, "divergence", tool=method, args=args, problems=oracle_problems, report=str(report), restored=restored, escalation=esc)
            raise DivergenceAlert(
                "backend and shadow oracle disagree; " + ("change rolled back" if restored else "could NOT roll back, escalated"),
                report=str(report), restored=restored, escalation=esc, failed_postconditions=failed, problems=oracle_problems,
            )
        if restored:
            return {"ok": False, "error": {"code": "ROLLED_BACK", "message": "postconditions failed; change was compensated", "failed": failed}}
        path = escalate(self.reports_dir, self.task_id, evidence)
        self.ledger.append(self.task_id, "escalation", reason="postcondition_failed", failed=failed, evidence=str(path))
        raise EscalationRequired("postconditions failed and no safe compensation exists", evidence=str(path), failed=failed)

    def finish(self) -> str:
        fp = fingerprint(StateView(self._raw).snapshot())
        self.ledger.append(self.task_id, "task_end", state_fingerprint=fp, mutations=self.mutations, rejections=self.rejections)
        return fp


def _code(env: dict[str, Any]) -> str | None:
    err = env.get("error")
    return err.get("code") if isinstance(err, dict) else None
