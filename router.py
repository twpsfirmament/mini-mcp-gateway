from mcp_types import Tool

SEP = "__"


# Tool names may contain SEP, so backend names must not, or two public names could collide.
def check_backend_names(names) -> None:
    for name in names:
        if SEP in name:
            raise ValueError(f"backend name {name!r} must not contain {SEP!r}")


def build_routes(
    tools_by_backend: dict[str, list[Tool]],
) -> tuple[list[Tool], dict[str, tuple[str, str]]]:
    """Return the namespaced tool list and a map of public name -> (backend, original name)."""
    merged: list[Tool] = []
    routes: dict[str, tuple[str, str]] = {}
    for backend, tools in tools_by_backend.items():
        for tool in tools:
            public_name = f"{backend}{SEP}{tool.name}"
            merged.append(tool.model_copy(update={"name": public_name}))
            routes[public_name] = (backend, tool.name)
    return merged, routes
