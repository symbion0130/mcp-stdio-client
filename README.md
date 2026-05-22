# mcp-stdio-client

Async Python manager for stdio-transport MCP (Model Context Protocol) servers.

A thin pool manager around Anthropic's `mcp` SDK. What you get over the raw SDK:

- **Pool management.** Configure multiple MCP servers in one place, spawn them all at once, shut them all down cleanly.
- **Tool namespacing.** Every discovered tool is exposed as `mcp__<server>__<tool>`, so you can mix MCP tools with your own native tools in one tool-schema list without name collisions.
- **Clean shutdown.** `AsyncExitStack` walks the resource stack in reverse order — subprocesses terminate, pipes close, no orphaned processes. Idempotent.
- **Graceful degradation.** When the `mcp` SDK isn't installed, every method is a no-op and your agent loop runs with just its native tools. No hard dependency.

## Install

```bash
# Without the SDK — class instantiates, no servers spawn
pip install mcp-stdio-client

# With the SDK — full functionality
pip install "mcp-stdio-client[mcp]"
```

Python 3.10+.

## Use

```python
from mcp_stdio_client import MCPManager

mgr = MCPManager([
    {
        "name": "fs",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
    },
    {
        "name": "time",
        "command": "python",
        "args": ["-m", "mcp_server_time"],
    },
])

await mgr.start()

# Pass tool schemas straight into your agent loop's tools list. The
# server name is baked into the description so the model has a routing
# hint, but for dispatch you only use the namespaced name.
schemas = mgr.tool_schemas()
# [
#   {"name": "mcp__fs__read_file",   "description": "[fs] ...",   "input_schema": {...}},
#   {"name": "mcp__fs__write_file",  "description": "[fs] ...",   "input_schema": {...}},
#   {"name": "mcp__time__get_time",  "description": "[time] ...", "input_schema": {...}},
# ]

# In your tool-dispatch path:
if name.startswith("mcp__") and mgr.has_tool(name):
    result = await mgr.dispatch(name, args)
else:
    result = await my_native_dispatch(name, args)

# Shutdown is idempotent; safe to call from a SIGTERM handler:
await mgr.stop()
```

## What `dispatch` returns

A plain string. Text-content blocks from the MCP result are concatenated with newlines; non-text content blocks (Image, Resource, etc.) become `[<TypeName>]` markers so the caller knows something was returned even if it can't be rendered as text.

Errors are returned as strings (`"Error: unknown MCP tool ..."`, `"MCP tool error: ..."`), not raised. This matches the Anthropic tool-use convention where the model expects a string back regardless of success, and the protocol layer handles `is_error` framing.

## Server config shape

```python
{
    "name": "fs",              # required — used as tool-namespace prefix
    "command": "npx",          # required — executable
    "args": ["-y", "..."],     # optional — list of CLI args
    "env": {"FOO": "bar"},     # optional — extra env vars for the subprocess
    "enabled": True,           # optional, default True — set False to skip
}
```

## What this isn't

- **Not an MCP client implementation.** That's the upstream `mcp` SDK; this wraps it.
- **Not an HTTP / SSE transport.** Stdio only. HTTP+SSE is an extension point if you need it.
- **Not a tool authoring helper.** This is the consumer side; for writing MCP servers see Anthropic's docs.

## Tests

```bash
pip install -e ".[test]"
pytest -q
```

Six tests covering the no-SDK / no-server / misconfigured / disabled / dispatch-unknown / stop-idempotent paths. End-to-end tests against a real MCP server live elsewhere (they're slow and depend on the SDK).

## License

MIT.
