"""Deterministic VEP walkthrough (no LLM needed). Shows the dry-run diff, the oracle
verdict and the ledger entry for one mutation, then verifies and replays the ledger.

    python -m scripts.demo            # happy path
    python -m scripts.demo --bug      # backend bug injected -> oracle catches it, rollback

Transport: in-process by default; set GG_MCP_URL to drive a running gateway instead
(for --bug the gateway itself must be started with HELPDESK_INJECT_BUG=status_clears_assignee).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.mcp_client import make_transport
from scripts.seed_data import seed
from vep import REPO_ROOT, DivergenceAlert, load_config
from vep.guard import VerifiedExecutor
from vep.ledger import Ledger, replay, verify_chain


def show(title: str, obj: object) -> None:
    print(f"\n=== {title}\n{json.dumps(obj, indent=2, sort_keys=True, default=str)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bug", action="store_true")
    a = ap.parse_args()
    db_file = Path(os.environ.get("HELPDESK_DB_PATH", REPO_ROOT / "data" / "helpdesk.db"))
    os.environ["HELPDESK_DB_PATH"] = str(db_file)
    seed(db_file)
    if a.bug:
        os.environ["HELPDESK_INJECT_BUG"] = "status_clears_assignee"
    cfg = load_config()
    ledger = Ledger(REPO_ROOT / cfg["ledger"]["path"])
    task_id = f"demo-{uuid.uuid4().hex[:8]}"
    request = "Reopen ticket T-0004, the printer is jamming again."
    print(f"task {task_id}: {request!r}  (bug injected: {a.bug})")
    x = VerifiedExecutor(make_transport(), task_id, [request], config=cfg, ledger=ledger)

    show("dry_run preview (what WOULD change)", x.tpc.preview("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}))
    try:
        res = x.execute("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}, intent={"status": "in_progress"})
        show("verified commit", res)
    except DivergenceAlert as e:
        show("DIVERGENCE ALERT (caught by shadow oracle + postconditions)", e.payload)
    finally:
        os.environ.pop("HELPDESK_INJECT_BUG", None)

    t = x.execute("get_ticket", {"ticket_id": "T-0004"})["data"]
    show("T-0004 now", {k: t[k] for k in ("id", "status", "assignee")})
    x.finish()
    commit = [e for e in ledger.entries() if e["task_id"] == task_id and e["kind"] == "commit"][-1]
    show("ledger entry", {k: commit[k] for k in ("seq", "prev_hash", "hash", "tool", "args", "dry_run_diff", "postconditions", "oracle_verdict", "latency_ms")})
    ok, problems = verify_chain(ledger.path)
    print(f"\nledger chain: {'OK' if ok else problems}")
    ok2, msg = replay(task_id, ledger.path)
    print(f"replay: {msg}")
    if a.bug:
        restored = t["status"] == "resolved" and t["assignee"] == "E-002"
        print(f"\nbug demo: {'CAUGHT AND ROLLED BACK' if restored else 'NOT RESTORED - see logs/escalations'}")
        return 0 if restored and ok and ok2 else 1
    return 0 if ok and ok2 else 1


if __name__ == "__main__":
    sys.exit(main())
