"""Verified Execution Pipeline (VEP).

Shared primitives: the Transport protocol (anything that can list and call MCP tools),
the ToolCatalog (maps discovered gateway tool names to backend method names), config
loading, and the exception hierarchy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


class Transport(Protocol):
    """Sync view of an MCP server: tools/list and tools/call."""

    def list_tools(self) -> list[dict[str, Any]]:
        """Each tool: {"name": str, "description": str, "inputSchema": dict}."""
        ...

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        """Call a tool by its *discovered* name; return the parsed JSON envelope."""
        ...


@dataclass
class ToolCatalog:
    """Built from tools/list. Never hand-written: names and schemas come from the gateway."""

    by_method: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def discover(cls, transport: Transport) -> ToolCatalog:
        cat = cls()
        for t in transport.list_tools():
            # TODO(verify): exact gg tool-name format. Docs show "Class.method" usage but no
            # tools/list sample, so accept "method", "Class.method" or "Class_method".
            name = str(t["name"])
            method = name.rsplit(".", 1)[-1]
            if method not in KNOWN_METHODS and "_" in name:
                for m in KNOWN_METHODS:
                    if name.endswith("_" + m) or name.endswith("__" + m):
                        method = m
            cat.by_method[method] = t
        return cat

    def tool_name(self, method: str) -> str:
        return str(self.by_method[method]["name"])

    def schema(self, method: str) -> dict[str, Any]:
        return dict(self.by_method[method].get("inputSchema") or {"type": "object"})

    def methods(self) -> list[str]:
        return sorted(self.by_method)


KNOWN_METHODS = (
    "create_ticket",
    "get_ticket",
    "search_tickets",
    "update_ticket_status",
    "assign_ticket",
    "add_comment",
    "list_engineers",
    "book_oncall_slot",
    "get_ticket_stats",
)


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    p = Path(path) if path else REPO_ROOT / "vep.config.yaml"
    with open(p, encoding="utf-8") as f:
        cfg: dict[str, Any] = yaml.safe_load(f)
    return cfg


# --------------------------------------------------------------------------- errors


class VEPError(Exception):
    """Base class. Every VEP error carries a machine-readable payload."""

    code = "VEP_ERROR"

    def __init__(self, message: str, **payload: Any) -> None:
        super().__init__(message)
        self.payload: dict[str, Any] = {"code": self.code, "message": message, **payload}


class GuardRejection(VEPError):
    """Call rejected before execution. The LLM may self-correct and retry."""

    code = "GUARD_REJECTED"


class EscalationRequired(VEPError):
    """A human must look. payload['evidence'] points at the evidence bundle."""

    code = "ESCALATED"


class DivergenceAlert(VEPError):
    """Backend and shadow oracle disagree. Mutations for the task are frozen."""

    code = "DIVERGENCE"


class AbstainRequired(VEPError):
    """High-risk call without unanimous consensus: ask the user instead of acting."""

    code = "ABSTAIN"


class TaskFrozen(VEPError):
    code = "TASK_FROZEN"


class ApprovalRequired(VEPError):
    """The write is held until a human approves this exact operation."""

    code = "APPROVAL_REQUIRED"
