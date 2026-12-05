"""MCPGateway: how the LangGraph agent invokes MCP tools.

* transport "inproc" (default, hot path): dispatches to the same handler functions the MCP servers expose,
  avoiding a subprocess hop per query (needed for the P95 < 2.5 s target).
* transport "stdio": spawns the real MCP servers and speaks the MCP protocol (HRAG_MCP_TRANSPORT=stdio).
Each call is timed so the Observability agent can attribute latency to MCP tool calls, and a timeout is
surfaced as an error the SRE/RCA agents can see.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time

from . import handlers as h


class MCPGateway:
    def __init__(self, transport: str | None = None) -> None:
        self.transport = transport or os.environ.get("HRAG_MCP_TRANSPORT", "inproc")
        self.calls: list[dict] = []

    def call(self, server: str, tool: str, **args):
        t0 = time.perf_counter()
        err = None
        try:
            if self.transport == "stdio":
                return asyncio.run(self._stdio(server, tool, args))
            return h.TOOLS[server][tool](**args)
        except Exception as e:  # noqa: BLE001
            err = str(e)
            raise
        finally:
            self.calls = (self.calls + [{"server": f"mcp-{server}", "tool": tool, "ms": round((time.perf_counter() - t0) * 1000, 1),
                                          "error": err}])[-200:]

    @staticmethod
    async def _stdio(server: str, tool: str, args: dict):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable, args=["-m", "healthrag.mcp_servers.servers", server])
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = await s.call_tool(tool, args)
                import json
                txt = "".join(getattr(c, "text", "") for c in res.content)
                try:
                    return json.loads(txt)
                except ValueError:
                    return txt


gateway = MCPGateway()
