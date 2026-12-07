from datetime import datetime

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("time")


@mcp.tool()
def get_time() -> str:
    """Return the current local time in ISO 8601 format."""
    return datetime.now().isoformat()


if __name__ == "__main__":
    mcp.run()
