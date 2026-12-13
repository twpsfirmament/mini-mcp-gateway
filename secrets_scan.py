import re
from typing import Any

from mcp.shared.exceptions import MCPError
from mcp_types import INTERNAL_ERROR, INVALID_PARAMS

# Only formats with a recognizable shape. A "long random string" rule would also match
# UUIDs, hashes and base64 data, which are normal in tool arguments.
PATTERNS: dict[str, re.Pattern[str]] = {
    "gateway_api_key": re.compile(r"\bmcpgw_[A-Za-z0-9]{32}\b"),
    "github_token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{20,})"),
    "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def find_secrets(value: Any, path: str = "") -> list[tuple[str, str]]:
    """Return (location, kind) for every secret found. Never returns the secret itself."""
    found: list[tuple[str, str]] = []
    if isinstance(value, str):
        found += [(path, kind) for kind, pattern in PATTERNS.items() if pattern.search(value)]
    elif isinstance(value, dict):
        for key, item in value.items():
            found += find_secrets(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found += find_secrets(item, f"{path}[{i}]")
    return found


class SecretBlocked(MCPError):
    """Raised instead of returning, so the log middleware can tell a block apart from other errors."""

    def __init__(self, where: str, findings: list[tuple[str, str]]):
        self.where = where
        self.findings = findings
        found = ", ".join(f"{kind} in {location}" for location, kind in findings)
        if where == "arguments":
            message = f"Blocked by the gateway: the arguments look like they contain a secret ({found}). Remove it and try again."
            code = INVALID_PARAMS
        else:
            # The model should know the call already happened before it decides to retry.
            message = f"Blocked by the gateway: the result looked like it contained a secret ({found}), so it was withheld. The tool did run."
            code = INTERNAL_ERROR
        super().__init__(code, message)
