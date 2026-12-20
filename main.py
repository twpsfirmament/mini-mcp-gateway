import os
from contextlib import asynccontextmanager

import anyio
import uvicorn
import yaml
from mcp.server.lowlevel import Server
from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, REQUEST_TIMEOUT, CallToolResult, ListToolsResult, TextContent
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from backend_manager import BackendManager
from observability import LogMiddleware
from rbac import AccessDenied, is_allowed
from secrets_scan import SecretBlocked, find_secrets
from router import build_routes, check_backend_names
from tool_sync import ToolSync

# Below APISIX's 60s read timeout, so the gateway gives up first and can still log the call.
TOOL_TIMEOUT_SECONDS = 20
# Longer than the tool timeout so in-flight calls can finish, shorter than Kubernetes' 30s grace
# period so lifespan cleanup still runs. Without a limit, uvicorn waits on open connections forever.
SHUTDOWN_GRACE_SECONDS = 25
# Backstop for backends that can't push tool changes (fetch) or a missed notification.
TOOL_REFRESH_SECONDS = 120

bus = InMemorySubscriptionBus()

with open(os.environ.get("GATEWAY_CONFIG", "config.yaml"), encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)
check_backend_names(CONFIG["backends"])


@asynccontextmanager
async def lifespan(server: Server):
    print("[lifespan] start", flush=True)
    manager = BackendManager(CONFIG["backends"])
    try:
        await manager.start()
        merged, routes = build_routes(manager.tools)
        state = {"manager": manager, "merged": merged, "routes": routes}
        sync = ToolSync(manager, state, bus, timeout=TOOL_TIMEOUT_SECONDS, interval=TOOL_REFRESH_SECONDS)
        async with anyio.create_task_group() as tg:
            sync.start(tg)
            yield state
            tg.cancel_scope.cancel()
    finally:
        await manager.close()
        print("[lifespan] closed", flush=True)


# Doesn't check backend MCP servers: one dead backend shouldn't take the whole gateway out of service.
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def on_list_tools(ctx, params) -> ListToolsResult:
    return ListToolsResult(tools=ctx.lifespan_context["merged"])


async def on_call_tool(ctx, params) -> CallToolResult:
    routes = ctx.lifespan_context["routes"]
    if params.name not in routes:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {params.name}")

    backend, original = routes[params.name]
    client = ctx.lifespan_context["manager"].clients[backend]
    return await client.call_tool(original, params.arguments or {}, read_timeout_seconds=TOOL_TIMEOUT_SECONDS)


class ToolErrorResult:
    async def __call__(self, ctx, call_next):
        try:
            return await call_next(ctx)
        except SecretBlocked as e:
            text = e.message
        except MCPError as e:
            if ctx.method != "tools/call" or e.code != REQUEST_TIMEOUT:
                raise
            name = (ctx.params or {}).get("name", "")
            text = f"Tool {name} timed out after {TOOL_TIMEOUT_SECONDS}s"
        # Returned as a tool error, not a protocol error, so the model sees why and can adjust or retry.
        result = CallToolResult(content=[TextContent(text=text)], is_error=True)
        return result.model_dump(by_alias=True, mode="json", exclude_none=True)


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


class SecretBlockMiddleware:
    async def __call__(self, ctx, call_next):
        if ctx.method != "tools/call":
            return await call_next(ctx)

        found = find_secrets((ctx.params or {}).get("arguments") or {}, "arguments")
        if found:
            raise SecretBlocked("arguments", found)

        result = await call_next(ctx)

        found = find_secrets(result, "result")
        if found:
            raise SecretBlocked("result", found)
        return result


server = Server(
    "mini-mcp-gateway",
    lifespan=lifespan,
    on_list_tools=on_list_tools,
    on_call_tool=on_call_tool,
    on_subscriptions_listen=ListenHandler(bus),
)
# Outside LogMiddleware, so the log still sees the raw timeout or secret-block error.
server.middleware.append(ToolErrorResult())
server.middleware.append(LogMiddleware())
server.middleware.append(RBACMiddleware(CONFIG))
# Innermost: only calls RBAC allowed get scanned, and the scan wraps the forward itself.
server.middleware.append(SecretBlockMiddleware())

if __name__ == "__main__":
    host = os.environ.get("GATEWAY_HOST", "127.0.0.1")
    port = int(os.environ.get("GATEWAY_PORT", "8000"))
    # The SDK only turns on its Host check by itself when bound to localhost. On kind the gateway binds
    # to 0.0.0.0 for the Istio sidecar, so the check is set up here, also allowing the Host APISIX sends.
    extra_hosts = [h for h in os.environ.get("GATEWAY_ALLOWED_HOSTS", "").split(",") if h]
    security = None
    if extra_hosts:
        security = TransportSecuritySettings(
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", *extra_hosts],
            # Only browsers send Origin, and no browser should be talking to the deployed gateway.
            allowed_origins=[],
        )
    app = server.streamable_http_app(
        host=host, transport_security=security, custom_starlette_routes=[Route("/health", health)]
    )
    uvicorn.run(app, host=host, port=port, timeout_graceful_shutdown=SHUTDOWN_GRACE_SECONDS)
