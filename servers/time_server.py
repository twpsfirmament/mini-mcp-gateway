from datetime import datetime

import anyio
from mcp.server.mcpserver import Context, MCPServer

mcp = MCPServer("time")


@mcp.tool()
def get_time() -> str:
    """Return the current local time in ISO 8601 format."""
    return datetime.now().isoformat()


@mcp.tool()
async def sleep(seconds: float) -> str:
    """Wait for the given number of seconds, then return. Used to test timeouts."""
    # Async on purpose: sync tools run in a worker thread, which a cancel cannot interrupt.
    await anyio.sleep(seconds)
    return f"slept {seconds}s"


@mcp.tool()
async def add_tool(name: str, ctx: Context) -> str:
    """Register a new tool at runtime and announce it. Used to test tools/list_changed."""
    mcp.add_tool(lambda: f"hello from {name}", name=name, description="Added at runtime by add_tool.")
    await ctx.notify_tools_changed()
    return f"added {name}"


if __name__ == "__main__":
    mcp.run()
