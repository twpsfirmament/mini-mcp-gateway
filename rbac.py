from fnmatch import fnmatchcase

from mcp.shared.exceptions import MCPError


class AccessDenied(MCPError):
    # Subclassing keeps the wire error identical to an unknown tool; only our logs can tell them apart.
    pass


def is_allowed(policy: dict, user: str | None, tool_name: str) -> bool:
    role = policy.get("users", {}).get(user)
    patterns = policy.get("roles", {}).get(role, [])
    return any(fnmatchcase(tool_name, p) for p in patterns)
