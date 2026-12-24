"""Tamper-evident, append-only JSONL ledger.

Each entry stores ``prev_hash`` (the previous entry's ``hash``) and its own ``hash`` =
SHA-256 of the canonical JSON of the entry without ``hash``. Editing, deleting or
reordering any line breaks the chain from that point on.

CLI:
    python -m vep.ledger verify [--path logs/ledger.jsonl]
    python -m vep.ledger replay TASK_ID [--path ...]   # replays against a fresh seeded DB
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vep.canonical import canonical_json, sha256_hex

GENESIS = "0" * 64


class Ledger:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._prev = self._last_hash()
        self._seq = self._count()

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return [ln for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def _last_hash(self) -> str:
        lines = self._lines()
        return str(json.loads(lines[-1])["hash"]) if lines else GENESIS

    def _count(self) -> int:
        return len(self._lines())

    def append(self, task_id: str, kind: str, **fields: Any) -> dict[str, Any]:
        """ponytail: single-writer (one agent process per ledger file); add flock if that changes."""
        entry: dict[str, Any] = {
            "seq": self._seq,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prev_hash": self._prev,
            "task_id": task_id,
            "kind": kind,
            **fields,
        }
        normal: dict[str, Any] = json.loads(canonical_json(entry))  # normalise to JSON types before hashing
        normal["hash"] = sha256_hex(canonical_json(normal))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(canonical_json(normal) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._prev, self._seq = normal["hash"], self._seq + 1
        return normal

    def entries(self) -> list[dict[str, Any]]:
        return [json.loads(ln) for ln in self._lines()]


def verify_chain(path: Path | str) -> tuple[bool, list[str]]:
    """Return (ok, problems). Detects edits, deletions, insertions and reordering, plus
    write-ahead ``commit_intent`` entries with no recorded outcome (crash mid-commit).
    It does NOT detect truncation of the tail or a fully re-hashed rewrite (no external anchor)."""
    problems: list[str] = []
    parsed: list[dict[str, Any]] = []
    prev = GENESIS
    p = Path(path)
    if not p.exists():
        return True, []
    for i, line in enumerate(ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"line {i + 1}: not valid JSON")
            break
        claimed = e.pop("hash", None)
        if e.get("seq") != i:
            problems.append(f"line {i + 1}: seq {e.get('seq')} != {i} (deleted/reordered line)")
        if e.get("prev_hash") != prev:
            problems.append(f"line {i + 1}: prev_hash does not match previous entry")
        actual = sha256_hex(canonical_json(e))
        if claimed != actual:
            problems.append(f"line {i + 1}: hash mismatch (entry was modified)")
        prev = str(claimed)
        parsed.append(e)
    for e in unresolved_intents(parsed):
        problems.append(f"seq {e['seq']}: commit_intent {e.get('idempotency_key')} has no outcome (crash mid-commit?); start an executor to reconcile")
    return not problems, problems


def unresolved_intents(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    done = {e.get("idempotency_key") for e in entries if e.get("kind") in ("commit", "compensation")}
    return [e for e in entries if e.get("kind") == "commit_intent" and e.get("idempotency_key") not in done]


def reconcile(ledger: Ledger, call: Callable[[str, dict[str, Any]], dict[str, Any]]) -> int:
    """Resolve intents left by a crash between the backend commit and the ledger write.
    A dry run with the recorded key asks the backend whether that key was committed
    (it returns the stored outcome with idempotent_replay=true and writes nothing)."""
    pending = unresolved_intents(ledger.entries())
    for e in pending:
        probe = call(e["tool"], {**e["args"], "dry_run": True, "idempotency_key": e["idempotency_key"]})
        ledger.append(
            e["task_id"], e.get("phase", "commit"), tool=e["tool"], args=e["args"], idempotency_key=e["idempotency_key"],
            result=probe, committed=bool(probe.get("ok") and probe.get("idempotent_replay")), recovered=True,
        )
    return len(pending)


def committed_calls(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mutations that actually reached the backend (commits and compensations)."""
    return [e for e in entries if e["kind"] in ("commit", "compensation") and e.get("committed")]


def replay(task_id: str, path: Path | str) -> tuple[bool, str]:
    """Rebuild a fresh seeded DB, re-apply every committed mutation in ledger order up to
    and including ``task_id``, and compare state fingerprints recorded in the ledger."""
    ok, problems = verify_chain(path)
    if not ok:
        return False, "ledger chain invalid: " + "; ".join(problems)
    entries = Ledger(path).entries()
    if not any(e["task_id"] == task_id for e in entries):
        return False, f"task {task_id} not in ledger"

    from agent.mcp_client import InProcessTransport  # local import: replay is a CLI concern
    from scripts.seed_data import seed
    from vep.contracts import StateView

    with tempfile.TemporaryDirectory() as td:
        db_file = Path(td) / "replay.db"
        seed(db_file)
        transport = InProcessTransport(db_file)

        def fingerprint() -> str:
            from vep.canonical import strip_volatile

            return sha256_hex(canonical_json(strip_volatile(StateView(transport.call_method).snapshot())))

        seed_fp = fingerprint()
        for e in entries:
            if e["kind"] == "task_start":
                if fingerprint() != e["state_fingerprint"] and e["state_fingerprint"] == seed_fp:
                    seed(db_file)  # the DB was re-seeded before this task in the original run
                if e["task_id"] == task_id and fingerprint() != e["state_fingerprint"]:
                    return False, "replayed pre-state differs from recorded pre-state (writes outside VEP?)"
            if e["kind"] in ("commit", "compensation") and e.get("committed"):
                args = {**e["args"], "dry_run": False, "idempotency_key": e["idempotency_key"]}
                env = transport.call_method(e["tool"], args)
                if not env.get("ok"):
                    return False, f"seq {e['seq']}: replayed call failed: {env.get('error')}"
            if e["kind"] == "task_end" and e["task_id"] == task_id:
                got = fingerprint()
                if got != e["state_fingerprint"]:
                    return False, f"final state differs: replay={got[:12]} recorded={e['state_fingerprint'][:12]}"
                return True, f"task {task_id}: replayed final state matches ({got[:12]})"
    return False, f"task {task_id} has no task_end entry"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vep.ledger")
    ap.add_argument("cmd", choices=["verify", "replay"])
    ap.add_argument("task", nargs="?")
    ap.add_argument("--path", default=os.environ.get("VEP_LEDGER_PATH", "logs/ledger.jsonl"))
    a = ap.parse_args(argv)
    if a.cmd == "verify":
        ok, problems = verify_chain(a.path)
        print("ledger OK" if ok else "LEDGER PROBLEMS:\n  " + "\n  ".join(problems))
        return 0 if ok else 1
    if not a.task:
        ap.error("replay needs TASK")
    ok, msg = replay(a.task, a.path)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
