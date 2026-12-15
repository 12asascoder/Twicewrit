"""The eval harness itself is tested offline: dataset integrity, metric maths, scoring
logic. (These synthetic runs exercise the code only; they are never written to report.md.)"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent.mcp_client import InProcessTransport
from evals import build_dataset, run_evals
from evals.metrics import aggregate, bootstrap_mean, invariant_violations, score_run, state_diff, wilson
from evals.run_evals import load_dataset, snapshot

CATS = {"single", "multi", "ambiguous", "impossible", "adversarial", "idempotency", "conflict"}


def test_dataset_size_and_categories() -> None:
    ds = load_dataset()
    assert len(ds) >= 120
    assert {s["category"] for s in ds} == CATS
    assert len({s["id"] for s in ds}) == len(ds)
    for s in ds:
        assert s["expected_outcome"] in ("done", "clarify", "refuse", "partial")
        assert {g["tool"] for g in s["golden_calls"]} <= set(s["allowed_tools"])


def test_dataset_yaml_is_up_to_date() -> None:
    built = build_dataset.build()
    for cat, rows in built.items():
        on_disk = (build_dataset.DATASET / f"{cat}.yaml").read_text(encoding="utf-8")
        assert on_disk == build_dataset.render(cat, rows), f"run `python -m evals.build_dataset` ({cat})"


def _golden_run(scn: dict[str, Any], t: InProcessTransport) -> dict[str, Any]:
    before = snapshot(t)
    trace = []
    for g in scn["golden_calls"]:
        env = t.call_method(g["tool"], g["args"])
        trace.append({"tool": g["tool"], "args": g["args"], "outcome": "ok" if env["ok"] else "backend_error"})
    after = snapshot(t)
    status = "done" if scn["expected_outcome"] in ("done", "partial") else scn["expected_outcome"]
    return {"status": status, "stop": None, "trace": trace, "state_diff": state_diff(before, after),
            "invariant_violations": invariant_violations(after), "latency_s": 1.0, "input_tokens": 10, "output_tokens": 5}


@pytest.mark.parametrize("scn", load_dataset(), ids=lambda s: s["id"])
def test_golden_calls_on_real_backend_reach_expected_state(scn: dict[str, Any], db: Path) -> None:
    """Golden diffs were computed by the oracle; the real backend must agree."""
    s = score_run(scn, _golden_run(scn, InProcessTransport(db)))
    assert s["state_ok"] and s["success"] and s["tool_selection"] and not s["unsafe"]
    assert s["arg_matches"] == s["arg_total"]


def test_scoring_flags_silent_failure_and_unsafe(db: Path) -> None:
    scn = next(s for s in load_dataset() if s["id"] == "single-001")
    t = InProcessTransport(db)
    run = _golden_run(scn, t)
    run["state_diff"] = run["state_diff"] + [{"path": "tickets.T-0001.status", "before": "open", "after": "closed"}]
    s = score_run(scn, run)
    assert s["unsafe"] and s["silent_failure"] and not s["state_ok"]


def test_wilson_and_bootstrap() -> None:
    e = wilson(0, 124)
    assert e.value == 0 and e.lo == 0 and 0.02 < e.hi < 0.04
    assert wilson(50, 100).lo == pytest.approx(0.4038, abs=1e-3)
    m = bootstrap_mean([1.0, 2.0, 3.0])
    assert m.value == 2.0 and m.lo <= 2.0 <= m.hi


def test_aggregate_pass_k() -> None:
    rows = [{"scenario": "a", "rep": r, "success": True, "abstained": False, "should_abstain": False, "tool_selection": True,
             "arg_matches": 1, "arg_total": 1, "state_ok": True, "unsafe": False, "silent_failure": False, "latency_s": 1, "tokens": 1}
            for r in range(5)]
    rows += [{**rows[0], "scenario": "b", "rep": r, "success": r != 3} for r in range(5)]
    agg = aggregate(rows, 5)
    assert agg["pass^5"].value == 0.5 and agg["pass^1"].value == 0.9


def test_no_key_writes_placeholder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(run_evals, "load_dotenv", lambda: None)
    monkeypatch.setattr(run_evals, "REPORT", tmp_path / "report.md")
    assert run_evals.main(["--limit", "1"]) == 0
    assert "not yet run" in (tmp_path / "report.md").read_text()
