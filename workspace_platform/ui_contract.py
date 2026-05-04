from __future__ import annotations

import json
from pathlib import Path
from typing import Any


UI_ENTRYPOINTS: dict[str, dict[str, str]] = {
    "launcher": {
        "entry_script": "launcher.pyw",
        "module": "launcher_app.py",
        "class_name": "CompanionLauncher",
        "main_function": "main",
    },
    "companion": {
        "entry_script": "ow_companion_llm_gui.pyw",
        "module": "ow_companion_llm.py",
        "class_name": "CompanionGUI",
        "main_function": "main",
    },
}

LAUNCHER_FORM_FIELDS: dict[str, Any] = {
    "path_fields": ["script_path", "save_dir", "adapter_dir"],
    "text_fields": ["role_card"],
    "boolean_fields": [
        "enable_vision",
        "enable_voice_input",
        "enable_voice_output",
        "enable_session_summary",
    ],
    "enum_fields": {
        "interaction_mode": ["companion", "advisor", "coach", "autopilot"],
        "spoiler_level": ["none", "hint", "normal", "explicit"],
        "action_permission": ["analysis_only", "suggest_only", "auto_action"],
    },
    "hidden_passthrough_fields": [
        "model",
        "request_visible_messages",
        "persisted_visible_messages",
        "restored_visible_messages",
    ],
}

LAUNCHER_TO_MAIN_ARG_MAP: list[dict[str, str]] = [
    {"field": "save_dir", "arg": "--save_dir"},
    {"field": "adapter_dir", "arg": "--adapter_dir"},
    {"field": "role_card", "arg": "--role_card"},
    {"field": "enable_vision", "arg": "--enable_vision"},
    {"field": "enable_voice_input", "arg": "--enable_voice_input"},
    {"field": "enable_voice_output", "arg": "--enable_voice_output"},
    {"field": "enable_session_summary", "arg": "--enable_session_summary"},
    {"field": "interaction_mode", "arg": "--interaction_mode"},
    {"field": "spoiler_level", "arg": "--spoiler_level"},
    {"field": "action_permission", "arg": "--action_permission"},
    {"field": "model", "arg": "--model"},
    {"field": "request_visible_messages", "arg": "--request_visible_messages"},
    {"field": "persisted_visible_messages", "arg": "--persisted_visible_messages"},
    {"field": "restored_visible_messages", "arg": "--restored_visible_messages"},
    {"field": "enable_ai_action", "arg": "--enable_ai_action"},
]

COMPANION_BOOT_ARGS: list[str] = [
    "--save_dir",
    "--adapter_dir",
    "--prompt",
    "--role_card",
    "--model",
    "--enable_vision",
    "--enable_voice_input",
    "--enable_voice_output",
    "--enable_ai_action",
    "--enable_session_summary",
    "--interaction_mode",
    "--spoiler_level",
    "--action_permission",
    "--request_visible_messages",
    "--persisted_visible_messages",
    "--restored_visible_messages",
]

RUNTIME_PANEL_PAYLOAD_FIELDS: list[str] = [
    "image_text",
    "scene_text",
    "evidence_text",
    "response_confidence_text",
    "response_confidence_level",
    "local_confidence_text",
    "local_confidence_level",
    "confidence_text",
    "confidence_level",
]

ADAPTER_DASHBOARD_PAYLOAD_FIELDS: list[str] = [
    "title",
    "subtitle",
    "focus_badge",
    "focus_prompt",
    "summary_lines",
    "welcome_message",
    "segments",
    "center_title",
    "center_value",
    "center_subtitle",
]

ADAPTER_DASHBOARD_SEGMENT_FIELDS: list[str] = [
    "id",
    "label",
    "start",
    "extent",
    "color",
    "label_text",
    "share_text",
    "value_text",
]

LIBRARY_BROWSER_PAYLOAD_FIELDS: list[str] = [
    "top_id",
    "root_label",
    "root_path",
    "tree",
]

LIBRARY_BROWSER_NODE_FIELDS: list[str] = [
    "label",
    "title",
    "kind",
    "path",
    "children",
]

