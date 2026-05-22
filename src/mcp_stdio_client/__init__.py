"""mcp-stdio-client — async Python manager for stdio-transport MCP servers.

Spawns configured MCP server subprocesses, discovers their tools on
startup, and exposes a single dispatch entry point. Designed to degrade
silently when the upstream `mcp` SDK is missing or no servers are
configured — your agent loop runs with whatever non-MCP tools it has.

Public API:
  MCPManager(server_configs)
    .start()                 — spawn + initialize all enabled servers
    .stop()                  — close sessions and terminate subprocesses
    .has_tool(qname)         — True if `qname` was discovered
    .tool_schemas()          — list of Anthropic tool_use schemas
    .list_for_display()      — per-server tool inventory
    .dispatch(qname, args)   — call a tool, get its text result back
"""
from .manager import MCPManager, MCPServerConfig

__version__ = "0.1.0"
__all__ = ["MCPManager", "MCPServerConfig"]
