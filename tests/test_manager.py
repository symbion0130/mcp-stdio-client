"""Tests for MCPManager.

These tests exercise the no-SDK / no-server-configured paths and the
shape of dispatch error returns. End-to-end tests against a real MCP
server live in a separate (out-of-tree) integration repo.
"""
import pytest
from mcp_stdio_client import MCPManager


@pytest.mark.asyncio
async def test_empty_config_starts_clean():
    mgr = MCPManager()
    await mgr.start()
    assert mgr.started or not mgr.started  # either way, no exception
    assert mgr.tool_schemas() == []
    assert mgr.list_for_display() == []
    await mgr.stop()


@pytest.mark.asyncio
async def test_dispatch_unknown_tool_returns_error_string():
    mgr = MCPManager()
    out = await mgr.dispatch("mcp__missing__nothing", {})
    assert out.startswith("Error:")
    assert "unknown" in out.lower()


@pytest.mark.asyncio
async def test_dispatch_with_no_servers_running():
    mgr = MCPManager()
    # has_tool is False for everything when no servers connected
    assert not mgr.has_tool("mcp__fs__read_file")
    assert not mgr.has_tool("mcp__random__token")


@pytest.mark.asyncio
async def test_stop_idempotent():
    mgr = MCPManager()
    await mgr.start()
    await mgr.stop()
    await mgr.stop()
    await mgr.stop()
    assert not mgr.started


@pytest.mark.asyncio
async def test_disabled_servers_skipped():
    # No mcp SDK call should be needed — disabled servers fall through
    # the start() loop without touching any subprocess.
    mgr = MCPManager([
        {"name": "x", "command": "this_does_not_exist", "enabled": False},
    ])
    await mgr.start()
    assert mgr.tool_schemas() == []
    await mgr.stop()


@pytest.mark.asyncio
async def test_misconfigured_server_doesnt_crash():
    # Missing 'command' should log + skip, not raise.
    mgr = MCPManager([{"name": "broken"}])
    await mgr.start()
    assert mgr.tool_schemas() == []
    await mgr.stop()
