from contextlib import AsyncExitStack

import anyio
from mcp import Client, StdioServerParameters
from mcp_types import Tool


class BackendManager:
    def __init__(self, backends: dict[str, dict]):
        self._backends = {name: StdioServerParameters(**spec) for name, spec in backends.items()}
        self._stack = AsyncExitStack()
        self.clients: dict[str, Client] = {}
        self.tools: dict[str, list[Tool]] = {}

    async def start(self):
        for name, params in self._backends.items():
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

    async def refresh(self, name: str, timeout: float) -> None:
        with anyio.fail_after(timeout):
            # "refresh" skips the SDK's response cache, which could hand back the list we already have.
            result = await self.clients[name].list_tools(cache_mode="refresh")
        self.tools[name] = result.tools

    async def close(self):
        await self._stack.aclose()
