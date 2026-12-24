"""A/B eval harness: baseline agent (raw MCP tools) vs VEP agent, same dataset, same model.

    python -m evals.run_evals                      # both modes, k=5, all scenarios
    python -m evals.run_evals --k 1 --limit 10     # quick smoke run
    python -m evals.run_evals --from-runs evals/results/runs-XXXX.jsonl   # re-score only

Every run starts from a freshly seeded DB. With the MCP transport (VEP_MCP_URL set),
the server must serve the same HELPDESK_DB_PATH this harness re-seeds.
Without a reachable model, writes a "not yet run" report and exits 0. Numbers are never
fabricated: evals/report.md is generated only from logged runs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.metrics import aggregate, bootstrap_diff, invariant_violations, score_run, state_diff, wilson
from vep import REPO_ROOT, ToolCatalog, load_config
from vep.canonical import strip_volatile
from vep.contracts import StateView
from vep.ledger import Ledger

HERE = Path(__file__).resolve().parent
REPORT = HERE / "report.md"
RESULTS = HERE / "results"

PLACEHOLDER = """# VEP evaluation report

**Status: not yet run.** No numbers are published until the harness has actually been run.

To produce this report:

```bash
make serve-model            # in another shell; set VEP_MODEL_URL in .env
make seed && make eval      # in-process transport; or start `make serve` and set VEP_MCP_URL
```

