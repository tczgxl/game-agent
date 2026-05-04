from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

from workspace_platform.constants import (
    GAME_PATH_FIELDS,
    PROJECT_DIR,
    PROJECT_PATH,
    PROJECT_PLACEHOLDER,
    RUNTIME_DATA_PATH,
    WINDOWS_OUTER_WILDS_SAVE_DIR,
)


def project_path(*parts: str) -> str:
    return str(PROJECT_PATH.joinpath(*parts).resolve())


def project_relative_path(*parts: str) -> str:
    relative = Path(*parts).as_posix()
    if not relative or relative == ".":
        return PROJECT_PLACEHOLDER
    return f"{PROJECT_PLACEHOLDER}/{relative}"


def resolve_path(value: str) -> str:
    if not value:
        return ""

    expanded = os.path.expanduser(os.path.expandvars(value.replace(PROJECT_PLACEHOLDER, PROJECT_DIR)))
    candidate = Path(expanded)
    if not candidate.is_absolute():
        candidate = PROJECT_PATH / candidate
    return str(candidate.resolve())


def _home_placeholder() -> str:
    if os.name == "nt":
        return "%USERPROFILE%"
    return "~"


def _portable_home_path(value: Path) -> str | None:
    try:
        home_path = Path.home().resolve()
        relative = value.relative_to(home_path)
    except ValueError:
        return None

    relative_text = relative.as_posix()
    if not relative_text or relative_text == ".":
        return _home_placeholder()
    return f"{_home_placeholder()}/{relative_text}"


def compact_path(value: str) -> str:
    if not value:
        return ""

    resolved = Path(resolve_path(value))
    try:
        relative = resolved.relative_to(PROJECT_PATH)
    except ValueError:
        home_relative = _portable_home_path(resolved)
        if home_relative is not None:
            return home_relative
        return str(resolved)

    relative_text = relative.as_posix()
    if not relative_text or relative_text == ".":
        return PROJECT_PLACEHOLDER
    return f"{PROJECT_PLACEHOLDER}/{relative_text}"


def _normalize_game_identifier(value: str) -> str:
    return str(value or "").strip().replace("-", "_").replace(" ", "_").lower()


def _is_outer_wilds_game(game_name: str, entry: dict[str, Any] | None = None) -> bool:
    if "outer_wilds" in _normalize_game_identifier(game_name):
        return True

    adapter_dir = ""
    if isinstance(entry, dict):
        adapter_dir = str(entry.get("adapter_dir", ""))
    return "outer_wilds" in _normalize_game_identifier(adapter_dir)


def default_game_save_dir(game_name: str, entry: dict[str, Any] | None = None) -> str:
    if _is_outer_wilds_game(game_name, entry):
        return WINDOWS_OUTER_WILDS_SAVE_DIR
    return ""


def _looks_like_outer_wilds_save_dir(value: str) -> bool:
    normalized = str(value or "").replace("/", "\\").strip().lower().rstrip("\\")
    return normalized.endswith(r"appdata\locallow\mobius digital\outer wilds")


def normalize_save_dir(game_name: str, value: str, entry: dict[str, Any] | None = None) -> str:
    clean = str(value or "").strip()
    portable_default = default_game_save_dir(game_name, entry)
    if _is_outer_wilds_game(game_name, entry):
        if not clean:
            return portable_default
        if _looks_like_outer_wilds_save_dir(clean):
            return portable_default
    return clean


def resolve_placeholders(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace(PROJECT_PLACEHOLDER, PROJECT_DIR)
    if isinstance(value, list):
        return [resolve_placeholders(item) for item in value]
    if isinstance(value, dict):
        return {key: resolve_placeholders(item) for key, item in value.items()}
    return value


def resolve_game_config_paths(game_config: dict[str, Any]) -> dict[str, Any]:
    resolved = copy.deepcopy(game_config)
    for key in GAME_PATH_FIELDS:
        resolved[key] = resolve_path(str(resolved.get(key, "")).strip())
    return resolved


def get_runtime_data_dir(*, create: bool = False) -> str:
    if create:
        RUNTIME_DATA_PATH.mkdir(parents=True, exist_ok=True)
    return str(RUNTIME_DATA_PATH)


def get_runtime_data_subdir(*parts: str, create: bool = False) -> str:
    base = Path(get_runtime_data_dir(create=create))
    target = base.joinpath(*parts)
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return str(target.resolve())


def get_request_metrics_dashboard_dir(*, create: bool = False) -> str:
    return get_runtime_data_subdir("request_metrics_dashboard", create=create)


def get_adapter_runtime_dir(adapter_dir: str, *, create: bool = False) -> str:
    adapter_path = Path(resolve_path(adapter_dir))
    runtime_dir = adapter_path / "runtime"
    if create:
        runtime_dir.mkdir(parents=True, exist_ok=True)
        return str(runtime_dir.resolve())
    if runtime_dir.is_dir():
        return str(runtime_dir.resolve())
    return str(adapter_path.resolve())


def get_adapter_runtime_subdir(adapter_dir: str, *parts: str, create: bool = False) -> str:
    base = Path(get_adapter_runtime_dir(adapter_dir, create=create))
    target = base.joinpath(*parts)
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return str(target.resolve())


def get_adapter_runtime_file(adapter_dir: str, filename: str) -> str:
    return str(Path(get_adapter_runtime_dir(adapter_dir)).joinpath(filename).resolve())


def get_memory_file(adapter_dir: str = "") -> str:
    if adapter_dir:
        return get_adapter_runtime_file(adapter_dir, "alice_memory.json")
    return str((RUNTIME_DATA_PATH / "temp_memory.json").resolve())


def get_session_summary_file(adapter_dir: str = "", game_name: str = "") -> str:
    if adapter_dir:
        return get_adapter_runtime_file(adapter_dir, "session_summary.json")

    safe_name = "".join(ch.lower() if ch.isalnum() else "_" for ch in (game_name or "default")).strip("_")
    if not safe_name:
        safe_name = "default"
    return str((RUNTIME_DATA_PATH / f"{safe_name}_session_summary.json").resolve())


__all__ = [
    "compact_path",
    "default_game_save_dir",
    "get_adapter_runtime_dir",
    "get_adapter_runtime_file",
    "get_adapter_runtime_subdir",
    "get_memory_file",
    "get_request_metrics_dashboard_dir",
    "get_runtime_data_dir",
    "get_runtime_data_subdir",
    "get_session_summary_file",
    "normalize_save_dir",
    "project_path",
    "project_relative_path",
    "resolve_game_config_paths",
    "resolve_path",
    "resolve_placeholders",
]
