from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from workspace_platform.constants import DEFAULT_SETTINGS, SETTINGS_FILE, SETTINGS_TEMPLATE_FILE
from workspace_platform.paths import resolve_path, resolve_placeholders
from workspace_platform.utils import deep_copy_dict, deep_merge, load_json_object


def ensure_settings_file() -> str:
    local_path = Path(SETTINGS_FILE)
    if local_path.exists():
        return str(local_path.resolve())

    local_path.parent.mkdir(parents=True, exist_ok=True)
    template = load_json_object(SETTINGS_TEMPLATE_FILE)
    payload = template if template else {}
    local_path.write_text(json.dumps(payload, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    return str(local_path.resolve())


def load_settings() -> dict[str, Any]:
    settings = deep_copy_dict(DEFAULT_SETTINGS)
    deep_merge(settings, load_json_object(SETTINGS_TEMPLATE_FILE))
    deep_merge(settings, load_json_object(SETTINGS_FILE))

    env_api_key = os.getenv("OW_AI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if env_api_key:
        settings.setdefault("ai", {})["api_key"] = env_api_key

    settings = resolve_placeholders(settings)

    audio = settings.setdefault("audio", {})
    for key in (
        "voices_config_file",
        "tts_backend_bat",
        "vosk_model_path",
        "temp_tts_dir",
        "default_ref_audio_path",
    ):
        audio[key] = resolve_path(str(audio.get(key, "")))

    return settings


__all__ = [
    "ensure_settings_file",
    "load_settings",
]
