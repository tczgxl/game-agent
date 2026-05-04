from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType
from typing import Any

PROJECT_PATH = Path(__file__).resolve().parents[3]
PROJECT_DIR = str(PROJECT_PATH)
PROJECT_PLACEHOLDER = "${PROJECT_DIR}"

REQUIRED_ATTRIBUTES = {
    "WINDOW_TITLE": str,
    "TOOLS": list,
}
REQUIRED_EXPORTS = REQUIRED_ATTRIBUTES

OPTIONAL_CALLABLE_HOOKS = (
    "_get_game_state_safe",
    "get_launcher_defaults",
    "get_runtime_host_config",
    "get_shared_scene_snapshot",
    "get_dynamic_context",
    "get_active_tools",
    "try_fast_response",
    "get_request_settings",
    "get_forced_tool_plan",
    "get_local_prompt_hints",
    "on_user_message",
    "on_assistant_reply",
    "postprocess_assistant_reply",
    "infer_scene_state",
    "maybe_record_consistency_case",
)
OPTIONAL_CALLABLE_EXPORTS = OPTIONAL_CALLABLE_HOOKS
OPTIONAL_METADATA_EXPORTS = ("SKILL_GROUPS",)

ADAPTER_DIAGNOSTIC_HOOK = "collect_adapter_diagnostics"
VALID_SKILL_GROUP_SCOPES = {"adapter", "shared"}


def resolve_adapter_path(value: str | os.PathLike[str] | Path) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    expanded = os.path.expanduser(os.path.expandvars(text.replace(PROJECT_PLACEHOLDER, PROJECT_DIR)))
    candidate = Path(expanded)
    if not candidate.is_absolute():
        candidate = PROJECT_PATH / candidate
    return str(candidate.resolve())


def get_skills_path(adapter_dir: str) -> str:
    adapter_path = Path(resolve_adapter_path(adapter_dir))
    return str((adapter_path / "skills" / "skills.py").resolve())


def _tool_name(tool: dict[str, Any]) -> str:
    if not isinstance(tool, dict):
        return ""
    function_payload = tool.get("function", {})
    if not isinstance(function_payload, dict):
        return ""
    return str(function_payload.get("name", "")).strip()


def get_declared_tool_names(tools: list[dict[str, Any]] | None) -> set[str]:
    names: set[str] = set()
    if not isinstance(tools, list):
        return names
    for tool in tools:
        name = _tool_name(tool)
        if name:
            names.add(name)
    return names


def tool_name(tool: dict[str, Any]) -> str:
    return _tool_name(tool)


def collect_declared_tool_names(tools: list[dict[str, Any]] | None) -> list[str]:
    return sorted(get_declared_tool_names(tools))


def collect_action_tool_names(tool_names: list[str] | set[str] | None) -> list[str]:
    return sorted(name for name in list(tool_names or []) if name == "execute_action" or name.startswith("execute_"))


def _load_adapter_module(skills_path: str) -> tuple[ModuleType | None, str]:
    module_name = f"adapter_contract_probe_{abs(hash(Path(skills_path).resolve()))}"
    try:
        spec = importlib.util.spec_from_file_location(module_name, skills_path)
        if spec is None or spec.loader is None:
            return None, "failed to create import spec for adapter skills"
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module, ""
    except Exception as exc:
        return None, str(exc)


def load_adapter_module(adapter_dir: str) -> tuple[ModuleType | None, str]:
    adapter_path = str(adapter_dir or "").strip()
    if not adapter_path or not os.path.isdir(adapter_path):
        return None, "adapter_dir is missing or invalid"

    skills_path = get_skills_path(adapter_path)
    if not os.path.isfile(skills_path):
        return None, "skills/skills.py is missing"

    return _load_adapter_module(skills_path)


def _normalize_diagnostic_entry(item: Any) -> tuple[str, str] | None:
    if isinstance(item, tuple) and len(item) == 2:
        level = str(item[0]).strip().lower()
        message = str(item[1]).strip()
        if level and message:
            return level, message
    if isinstance(item, dict):
        level = str(item.get("level", "")).strip().lower()
        message = str(item.get("message", "")).strip()
        if level and message:
            return level, message
    return None


def _normalize_skill_group_names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for item in value:
        name = str(item or "").strip()
        if not name or name in seen:
            continue
        names.append(name)
        seen.add(name)
    return names


