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


class _StdioPool:
    """Long-lived MCP stdio sessions, one server subprocess each, driven from a dedicated asyncio thread.

    Spawning a server per call costs ~2 s; a persistent session costs one round trip. Each session lives inside ONE long-lived
    task (anyio requires the context managers to be entered and exited in the same task); callers run ``call_tool`` on the pool's
    loop with ``run_coroutine_threadsafe``. A dead session is torn down and respawned once per call."""

    def __init__(self) -> None:
        import threading
        self.loop = asyncio.new_event_loop()
        self.sessions: dict = {}
        self._stops: dict = {}
        self._starting: dict = {}
        threading.Thread(target=self.loop.run_forever, daemon=True, name="mcp-stdio-pool").start()

    async def _serve(self, server: str, ready: "asyncio.Future", stop: asyncio.Event) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable, args=["-m", "healthrag.mcp_servers.servers", server])
        try:
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    self.sessions[server] = sess
                    ready.set_result(True)
                    await stop.wait()
        except Exception as e:  # noqa: BLE001
            if not ready.done():
                ready.set_exception(e)
        finally:
            self.sessions.pop(server, None)

    async def _ensure(self, server: str):
        if server in self.sessions:
            return self.sessions[server]
        if server not in self._starting:
            ready, stop = self.loop.create_future(), asyncio.Event()
            self._stops[server], self._starting[server] = stop, ready
            self.loop.create_task(self._serve(server, ready, stop))
        try:
            await self._starting[server]
        finally:
            self._starting.pop(server, None)
        return self.sessions[server]

    async def _drop(self, server: str) -> None:
        if server in self._stops:
            self._stops.pop(server).set()
        self.sessions.pop(server, None)
        await asyncio.sleep(0)

    async def call(self, server: str, tool: str, args: dict, timeout: float):
        import json
        for attempt in (0, 1):
            try:
                sess = await self._ensure(server)
                res = await asyncio.wait_for(sess.call_tool(tool, args), timeout)
                txt = "".join(getattr(c, "text", "") for c in res.content)
                try:
                    return json.loads(txt)
                except ValueError:
                    return txt
            except asyncio.TimeoutError:
                raise
            except Exception:  # noqa: BLE001  session died: respawn once, then give up
                await self._drop(server)
                if attempt:
                    raise

    def close(self) -> None:
        for st in list(self._stops.values()):
            self.loop.call_soon_threadsafe(st.set)


class MCPGateway:
    def __init__(self, transport: str | None = None, timeout_s: float = 5.0) -> None:
        self._transport = transport or os.environ.get("HRAG_MCP_TRANSPORT")
        self.timeout_s = timeout_s
        self.fallbacks = 0
        self.calls: list[dict] = []
        self.fault: dict | None = None  # test/demo hook: {"delay_s": float, "tools": [names] | None}
        self._pool: _StdioPool | None = None

    def close(self) -> None:
        if self._pool:
            self._pool.close()

    @property
    def transport(self) -> str:
        """Explicit setting wins. Default: the real MCP protocol over persistent stdio sessions in live mode (measured ~3 ms/call);
        in-process dispatch of the same handlers for offline / load-test runs so those stay hermetic and fast."""
        if self._transport:
            return self._transport
        from ..config import settings
        return "inproc" if settings.llm_mode == "offline" or settings.load_test_mode else "stdio"

    @transport.setter
    def transport(self, v: str) -> None:
        self._transport = v

    def warm(self, servers: tuple[str, ...] = ("clinical-terminology",)) -> None:
        """Start the persistent sessions ahead of the first request (a cold start costs ~2.4 s)."""
        if self.transport != "stdio":
            return
        for srv in servers:
            try:
                self.call(srv, "lookup_code" if srv == "clinical-terminology" else "recent_traces", **({"term": "warmup"} if srv == "clinical-terminology" else {}))
            except Exception:  # noqa: BLE001  non-fatal: calls fall back to in-process dispatch
                pass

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
            if self.transport == "stdio":      # persistent sessions (real MCP protocol, no per-call spawn)
                self._pool = self._pool or _StdioPool()
                fut = asyncio.run_coroutine_threadsafe(self._pool.call(server, tool, args, self.timeout_s), self._pool.loop)
                try:
                    return fut.result(self.timeout_s + 10.0)
                except (asyncio.TimeoutError, TimeoutError):
                    raise
                except Exception:  # noqa: BLE001  server could not start or died twice: degrade to in-process dispatch
                    self.fallbacks += 1
                    return h.TOOLS[server][tool](**args)
            if self.transport == "stdio_spawn":  # one subprocess per call (the slow path; kept for comparison)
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
