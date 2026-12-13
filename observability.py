import json
import time
from datetime import datetime, timezone

import anyio
from mcp.shared.exceptions import MCPError
from mcp_types import REQUEST_TIMEOUT

from rbac import AccessDenied
from secrets_scan import SecretBlocked


class LogMiddleware:
    async def __call__(self, ctx, call_next):
        if ctx.request_id is None:
            return await call_next(ctx)
        # The SDK re-runs tools/list on the tools/call's HTTP request to validate Mcp-Param headers;
        # skip it so one client call logs one line. Legacy-era requests carry no Mcp-Method header.
        header_method = ctx.request.headers.get("mcp-method") if ctx.request is not None else None
        if header_method is not None and header_method != ctx.method:
            return await call_next(ctx)

        params = ctx.params or {}
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "consumer": ctx.request.headers.get("x-consumer-username") if ctx.request is not None else None,
            "method": ctx.method,
        }
        if ctx.method == "tools/call":
            name = params.get("name", "")
            route = ctx.lifespan_context.get("routes", {}).get(name)
            arguments = params.get("arguments")
            entry["tool"] = name
            entry["backend"] = route[0] if route else None
            # Keys only: argument values may hold secrets or personal data.
            entry["arg_keys"] = sorted(arguments) if isinstance(arguments, dict) else []

        start = time.perf_counter()
        try:
            result = await call_next(ctx)
        except AccessDenied:
            entry["outcome"] = "denied"
            raise
        except SecretBlocked as e:
            entry["outcome"] = "secret_blocked"
            # Where and what kind only, never the value.
            entry["secret_in"] = e.where
            entry["secrets"] = [{"location": loc, "kind": kind} for loc, kind in e.findings]
            raise
        except MCPError as e:
            entry["outcome"] = "timeout" if e.code == REQUEST_TIMEOUT else "error"
            entry["error_code"] = e.code
            raise
        except anyio.get_cancelled_exc_class():
            # The client disconnected (or APISIX timed out first), so the SDK cancelled the call.
            entry["outcome"] = "cancelled"
            raise
        except Exception:
            entry["outcome"] = "error"
            raise
        else:
            is_tool_error = isinstance(result, dict) and result.get("isError") is True
            entry["outcome"] = "tool_error" if is_tool_error else "ok"
            return result
        finally:
            entry["duration_ms"] = round((time.perf_counter() - start) * 1000, 1)
            print(json.dumps(entry), flush=True)
