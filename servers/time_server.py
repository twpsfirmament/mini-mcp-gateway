from datetime import datetime

import anyio
from mcp.server.mcpserver import MCPServer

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


if __name__ == "__main__":
    mcp.run()
