from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from workspace_platform.constants import (
    ACTION_PERMISSIONS,
    ADAPTER_MANIFEST_FILENAME,
    ADAPTERS_DIR,
    GAME_PATH_FIELDS,
    INTERACTION_MODES,
    LAUNCHER_CONFIG_FILE,
    SPOILER_LEVELS,
)
from workspace_platform.paths import compact_path, default_game_save_dir, normalize_save_dir, project_relative_path
from workspace_platform.utils import deep_merge, load_json_object


def _blank_game_config_defaults(game_name: str, entry: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "script_path": project_relative_path("ow_companion_llm.py"),
        "save_dir": default_game_save_dir(game_name, entry),
        "adapter_dir": "",
        "role_card": "",
        "ai_prompt": "",
        "model": "",
        "request_visible_messages": "",
        "persisted_visible_messages": "",
        "restored_visible_messages": "",
        "enable_voice_input": False,
        "enable_voice_output": False,
        "enable_vision": True,
        "enable_ai_action": False,
        "interaction_mode": "advisor",
        "spoiler_level": "normal",
        "action_permission": "analysis_only",
        "enable_session_summary": True,
        "status": "ready",
    }


def _default_adapter_config(
    game_name: str,
    adapter_dir_name: str,
    role_card: str,
    *,
    enable_vision: bool,
    interaction_mode: str,
    spoiler_level: str,
    action_permission: str,
    request_visible_messages: int | str = "",
    persisted_visible_messages: int | str = "",
    restored_visible_messages: int | str = "",
    status: str = "ready",
) -> dict[str, Any]:
    adapter_dir = project_relative_path("adapters", adapter_dir_name)
    config = _blank_game_config_defaults(game_name, {"adapter_dir": adapter_dir})
    config.update(
        {
            "adapter_dir": adapter_dir,
            "role_card": role_card,
            "ai_prompt": role_card,
            "enable_vision": enable_vision,
            "interaction_mode": interaction_mode,
            "spoiler_level": spoiler_level,
            "action_permission": action_permission,
            "request_visible_messages": request_visible_messages,
            "persisted_visible_messages": persisted_visible_messages,
            "restored_visible_messages": restored_visible_messages,
            "status": status,
        }
    )
    return config


def _legacy_default_game_configs() -> dict[str, Any]:
    outer_wilds_role_card = (
        "You are a calm, low-pressure space companion. Speak gently and protect the player's sense of discovery. "
        "Use shared scene snapshots when available to ground the answer in the current need, scene guess, and next useful direction."
    )
    sts2_role_card = (
        "You are a cool-headed tactical coach. Sound sharp, reliable, and easy to follow. "
        "Use shared scene snapshots and local runtime contracts when available, and lead with the recommendation, visible reason, and next step."
    )
    onboarding_role_card = (
        "You are an enterprise onboarding coach for new AI builders. "
        "Be clear, practical, and conservative on compliance topics. "
        "When the manual is insufficient, say so plainly instead of guessing."
    )
    return {
        "Outer Wilds (星际拓荒)": _default_adapter_config(
            "Outer Wilds (星际拓荒)",
            "outer_wilds",
            outer_wilds_role_card,
            enable_vision=True,
            interaction_mode="companion",
            spoiler_level="hint",
            action_permission="analysis_only",
        ),
        "杀戮尖塔2": _default_adapter_config(
            "杀戮尖塔2",
            "slay_the_spire2",
            sts2_role_card,
            enable_vision=False,
            interaction_mode="coach",
            spoiler_level="normal",
            action_permission="analysis_only",
            request_visible_messages=4,
            persisted_visible_messages=4,
            restored_visible_messages=2,
        ),
        "Enterprise Onboarding": _default_adapter_config(
            "Enterprise Onboarding",
            "enterprise_onboarding",
            onboarding_role_card,
            enable_vision=False,
            interaction_mode="coach",
            spoiler_level="explicit",
            action_permission="analysis_only",
            request_visible_messages=4,
            persisted_visible_messages=4,
            restored_visible_messages=2,
        ),
    }


