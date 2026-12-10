from fnmatch import fnmatchcase

import yaml
from mcp.shared.exceptions import MCPError


class AccessDenied(MCPError):
    # Subclassing keeps the wire error identical to an unknown tool; only our logs can tell them apart.
    pass


def load_policy(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def is_allowed(policy: dict, user: str | None, tool_name: str) -> bool:
    role = policy.get("users", {}).get(user)
    patterns = policy.get("roles", {}).get(role, [])
    return any(fnmatchcase(tool_name, p) for p in patterns)
