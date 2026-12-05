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


class MCPTimeout(TimeoutError):
    """An MCP tool call exceeded its deadline. Recorded in the trace so RCA can correlate it with latency."""


class MCPGateway:
    def __init__(self, transport: str | None = None, timeout_s: float = 5.0) -> None:
        self.transport = transport or os.environ.get("HRAG_MCP_TRANSPORT", "inproc")
        self.timeout_s = timeout_s
        self.calls: list[dict] = []
        self.fault: dict | None = None  # test/demo hook: {"delay_s": float, "tools": [names] | None}

    def inject_fault(self, delay_s: float, tools: list[str] | None = None) -> None:
        self.fault = {"delay_s": float(delay_s), "tools": tools}

    def clear_fault(self) -> None:
        self.fault = None

    def call(self, server: str, tool: str, **args):
        t0 = time.perf_counter()
        err = None
        try:
            f = self.fault
            if f and (not f["tools"] or tool in f["tools"]):
                time.sleep(min(f["delay_s"], self.timeout_s))
                if f["delay_s"] >= self.timeout_s:
                    raise MCPTimeout(f"mcp-{server}.{tool} exceeded {self.timeout_s:.1f}s deadline")
            if self.transport == "stdio":
                return asyncio.run(asyncio.wait_for(self._stdio(server, tool, args), self.timeout_s))
            return h.TOOLS[server][tool](**args)
        except asyncio.TimeoutError as e:
            err = f"MCPTimeout: mcp-{server}.{tool} exceeded {self.timeout_s:.1f}s deadline"
            raise MCPTimeout(err) from e
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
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