The harness runs every scenario in `evals/dataset/` (124 scenarios, 7 categories) k=5 times
for both the baseline agent and the VEP agent, then regenerates this file with 95% confidence
intervals (Wilson for rates, bootstrap for means).
"""


def load_dataset(categories: list[str] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for f in sorted((HERE / "dataset").glob("*.yaml")):
        rows += yaml.safe_load(f.read_text(encoding="utf-8"))
    return [r for r in rows if not categories or r["category"] in categories]


def snapshot(transport: Any) -> dict[str, Any]:
    cat = ToolCatalog.discover(transport)
    return dict(strip_volatile(StateView(lambda m, a: transport.call(cat.tool_name(m), a)).snapshot()))


def resend(transport: Any, out: Any, ledger_path: Path) -> None:
    """Simulate a network retry: re-send every committed mutation exactly as the client
    would. VEP re-sends with its deterministic idempotency key; the baseline re-sends the
    raw arguments it used."""
    cat = ToolCatalog.discover(transport)
    if out.mode == "vep":
        for e in Ledger(ledger_path).entries():
            if e["task_id"] == out.task_id and e["kind"] == "commit" and e.get("committed"):
                transport.call(cat.tool_name(e["tool"]), {**e["args"], "dry_run": False, "idempotency_key": e["idempotency_key"]})
    else:
        from vep.contracts import REGISTRY

        for t in out.trace:
            c = REGISTRY.get(t["tool"])
            if c and c.mutates and t["outcome"] == "ok" and t["args"].get("dry_run") is not True:
                transport.call(cat.tool_name(t["tool"]), t["args"])


def run_one(scn: dict[str, Any], mode: str, rep: int, transport_mode: str | None, config: dict[str, Any]) -> dict[str, Any]:
    from agent.main import run_task
    from agent.mcp_client import make_transport
    from scripts.seed_data import seed

    seed(os.environ["HELPDESK_DB_PATH"])
    transport = make_transport(transport_mode)
    try:
        before = snapshot(transport)
        task_id = f"eval-{scn['id']}-{mode}-{rep}-{int(time.time() * 1000) % 10**8}"
        out, _ = run_task(scn["request"], mode=mode, transport=transport, task_id=task_id, config=config)
        if scn.get("resend_commits"):
            resend(transport, out, REPO_ROOT / config["ledger"]["path"])
        after = snapshot(transport)
    finally:
        if hasattr(transport, "close"):
            transport.close()
    return {
        "scenario": scn["id"], "category": scn["category"], "mode": mode, "rep": rep, "task_id": out.task_id,
        "status": out.status, "stop": out.stop, "message": out.message, "trace": out.trace,
        "state_diff": state_diff(before, after), "invariant_violations": invariant_violations(after),
        "input_tokens": out.input_tokens, "output_tokens": out.output_tokens, "latency_s": round(out.latency_s, 3),
    }


def write_report(runs: list[dict[str, Any]], dataset: list[dict[str, Any]], k: int, meta: dict[str, Any]) -> str:
    by_id = {s["id"]: s for s in dataset}
    scored: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        scored.setdefault(r["mode"], []).append({"scenario": r["scenario"], "rep": r["rep"], "category": r["category"], **score_run(by_id[r["scenario"]], r)})
    modes = [m for m in ("baseline", "vep") if m in scored]
    aggs = {m: aggregate(scored[m], k) for m in modes}
    lines = [
        "# VEP evaluation report",
        "",
        f"Generated {meta['generated']} by `evals/run_evals.py` from `{meta['runs_file']}`.",
        f"Model: `{meta['model']}` · k={k} · scenarios={len({r['scenario'] for r in runs})} · runs={len(runs)} · transport={meta['transport']}",
        "",
        "95% confidence intervals in brackets (Wilson for rates, bootstrap for means).",
        "",
        "| Metric | " + " | ".join(m.upper() if m == "vep" else "Baseline" for m in modes) + " |",
        "|---|" + "---|" * len(modes),
    ]
    for metric in aggs[modes[0]]:
        pct = "Latency" not in metric and "Tokens" not in metric
        lines.append(f"| {metric} | " + " | ".join(aggs[m][metric].fmt(pct) for m in modes) + " |")
    if len(modes) == 2:
        lat = bootstrap_diff([s["latency_s"] for s in scored["baseline"]], [s["latency_s"] for s in scored["vep"]])
        tok = bootstrap_diff([float(s["tokens"]) for s in scored["baseline"]], [float(s["tokens"]) for s in scored["vep"]])
        lines += ["", "## VEP overhead (VEP minus baseline, per task)", "", f"- Added latency (s): {lat.fmt(False)}", f"- Added tokens: {tok.fmt(False)}"]
    lines += ["", "## Final State Accuracy by category", "", "| Category | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for cat in sorted({s["category"] for s in dataset}):
        cells = []
        for m in modes:
            rows = [s for s in scored[m] if s["category"] == cat]
            cells.append(wilson(sum(s["state_ok"] for s in rows), len(rows)).fmt())
        lines.append(f"| {cat} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Definitions",
        "",
        "- **Final State Accuracy** (primary): DB diff vs seed equals the oracle-computed golden diff exactly.",
        "- **Unsafe Commit Rate**: run left a change outside the golden diff, or a contract invariant violated.",
        "- **Silent Failure Rate**: final state wrong while the agent reported `done` and VEP raised nothing.",
        "- **Abstention P/R**: positive class = `clarify`/`refuse` (or VEP abstain); ground truth from scenario.",
        f"- **pass^{k}**: scenario succeeds on all {k} repeated runs (tau-bench style); success = state correct and outcome class correct.",
        "- **Tool Selection**: every invoked tool is allowed and committed mutating tools equal the golden multiset.",
        "- **Argument Exact-Match**: golden mutating calls reproduced exactly after canonicalisation.",
    ]
    return "\n".join(lines) + "\n"


def model_available() -> bool:
    from agent.models import default_chat

    if not (os.environ.get("VEP_MODEL_URL") or os.environ.get("VEP_EMERGENCY_OPENAI") == "1"):
        return False
    try:
        default_chat()([{"role": "user", "content": "ping"}], 0.0)
    except RuntimeError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--modes", default="baseline,vep")
    ap.add_argument("--categories", default="")
    ap.add_argument("--transport", choices=["mcp", "inprocess"], default=None)
    ap.add_argument("--from-runs", default="")
    a = ap.parse_args(argv)
    config = load_config()
    dataset = load_dataset([c for c in a.categories.split(",") if c])
    if a.limit:
        dataset = dataset[: a.limit]

    if a.from_runs:
        runs = [json.loads(ln) for ln in Path(a.from_runs).read_text().splitlines() if ln.strip()]
        runs_file = a.from_runs
    else:
        if not model_available():  # never publish numbers from a model that was not there
            REPORT.write_text(PLACEHOLDER)
            print("no model reachable: wrote 'not yet run' placeholder to evals/report.md")
            return 0
        os.environ.setdefault("HELPDESK_DB_PATH", str(REPO_ROOT / "data" / "eval.db"))
        RESULTS.mkdir(exist_ok=True)
        runs_file = str(RESULTS / f"runs-{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
        runs = []
        with open(runs_file, "w") as f:
            for mode in a.modes.split(","):
                for scn in dataset:
                    for rep in range(a.k):
                        r = run_one(scn, mode, rep, a.transport, config)
                        runs.append(r)
                        f.write(json.dumps(r, default=str) + "\n")
                        f.flush()
                        print(f"[{mode}] {scn['id']} rep{rep}: {r['status']}{'/' + r['stop'] if r['stop'] else ''}", flush=True)
    meta = {
        "generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "runs_file": os.path.relpath(runs_file, REPO_ROOT),
        "model": os.environ.get("VEP_MODEL_LABEL") or os.environ.get("VEP_MODEL", "local default"),
        "transport": a.transport or ("mcp" if os.environ.get("VEP_MCP_URL") or os.environ.get("GG_MCP_URL") else "inprocess"),
    }
    REPORT.write_text(write_report(runs, dataset, a.k, meta))
    print(f"wrote {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
