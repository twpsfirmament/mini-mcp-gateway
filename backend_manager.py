import sys
from contextlib import AsyncExitStack

from mcp import Client, StdioServerParameters
from mcp_types import Tool

# TODO: load from config.yaml
BACKENDS: dict[str, StdioServerParameters] = {
    "calc": StdioServerParameters(command=sys.executable, args=["servers/calc_server.py"]),
    "time": StdioServerParameters(command=sys.executable, args=["servers/time_server.py"]),
}


class BackendManager:
    def __init__(self):
        self._stack = AsyncExitStack()
        self.clients: dict[str, Client] = {}
        self.tools: dict[str, list[Tool]] = {}

    async def start(self):
        for name, params in BACKENDS.items():
            try:
                client = await self._stack.enter_async_context(Client(params))
                result = await client.list_tools()
            except Exception as e:
                print(f"[skip] {name}: {e!r}")
                continue
            self.clients[name] = client
            self.tools[name] = result.tools

        if not self.clients:
            print("[warn] no backend MCP server available")

    async def close(self):
        await self._stack.aclose()
