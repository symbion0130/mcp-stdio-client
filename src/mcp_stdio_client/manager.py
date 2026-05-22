"""Async MCP (Model Context Protocol) client for stdio-transport servers.

What this gives you over using the `mcp` SDK directly:

- A single object that manages a POOL of MCP servers (most apps have
  more than one — filesystem, time, fetch, etc.).
- Lazy-imports the SDK so module load doesn't require it; degrades to
  no-op when the SDK is missing.
- Tool namespacing: `mcp__<server>__<tool>` lets you mix MCP tools and
  your own native tools in one tool schema list without name collisions.
- Cleanup via AsyncExitStack — `stop()` walks the stack and terminates
  every spawned subprocess in reverse order. Idempotent.
- `dispatch()` returns a flat string (text-content blocks concatenated,
  non-text blocks rendered as `[<TypeName>]` markers). Designed for the
  common case where the result is going back into a model's context as
  a string anyway.

The MCP SDK itself (`pip install mcp`) is an optional dependency — this
package works without it, just with no servers connected.
"""
from __future__ import annotations
import logging
from typing import Dict, List, Optional, Tuple, TypedDict

logger = logging.getLogger(__name__)

# Optional import: presence of the SDK gates whether servers are actually
# spawned. The class instantiates fine without it.
try:
    import mcp  # noqa: F401
    _MCP_AVAILABLE = True
except ImportError:
    _MCP_AVAILABLE = False


class MCPServerConfig(TypedDict, total=False):
    """Shape of a single server entry in the constructor list.

    Required:
        name: unique identifier (used as the tool-namespace prefix)
        command: executable to run (e.g. "npx", ".python/python.exe")
    Optional:
        args: list of CLI args
        env: dict of environment variables for the subprocess
        enabled: bool (default True). Use False to keep a server
            config in the list but skip spawning it.
    """
    name: str
    command: str
    args: List[str]
    env: Dict[str, str]
    enabled: bool


