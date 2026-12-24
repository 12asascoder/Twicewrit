"""The agent loop, driven by a scripted model (no LLM): tool calls route through VEP, stops
become structured results, and OpenAI stays off unless a human turns it on."""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent import models
from agent.main import run_task
from agent.mcp_client import InProcessTransport


def script(*replies: dict[str, Any]) -> models.Chat:
    it = iter(replies)
    return lambda _messages, _temperature: (json.dumps(next(it)), 1, 1)


def _cfg(cfg: dict[str, Any], tmp_path: Any) -> dict[str, Any]:
    return {**cfg, "ledger": {"path": str(tmp_path / "ledger.jsonl")}, "reports_dir": str(tmp_path)}


def test_commit_goes_through_vep(transport: InProcessTransport, cfg: dict[str, Any], tmp_path: Any) -> None:
    chat = script(
        {"tool": "assign_ticket", "args": {"ticket_id": "T-0003", "engineer_id": "E-003"}, "intent": {"assignee": "E-003", "status": "in_progress"}},
        {"status": "done", "message": "ok"},
    )
    out, history = run_task("Assign T-0003 to Aisha", transport=transport, config=_cfg(cfg, tmp_path), chat=chat)
    assert out.status == "done" and out.trace[0]["outcome"] == "ok"
    assert '"verified": true' in history[-2]["content"]


def test_abstain_overrides_a_model_claiming_done(transport: InProcessTransport, cfg: dict[str, Any], tmp_path: Any) -> None:
    out, _ = run_task(
        "close T-0009", transport=transport, config=_cfg(cfg, tmp_path),
        chat=script({"tool": "update_ticket_status", "args": {"ticket_id": "T-0009", "new_status": "closed"}, "intent": {"status": "closed"}}, {"status": "done"}),
        proposer_chat=script(*[{"tool": "none"}] * 3),
    )
    assert out.stop == "ABSTAIN" and out.status == "clarify"


def test_openai_is_off_unless_explicitly_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[str] = []

    def fake(model: str, base_url: str | None, api_key: str) -> models.Chat:
        def chat(_m: models.Messages, _t: float) -> tuple[str, int, int]:
            used.append("local" if base_url else "openai")
            if base_url:
                raise ConnectionError("local model down")
            return "{}", 0, 0

        return chat

    monkeypatch.setattr(models, "openai_compatible", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "test-value")
    monkeypatch.delenv("VEP_EMERGENCY_OPENAI", raising=False)
    with pytest.raises(RuntimeError):
        models.default_chat()([], 0.0)
    assert used == ["local"]
    monkeypatch.setenv("VEP_EMERGENCY_OPENAI", "1")
    models.default_chat()([], 0.0)
    assert used == ["local", "local", "openai"]