def _load_adapter_manifest_file(manifest_path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _build_manifest_game_entry(adapter_dir: Path, manifest: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    if not bool(manifest.get("discoverable", True)):
        return None

    game_name = str(manifest.get("game_name", "")).strip()
    if not game_name:
        return None

    default_config = manifest.get("default_config", {})
    if not isinstance(default_config, dict):
        default_config = {}

    adapter_dir_value = str(default_config.get("adapter_dir", "")).strip() or project_relative_path("adapters", adapter_dir.name)
    config = _blank_game_config_defaults(game_name, {"adapter_dir": adapter_dir_value})
    config["adapter_dir"] = adapter_dir_value
    deep_merge(config, copy.deepcopy(default_config))

    if not str(config.get("script_path", "")).strip():
        config["script_path"] = project_relative_path("ow_companion_llm.py")
    if not str(config.get("adapter_dir", "")).strip():
        config["adapter_dir"] = adapter_dir_value

    role_card = str(config.get("role_card", config.get("ai_prompt", "")))
    config["role_card"] = role_card
    config["ai_prompt"] = role_card
    config["save_dir"] = normalize_save_dir(game_name, str(config.get("save_dir", "")), config)
    return game_name, config


def _discover_manifest_game_configs() -> dict[str, Any]:
    discovered: dict[str, Any] = {}
    if not ADAPTERS_DIR.exists():
        return discovered

    for adapter_dir in sorted(ADAPTERS_DIR.iterdir(), key=lambda item: item.name.lower()):
        if not adapter_dir.is_dir():
            continue
        manifest_path = adapter_dir / ADAPTER_MANIFEST_FILENAME
        if not manifest_path.is_file():
            continue
        manifest = _load_adapter_manifest_file(manifest_path)
        if manifest is None:
            continue
        entry = _build_manifest_game_entry(adapter_dir, manifest)
        if entry is None:
            continue
        game_name, game_config = entry
        discovered[game_name] = game_config
    return discovered


def _default_game_configs() -> dict[str, Any]:
    discovered = _discover_manifest_game_configs()
    return discovered or _legacy_default_game_configs()


def normalize_game_entry(
    game_name: str,
    entry: dict[str, Any] | None,
    *,
    default_configs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entry = entry or {}
    defaults = _blank_game_config_defaults(game_name, entry)
    default_map = default_configs if isinstance(default_configs, dict) else _default_game_configs()
    configured_defaults = default_map.get(game_name, {})
    if isinstance(configured_defaults, dict):
        deep_merge(defaults, copy.deepcopy(configured_defaults))

    normalized = copy.deepcopy(defaults)
    normalized.update(entry)
    normalized["save_dir"] = normalize_save_dir(game_name, str(normalized.get("save_dir", "")), normalized)
    if "role_card" in entry:
        normalized["role_card"] = "" if entry.get("role_card") is None else str(entry.get("role_card"))
    elif "ai_prompt" in entry:
        normalized["role_card"] = "" if entry.get("ai_prompt") is None else str(entry.get("ai_prompt"))
    else:
        normalized["role_card"] = str(defaults.get("role_card", defaults.get("ai_prompt", "")))
    normalized["ai_prompt"] = normalized["role_card"]
    normalized["model"] = "" if normalized.get("model") is None else str(normalized.get("model", "")).strip()
    if normalized.get("interaction_mode") not in INTERACTION_MODES:
        normalized["interaction_mode"] = defaults["interaction_mode"]
    if normalized.get("spoiler_level") not in SPOILER_LEVELS:
        normalized["spoiler_level"] = defaults["spoiler_level"]
    if normalized.get("action_permission") not in ACTION_PERMISSIONS:
        normalized["action_permission"] = defaults["action_permission"]
    for key in ("request_visible_messages", "persisted_visible_messages", "restored_visible_messages"):
        value = normalized.get(key, defaults.get(key, ""))
        if value in ("", None):
            normalized[key] = ""
        else:
            try:
                normalized[key] = max(int(value), 0)
            except (TypeError, ValueError):
                normalized[key] = defaults.get(key, "")
    normalized["enable_session_summary"] = bool(normalized.get("enable_session_summary", defaults["enable_session_summary"]))
    normalized["enable_ai_action"] = normalized["action_permission"] == "auto_action"
    for key in GAME_PATH_FIELDS:
        normalized[key] = compact_path(str(normalized.get(key, "")).strip())
    return normalized


def load_game_configs() -> dict[str, Any]:
    default_configs = _default_game_configs()
    try:
        stored_configs = load_json_object(LAUNCHER_CONFIG_FILE)
    except Exception:
        stored_configs = {}
    merged: dict[str, Any] = {}

    for game_name, entry in stored_configs.items():
        if not isinstance(entry, dict):
            continue
        merged[game_name] = normalize_game_entry(game_name, entry, default_configs=default_configs)

    for game_name, entry in default_configs.items():
        if game_name in merged or not isinstance(entry, dict):
            continue
        merged[game_name] = normalize_game_entry(game_name, entry, default_configs=default_configs)

    return merged


def _strip_derived_fields(entry: dict[str, Any]) -> dict[str, Any]:
    clean = dict(entry)
    clean.pop("ai_prompt", None)
    clean.pop("enable_ai_action", None)
    return clean


def _values_match(key: str, current: Any, default: Any) -> bool:
    if key in GAME_PATH_FIELDS:
        return compact_path(str(current or "").strip()) == compact_path(str(default or "").strip())
    return current == default


def _compute_game_config_overrides(
    game_name: str,
    normalized_entry: dict[str, Any],
    default_entry: dict[str, Any],
) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    for key, value in _strip_derived_fields(normalized_entry).items():
        if _values_match(key, value, default_entry.get(key)):
            continue
        overrides[key] = value

    if "role_card" in overrides:
        overrides.pop("ai_prompt", None)
    return overrides


def save_game_configs(data: dict[str, Any]) -> None:
    default_configs = _default_game_configs()
    normalized = {
        game_name: normalize_game_entry(game_name, entry, default_configs=default_configs)
        for game_name, entry in data.items()
    }

    stored: dict[str, Any] = {}
    for game_name, normalized_entry in normalized.items():
        if game_name in default_configs:
            default_entry = normalize_game_entry(game_name, default_configs.get(game_name, {}), default_configs=default_configs)
            overrides = _compute_game_config_overrides(game_name, normalized_entry, default_entry)
            if overrides:
                stored[game_name] = overrides
            continue

        stored[game_name] = _strip_derived_fields(normalized_entry)

    target = Path(LAUNCHER_CONFIG_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(stored, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")


__all__ = [
    "load_game_configs",
    "normalize_game_entry",
    "save_game_configs",
]
