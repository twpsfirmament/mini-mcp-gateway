import os
from contextlib import asynccontextmanager

import uvicorn
from mcp.server.lowlevel import Server
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, ListToolsResult

from backend_manager import BackendManager
from observability import LogMiddleware
from rbac import AccessDenied, is_allowed, load_policy
from router import build_routes


@asynccontextmanager
async def lifespan(server: Server):
    print("[lifespan] start", flush=True)
    manager = BackendManager()
    try:
        await manager.start()
        merged, routes = build_routes(manager.tools)
        yield {"manager": manager, "merged": merged, "routes": routes}
    finally:
        await manager.close()
        print("[lifespan] closed", flush=True)


async def on_list_tools(ctx, params) -> ListToolsResult:
    return ListToolsResult(tools=ctx.lifespan_context["merged"])


async def on_call_tool(ctx, params) -> CallToolResult:
    routes = ctx.lifespan_context["routes"]
    if params.name not in routes:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {params.name}")

    backend, original = routes[params.name]
    client = ctx.lifespan_context["manager"].clients[backend]
    return await client.call_tool(original, params.arguments or {})


class RBACMiddleware:
    def __init__(self, policy: dict):
        self.policy = policy

    async def __call__(self, ctx, call_next):
        user = ctx.request.headers.get("x-consumer-username") if ctx.request is not None else None

        if ctx.method == "tools/call":
            name = (ctx.params or {}).get("name", "")
            if not is_allowed(self.policy, user, name):
                # Same error as a nonexistent tool, so callers can't probe what exists.
                raise AccessDenied(INVALID_PARAMS, f"Unknown tool: {name}")

        result = await call_next(ctx)

        # The SDK has already serialized the handler's result into a dict at this point.
        if ctx.method == "tools/list" and isinstance(result, dict):
            visible = [t for t in result.get("tools", []) if is_allowed(self.policy, user, t["name"])]
            result = {**result, "tools": visible}
        return result


server = Server(
    "mini-mcp-gateway",
    lifespan=lifespan,
    on_list_tools=on_list_tools,
    on_call_tool=on_call_tool,
)
server.middleware.append(LogMiddleware())
server.middleware.append(RBACMiddleware(load_policy(os.environ.get("GATEWAY_CONFIG", "config.yaml"))))

if __name__ == "__main__":
    host = os.environ.get("GATEWAY_HOST", "127.0.0.1")
    port = int(os.environ.get("GATEWAY_PORT", "8000"))
    # The SDK decides whether to enable DNS rebinding protection from this host value.
    uvicorn.run(server.streamable_http_app(host=host), host=host, port=port)