def _inspect_skill_groups(
    raw_groups: Any,
    *,
    declared_tool_names: set[str],
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    diagnostics: list[tuple[str, str]] = []
    if raw_groups is None:
        return [], diagnostics
    if not isinstance(raw_groups, list):
        diagnostics.append(("error", "adapter SKILL_GROUPS export must be a list"))
        return [], diagnostics

    normalized_groups: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    assigned_tools: set[str] = set()
    for index, item in enumerate(raw_groups, 1):
        if not isinstance(item, dict):
            diagnostics.append(("error", f"skill group #{index} must be a dict"))
            continue

        group_id = str(item.get("id", "")).strip()
        label = str(item.get("label", "")).strip()
        scope = str(item.get("scope", "")).strip().lower()
        description = str(item.get("description", "")).strip()
        tools = _normalize_skill_group_names(item.get("tools"))

        if not group_id:
            diagnostics.append(("error", f"skill group #{index} is missing id"))
            continue
        if group_id in seen_ids:
            diagnostics.append(("error", f"duplicate skill group id declared: {group_id}"))
            continue
        seen_ids.add(group_id)

        if not label:
            diagnostics.append(("error", f"skill group `{group_id}` is missing label"))
            continue
        if scope not in VALID_SKILL_GROUP_SCOPES:
            diagnostics.append(
                (
                    "error",
                    f"skill group `{group_id}` scope must be one of {sorted(VALID_SKILL_GROUP_SCOPES)}",
                )
            )
            continue
        if not tools:
            diagnostics.append(("error", f"skill group `{group_id}` must list at least one tool"))
            continue

        unknown_tools = [name for name in tools if name not in declared_tool_names]
        if unknown_tools:
            diagnostics.append(
                ("error", f"skill group `{group_id}` references undeclared tools: {', '.join(unknown_tools[:6])}")
            )
            continue

        assigned_tools.update(tools)
        normalized_groups.append(
            {
                "id": group_id,
                "label": label,
                "scope": scope,
                "description": description,
                "tools": tools,
            }
        )

    if normalized_groups:
        ungrouped_tools = sorted(name for name in declared_tool_names if name not in assigned_tools)
        if ungrouped_tools:
            diagnostics.append(
                ("warn", "declared tools not covered by SKILL_GROUPS: " + ", ".join(ungrouped_tools[:8]))
            )
        adapter_count = sum(1 for item in normalized_groups if item.get("scope") == "adapter")
        shared_count = sum(1 for item in normalized_groups if item.get("scope") == "shared")
        diagnostics.append(
            ("ok", f"adapter skill groups: {len(normalized_groups)} (adapter={adapter_count}, shared={shared_count})")
        )
    return normalized_groups, diagnostics


def inspect_adapter_contract(
    adapter_dir: str,
    *,
    allow_action_tools: bool = False,
    save_dir: str = "",
    settings: dict[str, Any] | None = None,
    run_adapter_diagnostics: bool = True,
) -> dict[str, Any]:
    diagnostics: list[tuple[str, str]] = []
    adapter_path = resolve_adapter_path(adapter_dir)
    resolved_save_dir = resolve_adapter_path(save_dir)
    skills_path = get_skills_path(adapter_path)
    report: dict[str, Any] = {
        "adapter_dir": adapter_path,
        "skills_path": skills_path,
        "declared_tool_names": set(),
        "action_tool_names": [],
        "skill_groups": [],
        "adapter_skill_groups": [],
        "shared_skill_groups": [],
        "available_hooks": [],
        "diagnostics": diagnostics,
        "module": None,
        "window_title": "",
    }

    if not adapter_path or not os.path.isdir(adapter_path):
        diagnostics.append(("error", "adapter contract check skipped: adapter_dir is missing or invalid"))
        return report

    if not os.path.isfile(skills_path):
        diagnostics.append(("error", "adapter contract check failed: skills/skills.py is missing"))
        return report

    module, load_error = _load_adapter_module(skills_path)
    if module is None:
        diagnostics.append(("error", f"adapter import failed: {load_error}"))
        return report

    report["module"] = module
    diagnostics.append(("ok", f"adapter import ok: {skills_path}"))

    for attr_name, expected_type in REQUIRED_ATTRIBUTES.items():
        value = getattr(module, attr_name, None)
        if value is None:
            diagnostics.append(("error", f"adapter missing required export: {attr_name}"))
            continue
        if not isinstance(value, expected_type):
            diagnostics.append(("error", f"adapter export `{attr_name}` must be {expected_type.__name__}"))
            continue
        if attr_name == "WINDOW_TITLE" and not str(value).strip():
            diagnostics.append(("warn", "adapter WINDOW_TITLE is empty"))
        if attr_name == "WINDOW_TITLE":
            report["window_title"] = str(value).strip()

    tools = getattr(module, "TOOLS", None)
    if isinstance(tools, list):
        seen_names: set[str] = set()
        invalid_tools = 0
        for index, tool in enumerate(tools):
            if not isinstance(tool, dict):
                invalid_tools += 1
                diagnostics.append(("error", f"tool #{index + 1} must be a dict"))
                continue
            if str(tool.get("type", "")).strip() != "function":
                diagnostics.append(("error", f"tool #{index + 1} must declare `type=function`"))
            name = _tool_name(tool)
            if not name:
                diagnostics.append(("error", f"tool #{index + 1} is missing function.name"))
                continue
            if name in seen_names:
                diagnostics.append(("error", f"duplicate tool name declared: {name}"))
                continue
            seen_names.add(name)
            if not hasattr(module, name):
                diagnostics.append(("error", f"declared tool is missing callable export: {name}"))
                continue
            target = getattr(module, name)
            if not callable(target):
                diagnostics.append(("error", f"declared tool export is not callable: {name}"))
        report["declared_tool_names"] = seen_names
        report["action_tool_names"] = sorted(name for name in seen_names if name == "execute_action" or name.startswith("execute_"))
        diagnostics.append(("ok", f"adapter declared tools: {len(seen_names)}"))
        if invalid_tools:
            diagnostics.append(("warn", f"adapter contains {invalid_tools} invalid tool entries"))
    else:
        diagnostics.append(("error", "adapter TOOLS export must be a list"))

    available_hooks: list[str] = []
    for hook_name in OPTIONAL_CALLABLE_HOOKS + (ADAPTER_DIAGNOSTIC_HOOK,):
        if not hasattr(module, hook_name):
            continue
        if not callable(getattr(module, hook_name)):
            diagnostics.append(("error", f"adapter hook is present but not callable: {hook_name}"))
            continue
        available_hooks.append(hook_name)
    report["available_hooks"] = available_hooks

    skill_groups, skill_group_diagnostics = _inspect_skill_groups(
        getattr(module, "SKILL_GROUPS", None),
        declared_tool_names=set(report["declared_tool_names"] or []),
    )
    report["skill_groups"] = skill_groups
    report["adapter_skill_groups"] = [item for item in skill_groups if item.get("scope") == "adapter"]
    report["shared_skill_groups"] = [item for item in skill_groups if item.get("scope") == "shared"]
    diagnostics.extend(skill_group_diagnostics)

    declared_tool_names = report["declared_tool_names"]
    if allow_action_tools:
        action_tool_names = list(report["action_tool_names"])
        if action_tool_names:
            diagnostics.append(("ok", "adapter action tools declared: " + ", ".join(action_tool_names[:6])))
        else:
            diagnostics.append(("warn", "AI action is enabled but adapter does not declare an execute_* tool"))

    if run_adapter_diagnostics and callable(getattr(module, ADAPTER_DIAGNOSTIC_HOOK, None)):
        try:
            extra_items = getattr(module, ADAPTER_DIAGNOSTIC_HOOK)(
                save_dir=resolved_save_dir,
                adapter_dir=adapter_path,
                settings=settings or {},
            )
            if isinstance(extra_items, list):
                for item in extra_items:
                    normalized = _normalize_diagnostic_entry(item)
                    if normalized is not None:
                        diagnostics.append(normalized)
        except Exception as exc:
            diagnostics.append(("error", f"adapter diagnostic hook failed: {exc}"))

    return report


def validate_adapter_contract(
    adapter_dir: str,
    *,
    game_config: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
    run_adapter_diagnostics: bool = True,
) -> dict[str, Any]:
    config = game_config if isinstance(game_config, dict) else {}
    return inspect_adapter_contract(
        adapter_dir,
        allow_action_tools=bool(config.get("enable_ai_action", False)),
        save_dir=str(config.get("save_dir", "")).strip(),
        settings=settings or {},
        run_adapter_diagnostics=run_adapter_diagnostics,
    )


def validate_adapter_skills(skills_path: str | Path) -> dict[str, Any]:
    path = Path(skills_path).resolve()
    adapter_dir = str(path.parent.parent)
    return inspect_adapter_contract(adapter_dir)
