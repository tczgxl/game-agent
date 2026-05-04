from __future__ import annotations

import importlib.util
import os
from typing import Any

from adapters.shared.adapter_contract import validate_adapter_contract
from workspace_platform.constants import FEATURE_MODULES, REQUIRED_MODULES, SETTINGS_FILE
from workspace_platform.paths import resolve_game_config_paths


def _module_available(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _probe_sts2_api(base_url: str) -> tuple[str, str]:
    del base_url
    return ("warn", "Legacy host probe disabled; rely on adapter diagnostics instead.")


def collect_game_diagnostics(game_config: dict[str, Any], settings: dict[str, Any]) -> list[tuple[str, str]]:
    return collect_game_diagnostics_with_contract(game_config, settings)


def collect_game_diagnostics_with_contract(
    game_config: dict[str, Any],
    settings: dict[str, Any],
    *,
    contract_report: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    diagnostics: list[tuple[str, str]] = []
    resolved_game_config = resolve_game_config_paths(game_config)

    def add(level: str, message: str) -> None:
        diagnostics.append((level, message))

    script_path = str(resolved_game_config.get("script_path", "")).strip()
    if script_path and os.path.isfile(script_path):
        add("ok", f"script found: {script_path}")
    else:
        add("error", "script_path is missing or invalid")

    adapter_dir = str(resolved_game_config.get("adapter_dir", "")).strip()
    skills_path = os.path.join(adapter_dir, "skills", "skills.py") if adapter_dir else ""
    if adapter_dir and os.path.isdir(adapter_dir):
        add("ok", f"adapter found: {adapter_dir}")
    else:
        add("error", "adapter_dir is missing or invalid")

    if skills_path and os.path.isfile(skills_path):
        add("ok", f"adapter skills found: {skills_path}")
    else:
        add("error", "adapter skills file is missing")

    if contract_report is None and adapter_dir and os.path.isdir(adapter_dir) and skills_path and os.path.isfile(skills_path):
        contract_report = validate_adapter_contract(
            adapter_dir,
            game_config=resolved_game_config,
            settings=settings,
        )
    if isinstance(contract_report, dict):
        for level, message in list(contract_report.get("diagnostics", []) or []):
            add(level, message)

    save_dir = str(resolved_game_config.get("save_dir", "")).strip()
    adapter_id = os.path.basename(os.path.normpath(adapter_dir)).strip().lower() if adapter_dir else ""
    if save_dir and os.path.isdir(save_dir):
        add("ok", f"save_dir found: {save_dir}")
    elif adapter_id == "slay_the_spire2":
        add("ok", "save_dir is optional for the STS2 live adapter")
    else:
        add("warn", "save_dir is empty or does not exist")

    api_key = str(settings.get("ai", {}).get("api_key", "") or "").strip()
    if api_key:
        add("ok", "AI api key is configured")
    else:
        add("error", f"AI api key is missing in {SETTINGS_FILE}")

    for module_name in REQUIRED_MODULES:
        if _module_available(module_name):
            add("ok", f"module available: {module_name}")
        else:
            add("error", f"missing Python module: {module_name}")

    if resolved_game_config.get("enable_vision", True):
        for module_name in FEATURE_MODULES["vision"]:
            if _module_available(module_name):
                add("ok", f"vision module available: {module_name}")
            else:
                add("warn", f"vision module missing: {module_name}")

    if resolved_game_config.get("enable_voice_input", False):
        for module_name in FEATURE_MODULES["voice_input"]:
            if _module_available(module_name):
                add("ok", f"voice input module available: {module_name}")
            else:
                add("warn", f"voice input module missing: {module_name}")

        vosk_model_path = settings.get("audio", {}).get("vosk_model_path", "")
        if vosk_model_path and os.path.exists(str(vosk_model_path)):
            add("ok", f"vosk model found: {vosk_model_path}")
        else:
            add("warn", "voice input is enabled but vosk model path is missing")

    if resolved_game_config.get("enable_voice_output", False):
        for module_name in FEATURE_MODULES["voice_output"]:
            if _module_available(module_name):
                add("ok", f"voice output module available: {module_name}")
            else:
                add("warn", f"voice output module missing: {module_name}")

        audio_settings = settings.get("audio", {})
        voices_config_file = audio_settings.get("voices_config_file", "")
        if voices_config_file and os.path.isfile(str(voices_config_file)):
            add("ok", f"voice config found: {voices_config_file}")
        else:
            add("warn", "voice output is enabled but voice config file is missing")

        ref_audio_path = audio_settings.get("default_ref_audio_path", "")
        if ref_audio_path and os.path.isfile(str(ref_audio_path)):
            add("ok", f"reference voice audio found: {ref_audio_path}")
        else:
            add("warn", "reference voice audio is missing")

        if audio_settings.get("tts_backend_auto_start", False):
            tts_backend_bat = audio_settings.get("tts_backend_bat", "")
            if tts_backend_bat and os.path.isfile(str(tts_backend_bat)):
                add("ok", f"TTS backend found: {tts_backend_bat}")
            else:
                add("warn", "TTS backend auto start is enabled but batch file is missing")

    if resolved_game_config.get("enable_ai_action", False):
        action_tool_names = list(contract_report.get("action_tool_names", []) or []) if isinstance(contract_report, dict) else []
        if action_tool_names:
            add("ok", f"AI action tools declared: {', '.join(action_tool_names[:6])}")
        else:
            add("warn", "AI action is enabled but adapter does not declare an execute_* tool")

    return diagnostics


def summarize_diagnostics(diagnostics: list[tuple[str, str]]) -> tuple[str, bool]:
    error_count = sum(1 for level, _message in diagnostics if level == "error")
    warn_count = sum(1 for level, _message in diagnostics if level == "warn")

    lines = [f"Errors: {error_count} | Warnings: {warn_count}", ""]
    for level, message in diagnostics:
        prefix = {
            "ok": "[OK]",
            "warn": "[WARN]",
            "error": "[ERROR]",
        }.get(level, "[INFO]")
        lines.append(f"{prefix} {message}")

    return "\n".join(lines), error_count > 0


__all__ = [
    "_probe_sts2_api",
    "collect_game_diagnostics",
    "collect_game_diagnostics_with_contract",
    "summarize_diagnostics",
]
