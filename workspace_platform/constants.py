from __future__ import annotations

from pathlib import Path
from typing import Any


PROJECT_PATH = Path(__file__).resolve().parents[1]
PROJECT_DIR = str(PROJECT_PATH)
PROJECT_PLACEHOLDER = "${PROJECT_DIR}"

CONFIG_DIR = PROJECT_PATH / "config"
SETTINGS_TEMPLATE_FILE = str((CONFIG_DIR / "ow_settings.json").resolve())
SETTINGS_FILE = str((CONFIG_DIR / "ow_settings.local.json").resolve())
LAUNCHER_CONFIG_FILE = str((CONFIG_DIR / "games_manager_config.json").resolve())

RUNTIME_DATA_PATH = (PROJECT_PATH / "runtime_data").resolve()
RUNTIME_DATA_DIR = str(RUNTIME_DATA_PATH)
ADAPTERS_DIR = (PROJECT_PATH / "adapters").resolve()

ADAPTER_MANIFEST_FILENAME = "adapter_manifest.json"
ADAPTER_MANIFEST_SCHEMA_VERSION = 1
GAME_PATH_FIELDS = ("script_path", "save_dir", "adapter_dir")
WINDOWS_OUTER_WILDS_SAVE_DIR = r"%USERPROFILE%\AppData\LocalLow\Mobius Digital\Outer Wilds"

DEFAULT_SETTINGS: dict[str, Any] = {
    "ai": {
        "api_key": "",
        "base_url": "https://llm.xiaochisaas.com/v1",
        "model": "gemini-3.1-pro-high",
        "request_timeout_seconds": 45,
    },
    "browser": {
        "devtools_enabled": True,
        "devtools_host": "127.0.0.1",
        "devtools_ports": [9222, 9223],
        "devtools_timeout_seconds": 2.0,
    },
    "audio": {
        "voices_config_file": "config/ow_voices.json",
        "tts_backend_bat": "..\\GPT-SoVITS-v2pro-20250604\\ceshi.bat",
        "tts_backend_auto_start": True,
        "vosk_model_path": "..\\vosk-model-cn\\vosk-model-small-cn-0.22",
        "temp_tts_dir": "runtime_data/temp_tts",
        "default_ref_audio_path": "assets/audio/chenquanyu.wav",
    },
}

REQUIRED_MODULES = ("openai", "requests", "websockets")
FEATURE_MODULES = {
    "vision": ("mss", "PIL"),
    "voice_input": ("sounddevice", "vosk", "numpy"),
    "voice_output": ("edge_tts", "pygame"),
}

INTERACTION_MODES = ("companion", "advisor", "coach", "autopilot")
SPOILER_LEVELS = ("none", "hint", "normal", "explicit")
ACTION_PERMISSIONS = ("analysis_only", "suggest_only", "auto_action")

RUNTIME_LOG_KEEP_RECENT = 12
RUNTIME_TEST_DIR_NAMES = {"consistency_case_test"}
RUNTIME_TEST_DIR_PREFIXES = ("selftest_",)

__all__ = [
    "ACTION_PERMISSIONS",
    "ADAPTER_MANIFEST_FILENAME",
    "ADAPTER_MANIFEST_SCHEMA_VERSION",
    "ADAPTERS_DIR",
    "CONFIG_DIR",
    "DEFAULT_SETTINGS",
    "FEATURE_MODULES",
    "GAME_PATH_FIELDS",
    "INTERACTION_MODES",
    "LAUNCHER_CONFIG_FILE",
    "PROJECT_DIR",
    "PROJECT_PATH",
    "PROJECT_PLACEHOLDER",
    "REQUIRED_MODULES",
    "RUNTIME_DATA_DIR",
    "RUNTIME_DATA_PATH",
    "RUNTIME_LOG_KEEP_RECENT",
    "RUNTIME_TEST_DIR_NAMES",
    "RUNTIME_TEST_DIR_PREFIXES",
    "SETTINGS_FILE",
    "SETTINGS_TEMPLATE_FILE",
    "SPOILER_LEVELS",
    "WINDOWS_OUTER_WILDS_SAVE_DIR",
]
