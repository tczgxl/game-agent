from __future__ import annotations


def should_expose_action_tools(action_permission: str) -> bool:
    return action_permission == "auto_action"


def filter_tools(tools: list[dict[str, object]], allow_ai_action: bool) -> list[dict[str, object]]:
    if allow_ai_action:
        return list(tools)

    filtered = []
    for tool in tools:
        function_meta = tool.get("function", {}) if isinstance(tool, dict) else {}
        name = str(function_meta.get("name", "") or "")
        if name == "execute_action" or name.startswith("execute_"):
            continue
        filtered.append(tool)
    return filtered


__all__ = [
    "filter_tools",
    "should_expose_action_tools",
]
