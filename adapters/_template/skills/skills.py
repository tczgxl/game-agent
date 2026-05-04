from __future__ import annotations

import os
import sys


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADAPTER_DIR = os.path.dirname(CURRENT_DIR)
PROJECT_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))

for path in (CURRENT_DIR, ADAPTER_DIR, PROJECT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)


WINDOW_TITLE = "Template Adapter"


def read_adapter_overview(**_kwargs) -> str:
    return "Template adapter is connected. Replace this tool with your first real capability."


def get_runtime_host_config(**_kwargs) -> dict[str, object]:
    return {
        "focus_window_title": WINDOW_TITLE,
        "spoiler_rules": {
            "none": "Keep answers minimal and grounded.",
            "hint": "Prefer hints first, then direct answers when the user clearly asks.",
            "normal": "Give direct grounded answers.",
            "explicit": "Give direct grounded answers and explicit step-by-step help.",
        },
        "extra_system_rules": [],
    }


def get_dynamic_context(user_text: str = "", **_kwargs) -> str:
    latest_user_text = str(user_text or "").strip()
    return "\n".join(
        [
            "You are running inside the shared adapter host runtime.",
            "Prefer grounded answers and declared tools over guessing.",
            f"Latest user text: {latest_user_text or '<empty>'}",
        ]
    )


def get_request_settings(**_kwargs) -> dict[str, object]:
    return {
        "max_context_visible_messages": 4,
        "max_persisted_visible_messages": 4,
        "restored_visible_messages": 2,
        "include_latest_user_image": False,
    }


def get_active_tools(all_tools: list[dict], **_kwargs) -> list[str]:
    del all_tools
    return ["read_adapter_overview"]


def try_fast_response(**_kwargs):
    return None


def collect_adapter_diagnostics(**_kwargs):
    return [("ok", "template adapter diagnostics hook is connected")]


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_adapter_overview",
            "description": "Read the adapter overview text.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
]


SKILL_GROUPS = [
    {
        "id": "template_core",
        "label": "Template Core Skills",
        "scope": "adapter",
        "description": "Adapter-specific starter tools for the template runtime.",
        "tools": ["read_adapter_overview"],
    }
]
