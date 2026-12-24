"""Our own MCP server for the helpdesk backend (primary). Graftcode gg is the backup.

    python -m backend.server        # http://127.0.0.1:8090/mcp  (VEP_MCP_PORT)

Binds to localhost only: /mcp has no authentication.
"""

from __future__ import annotations

import inspect
import os

from dotenv import load_dotenv
from mcp.server import MCPServer

from agent.mcp_client import discover_methods
from backend.helpdesk_service import HelpdeskService


def build() -> MCPServer:
    server = MCPServer("helpdesk")
    for name, fn in discover_methods(HelpdeskService).items():
        server.add_tool(fn, name=name, description=inspect.getdoc(fn), structured_output=False)
    return server


if __name__ == "__main__":
    load_dotenv()
    build().run("streamable-http", host="127.0.0.1", port=int(os.environ.get("VEP_MCP_PORT", "8090")))
