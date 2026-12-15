from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

from agent.mcp_client import InProcessTransport
from scripts.seed_data import seed
from vep import load_config
from vep.guard import VerifiedExecutor
from vep.ledger import Ledger

settings.register_profile("ci", max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("fuzz", max_examples=1500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    p = tmp_path / "helpdesk.db"
    seed(p)
    monkeypatch.setenv("HELPDESK_DB_PATH", str(p))
    monkeypatch.delenv("HELPDESK_INJECT_BUG", raising=False)
    return p


@pytest.fixture
def transport(db: Path) -> InProcessTransport:
    return InProcessTransport(db)


@pytest.fixture
def cfg() -> dict[str, Any]:
    return load_config()


@pytest.fixture
def make_executor(transport: InProcessTransport, tmp_path: Path, cfg: dict[str, Any]) -> Iterator[Callable[..., VerifiedExecutor]]:
    def make(request: str, task_id: str = "t1", proposer: Any = None, config: dict[str, Any] | None = None) -> VerifiedExecutor:
        return VerifiedExecutor(
            transport, task_id, [request], config=config or cfg, ledger=Ledger(tmp_path / "ledger.jsonl"),
            proposer=proposer, reports_dir=tmp_path / "reports",
        )

    yield make


def unanimous(tool: str, args: dict[str, Any]) -> Callable[[str, dict[str, Any], int], list[dict[str, Any]]]:
    return lambda _r, _f, k: [{"tool": tool, "args": args}] * k