ADAPTER_UI_HOOKS: list[str] = [
    "_get_game_state_safe",
    "get_library_browser_payload",
    "get_runtime_host_config",
    "get_dynamic_context",
    "get_active_tools",
    "try_fast_response",
    "get_request_settings",
    "get_forced_tool_plan",
    "get_shared_scene_snapshot",
    "get_local_prompt_hints",
    "on_user_message",
    "on_assistant_reply",
    "postprocess_assistant_reply",
    "maybe_record_consistency_case",
]

COMPANION_UI_METHOD_GROUPS: dict[str, list[str]] = {
    "message_flow": [
        "send_message",
        "process_vision_and_fetch",
        "fetch_response",
        "show_reply",
        "append_message",
    ],
    "dashboard": [
        "refresh_adapter_dashboard",
        "apply_adapter_dashboard_payload",
        "draw_adapter_dashboard",
        "render_adapter_dashboard_legend",
    ],
    "library_browser": [
        "ensure_library_browser_window",
        "show_library_browser_for_segment",
        "populate_library_browser_tree",
        "update_library_preview",
    ],
    "debug_window": [
        "ensure_debug_window",
        "update_debug_window",
        "render_request_dashboard_from_debug_window",
    ],
    "runtime_panel": [
        "apply_runtime_panel_payload",
        "refresh_runtime_panel",
    ],
}

LAUNCHER_UI_METHOD_GROUPS: dict[str, list[str]] = {
    "layout_building": [
        "setup_ui",
        "create_detail_row",
        "create_select_row",
        "create_toggle",
    ],
    "state_sync": [
        "on_game_select",
        "collect_current_game_data",
        "save_current_game",
        "update_product_summary",
    ],
    "launcher_actions": [
        "run_self_check",
        "clean_runtime_artifacts",
        "launch_assistant",
    ],
}

UI_REFACTOR_GUARDRAILS: list[str] = [
    "Do not change adapter hook signatures.",
    "Do not change launch argument names or semantics.",
    "Do not change runtime payload key names consumed by UI.",
    "Preserve keyboard shortcuts: backtick toggles UI, Alt voice capture.",
    "Keep non-UI logic in project_config/workspace_platform/adapters untouched.",
]


def build_ui_contract_payload() -> dict[str, Any]:
    return {
        "entrypoints": UI_ENTRYPOINTS,
        "launcher_form_fields": LAUNCHER_FORM_FIELDS,
        "launcher_to_main_arg_map": LAUNCHER_TO_MAIN_ARG_MAP,
        "companion_boot_args": COMPANION_BOOT_ARGS,
        "runtime_panel_payload_fields": RUNTIME_PANEL_PAYLOAD_FIELDS,
        "adapter_dashboard_payload_fields": ADAPTER_DASHBOARD_PAYLOAD_FIELDS,
        "adapter_dashboard_segment_fields": ADAPTER_DASHBOARD_SEGMENT_FIELDS,
        "library_browser_payload_fields": LIBRARY_BROWSER_PAYLOAD_FIELDS,
        "library_browser_node_fields": LIBRARY_BROWSER_NODE_FIELDS,
        "adapter_ui_hooks": ADAPTER_UI_HOOKS,
        "companion_ui_method_groups": COMPANION_UI_METHOD_GROUPS,
        "launcher_ui_method_groups": LAUNCHER_UI_METHOD_GROUPS,
        "ui_refactor_guardrails": UI_REFACTOR_GUARDRAILS,
    }


def write_ui_contract_snapshot(target_path: str | Path) -> Path:
    output_path = Path(target_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(build_ui_contract_payload(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_path


__all__ = [
    "ADAPTER_DASHBOARD_PAYLOAD_FIELDS",
    "ADAPTER_DASHBOARD_SEGMENT_FIELDS",
    "ADAPTER_UI_HOOKS",
    "COMPANION_BOOT_ARGS",
    "COMPANION_UI_METHOD_GROUPS",
    "LAUNCHER_FORM_FIELDS",
    "LAUNCHER_TO_MAIN_ARG_MAP",
    "LAUNCHER_UI_METHOD_GROUPS",
    "LIBRARY_BROWSER_NODE_FIELDS",
    "LIBRARY_BROWSER_PAYLOAD_FIELDS",
    "RUNTIME_PANEL_PAYLOAD_FIELDS",
    "UI_ENTRYPOINTS",
    "UI_REFACTOR_GUARDRAILS",
    "build_ui_contract_payload",
    "write_ui_contract_snapshot",
]
