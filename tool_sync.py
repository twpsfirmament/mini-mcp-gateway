import anyio
from mcp.client.subscriptions import SubscriptionLost
from mcp.server.subscriptions import SubscriptionBus, ToolsListChanged
from mcp.shared.exceptions import MCPError
from mcp_types import METHOD_NOT_FOUND

from backend_manager import BackendManager
from router import build_routes


class ToolSync:
    """Keeps the merged tool list and routes current when a backend's tools change."""

    def __init__(self, manager: BackendManager, state: dict, bus: SubscriptionBus, timeout: float, interval: float):
        self.manager = manager
        self.state = state
        self.bus = bus
        self.timeout = timeout
        self.interval = interval
        self._lock = anyio.Lock()

    def start(self, tg) -> None:
        for name in self.manager.clients:
            tg.start_soon(self._watch, name)
        tg.start_soon(self._poll)

    async def reload(self, names) -> None:
        async with self._lock:
            for name in names:
                try:
                    await self.manager.refresh(name, self.timeout)
                except Exception as e:
                    # Keep the last known tools: the failure may be a one-off.
                    print(f"[list_changed] {name}: refresh failed, keeping old tools: {e!r}", flush=True)
            merged, routes = build_routes(self.manager.tools)
            if merged == self.state["merged"]:
                return
            # No await between the two, so no request sees one updated without the other.
            self.state["merged"], self.state["routes"] = merged, routes
            print(f"[list_changed] tools now: {sorted(routes)}", flush=True)
        await self.bus.publish(ToolsListChanged())

    async def _watch(self, name: str) -> None:
        # Any way this ends leaves the backend to the poller; a failure here must not reach the task group.
        try:
            async with self.manager.clients[name].listen(tools_list_changed=True) as sub:
                async for _ in sub:
                    await self.reload([name])
            reason = "closed by backend"
        except MCPError as e:
            reason = "not supported" if e.code == METHOD_NOT_FOUND else f"failed: {e!r}"
        except SubscriptionLost:
            reason = "lost (backend gone?)"
        except Exception as e:
            reason = f"failed: {e!r}"
        print(f"[list_changed] {name}: listen {reason}, polling only", flush=True)

    async def _poll(self) -> None:
        while True:
            await anyio.sleep(self.interval)
            await self.reload(list(self.manager.clients))
