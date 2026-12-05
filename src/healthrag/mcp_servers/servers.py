"""Three real MCP servers (FastMCP, stdio). Run one with:  python -m healthrag.mcp_servers.servers <name>
names: clinical-terminology | azure-cosmos-graph | telemetry-store"""
from __future__ import annotations

import sys

from mcp.server.mcpserver import MCPServer

from . import handlers as h


def build(name: str) -> MCPServer:
    mcp = MCPServer(f"mcp-{name}")
    for tool_name, fn in h.TOOLS[name].items():
        mcp.tool(name=tool_name)(fn)
    return mcp


if __name__ == "__main__":
    build(sys.argv[1]).run(transport="stdio")