class MCPManager:
    """Manages a pool of stdio-transport MCP server subprocesses.

    Lifecycle:
        mgr = MCPManager([{"name": "fs", "command": "npx",
                            "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]}])
        await mgr.start()
        ...
        await mgr.stop()

    Or as a context manager (you provide the asyncio entry point):
        async with mcp_lifecycle(mgr):
            ...

    Tools are exposed under namespaced names like `mcp__fs__read_file`.
    Pass `mgr.tool_schemas()` into your agent loop's tools list; route
    any call whose name starts with `mcp__` back to `mgr.dispatch()`.
    """

    def __init__(self, server_configs: Optional[List[MCPServerConfig]] = None):
        self._configs: List[MCPServerConfig] = list(server_configs or [])
        self._sessions: Dict[str, object] = {}            # name -> ClientSession
        self._tools: Dict[str, Tuple[str, object]] = {}   # qname -> (name, Tool)
        self._exit_stack = None
        self._started = False

    @property
    def started(self) -> bool:
        return self._started

    def has_tool(self, qname: str) -> bool:
        """True if `qname` (e.g. `mcp__fs__read_file`) was discovered."""
        return qname in self._tools

    def tool_schemas(self) -> List[Dict]:
        """Return tool definitions in Anthropic tool_use format.

        MCP tool `inputSchema` is already JSON Schema, so it passes
        through unchanged. The server name is prefixed onto the
        description so the model has hint of the routing.
        """
        out: List[Dict] = []
        for qname, (server_name, tool) in self._tools.items():
            desc = getattr(tool, "description", "") or ""
            schema = getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}}
            out.append({
                "name": qname,
                "description": f"[{server_name}] {desc}",
                "input_schema": schema,
            })
        return out

    def list_for_display(self) -> List[Dict]:
        """Per-server tool inventory, suitable for a `/mcp` debug command."""
        per_server: Dict[str, List[str]] = {}
        for qname, (server_name, tool) in self._tools.items():
            per_server.setdefault(server_name, []).append(getattr(tool, "name", qname))
        return [{"server": s, "tools": sorted(tools)} for s, tools in sorted(per_server.items())]

    async def start(self) -> None:
        """Spawn every enabled server, initialize each session, list its tools.

        Failures on individual servers are logged but don't abort the
        rest — a misconfigured server shouldn't take down the others.
        """
        if self._started:
            return
        if not _MCP_AVAILABLE:
            if self._configs:
                logger.warning(
                    "MCP servers configured but `mcp` SDK is missing — "
                    "`pip install mcp` to enable.")
            return
        enabled = [c for c in self._configs if c.get("enabled", True)]
        if not enabled:
            return

        # Lazy imports — module load doesn't require the SDK.
        from contextlib import AsyncExitStack
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.session import ClientSession

        self._exit_stack = AsyncExitStack()
        await self._exit_stack.__aenter__()

        for cfg in enabled:
            name = (cfg.get("name") or "").strip()
            if not name:
                logger.warning(f"MCP server config missing 'name', skipping: {cfg!r}")
                continue
            cmd = cfg.get("command")
            if not cmd:
                logger.warning(f"MCP server {name!r} missing 'command', skipping.")
                continue
            try:
                params = StdioServerParameters(
                    command=cmd,
                    args=cfg.get("args", []) or [],
                    env=cfg.get("env"),
                )
                read, write = await self._exit_stack.enter_async_context(stdio_client(params))
                session = await self._exit_stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                tools_result = await session.list_tools()
                tools = getattr(tools_result, "tools", []) or []
                for tool in tools:
                    tool_name = getattr(tool, "name", "")
                    if not tool_name:
                        continue
                    qname = f"mcp__{name}__{tool_name}"
                    self._tools[qname] = (name, tool)
                self._sessions[name] = session
                logger.info(f"MCP server {name!r} connected with {len(tools)} tools.")
            except Exception as ex:
                logger.error(f"MCP server {name!r} failed to start: "
                             f"{type(ex).__name__}: {ex}")

        self._started = True

    async def stop(self) -> None:
        """Close all sessions and terminate every subprocess. Idempotent."""
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception as ex:
                logger.warning(f"MCP shutdown: {type(ex).__name__}: {ex}")
            self._exit_stack = None
        self._sessions.clear()
        self._tools.clear()
        self._started = False

    async def dispatch(self, qname: str, args: Optional[Dict] = None) -> str:
        """Call an MCP tool by its namespaced name and return its text result.

        TextContent blocks are concatenated with newlines. Non-text
        content blocks (Image, Resource, etc.) are surfaced as
        `[<TypeName>]` markers so the caller knows something was
        returned even if we can't render it as text.

        Returns an `Error: ...` string on any failure rather than
        raising — caller (typically a model's tool-use loop) wants a
        string back regardless. This matches the Anthropic tool-use
        convention where tool errors are surfaced as tool_result text
        with `is_error: true` at the protocol layer.
        """
        if qname not in self._tools:
            return f"Error: unknown MCP tool {qname!r}"
        server_name, _ = self._tools[qname]
        session = self._sessions.get(server_name)
        if session is None:
            return f"Error: MCP server {server_name!r} not connected"
        prefix = f"mcp__{server_name}__"
        tool_name = qname[len(prefix):] if qname.startswith(prefix) else qname
        try:
            result = await session.call_tool(tool_name, args or {})
            parts: List[str] = []
            for c in (getattr(result, "content", None) or []):
                if hasattr(c, "text") and getattr(c, "text", None) is not None:
                    parts.append(c.text)
                else:
                    parts.append(f"[{type(c).__name__}]")
            output = "\n".join(parts).strip() if parts else "(empty)"
            if getattr(result, "isError", False):
                return f"MCP tool reported error: {output[:1000]}"
            return output
        except Exception as ex:
            return f"MCP tool error: {type(ex).__name__}: {ex}"
