import argparse
import asyncio
import base64
import ctypes
import importlib.util
import io
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
from pathlib import Path
from tkinter import ttk

import requests
from openai import OpenAI

import project_config
from ui_theme import GUI_XIANG_THEME, apply_ttk_theme
from adapters.shared.adapter_contract import get_declared_tool_names
from adapters.shared.runtime_contract import (
    build_local_decision_summary,
    build_scene_snapshot_prompt,
    build_scene_snapshot_summary,
    coerce_scene_snapshot,
)


parser = argparse.ArgumentParser()
parser.add_argument("--save_dir", type=str, default="")
parser.add_argument("--adapter_dir", type=str, default="")
parser.add_argument(
    "--prompt",
    type=str,
    default="You are a helpful game companion. Use the information you receive to guide the player.",
)
parser.add_argument("--role_card", type=str, default="")
parser.add_argument("--model", type=str, default="")
parser.add_argument("--enable_vision", action="store_true", help="Enable screenshot analysis")
parser.add_argument("--enable_voice_input", action="store_true", help="Enable global Alt voice capture")
parser.add_argument("--enable_voice_output", action="store_true", help="Enable TTS playback")
parser.add_argument("--enable_ai_action", action="store_true", help="Allow AI action tools")
parser.add_argument("--enable_session_summary", action="store_true", help="Enable session summary persistence")
parser.add_argument("--interaction_mode", type=str, default="advisor")
parser.add_argument("--spoiler_level", type=str, default="normal")
parser.add_argument("--action_permission", type=str, default="analysis_only")
parser.add_argument("--request_visible_messages", type=int, default=None)
parser.add_argument("--persisted_visible_messages", type=int, default=None)
parser.add_argument("--restored_visible_messages", type=int, default=None)
args, _unknown = parser.parse_known_args()

if args.save_dir:
    args.save_dir = args.save_dir.strip('"\'')
if args.adapter_dir:
    args.adapter_dir = args.adapter_dir.strip('"\'')

SETTINGS = project_config.load_settings()
AI_SETTINGS = SETTINGS.get("ai", {})
AUDIO_SETTINGS = SETTINGS.get("audio", {})

AI_API_KEY = str(AI_SETTINGS.get("api_key", "")).strip()
AI_BASE_URL = str(AI_SETTINGS.get("base_url", "")).strip()
AI_MODEL_NAME = str(args.model or AI_SETTINGS.get("model", "")).strip()
try:
    AI_REQUEST_TIMEOUT_SECONDS = max(float(AI_SETTINGS.get("request_timeout_seconds", 45) or 45), 5.0)
except Exception:
    AI_REQUEST_TIMEOUT_SECONDS = 45.0
MEMORY_FILE = project_config.get_memory_file(args.adapter_dir)
SESSION_SUMMARY_FILE = project_config.get_session_summary_file(args.adapter_dir)
DEFAULT_ROLE_CARD = "You are a helpful game companion. Adapt your tone to the chosen role card."
MAX_CONTEXT_VISIBLE_MESSAGES = 6
MAX_PERSISTED_VISIBLE_MESSAGES = 6
RESTORED_VISIBLE_MESSAGES = 4
MAX_TOOL_CONTENT_CHARS = 1200
DEFAULT_REQUEST_SETTINGS = {
    "max_context_visible_messages": MAX_CONTEXT_VISIBLE_MESSAGES,
    "max_persisted_visible_messages": MAX_PERSISTED_VISIBLE_MESSAGES,
    "restored_visible_messages": RESTORED_VISIBLE_MESSAGES,
    "include_latest_user_image": True,
}
BILI_BRIDGE_HEALTH_URL = "http://127.0.0.1:8790/health"
BILI_BRIDGE_DIR_ENV = "MIND_AGENT_BILI_BRIDGE_DIR"

if args.interaction_mode not in project_config.INTERACTION_MODES:
    args.interaction_mode = "advisor"
if args.spoiler_level not in project_config.SPOILER_LEVELS:
    args.spoiler_level = "normal"
if args.action_permission not in project_config.ACTION_PERMISSIONS:
    args.action_permission = "analysis_only"

ALLOW_ACTION_TOOLS = project_config.should_expose_action_tools(args.action_permission) or args.enable_ai_action

MODE_LABELS = {
    "companion": "陪伴模式",
    "advisor": "建议模式",
    "coach": "教练模式",
    "autopilot": "自动驾驶（测试）",
}
SPOILER_LABELS = {
    "none": "无剧透",
    "hint": "轻提示",
    "normal": "正常",
    "explicit": "直接说明",
}
ACTION_LABELS = {
    "analysis_only": "仅分析",
    "suggest_only": "只给建议",
    "auto_action": "允许自动执行（测试）",
}

loaded_skills_module = None
DYN_WINDOW_TITLE = "None"
DYN_TOOLS = []
LATEST_RUNTIME_CAPTURE: dict[str, object] = {
    "image_base64": "",
    "captured_at": "",
    "vision_error": "",
    "user_text": "",
}

if args.adapter_dir and os.path.exists(os.path.join(args.adapter_dir, "skills", "skills.py")):
    try:
        skills_path = os.path.join(args.adapter_dir, "skills", "skills.py")
        spec = importlib.util.spec_from_file_location("dynamic_skills", skills_path)
        loaded_skills_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded_skills_module)

        raw_tools = getattr(loaded_skills_module, "TOOLS", [])
        DYN_TOOLS = project_config.filter_tools(raw_tools, allow_ai_action=ALLOW_ACTION_TOOLS)
        DYN_WINDOW_TITLE = getattr(loaded_skills_module, "WINDOW_TITLE", "None")
        print(f"[engine] adapter loaded: {DYN_WINDOW_TITLE}")
    except Exception as error:
        print(f"[warning] adapter load failed: {error}")


def get_request_state_snapshot() -> dict:
    state: dict = {}
    if loaded_skills_module and hasattr(loaded_skills_module, "_get_game_state_safe"):
        try:
            loaded_state = loaded_skills_module._get_game_state_safe()
            if isinstance(loaded_state, dict):
                state = dict(loaded_state)
        except Exception:
            state = {}
    capture_snapshot = dict(LATEST_RUNTIME_CAPTURE)
    if any(str(capture_snapshot.get(key, "")).strip() for key in ("image_base64", "vision_error", "user_text")):
        state["runtime_capture"] = capture_snapshot
    return state


def update_runtime_capture_state(
    image_base64: str | None = None,
    *,
    vision_error: str = "",
    user_text: str = "",
) -> None:
    global LATEST_RUNTIME_CAPTURE
    LATEST_RUNTIME_CAPTURE = {
        "image_base64": str(image_base64 or "").strip(),
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "vision_error": str(vision_error or "").strip(),
        "user_text": str(user_text or "").strip(),
    }


def get_adapter_dashboard_payload(request_state: dict | None = None) -> dict | None:
    snapshot = request_state if isinstance(request_state, dict) else get_request_state_snapshot()
    if not isinstance(snapshot, dict):
        return None
    dashboard = snapshot.get("dashboard")
    return dashboard if isinstance(dashboard, dict) else None


def get_adapter_library_browser_payload(top_id: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_library_browser_payload"):
        return None

    try:
        payload = loaded_skills_module.get_library_browser_payload(
            top_id=top_id,
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[library-browser] {error}")
        return None

    return payload if isinstance(payload, dict) else None


def get_dynamic_context(user_text: str = "", request_state: dict | None = None) -> str:
    if loaded_skills_module and hasattr(loaded_skills_module, "get_dynamic_context"):
        try:
            return loaded_skills_module.get_dynamic_context(
                save_dir=args.save_dir,
                adapter_dir=args.adapter_dir,
                interaction_mode=args.interaction_mode,
                spoiler_level=args.spoiler_level,
                allow_ai_action=ALLOW_ACTION_TOOLS,
                action_permission=args.action_permission,
                user_text=user_text,
                request_state=request_state,
            )
        except Exception as error:
            return f"[dynamic context error] {error}"
    return ""


def get_adapter_runtime_host_config(user_text: str = "", request_state: dict | None = None) -> dict[str, object]:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_runtime_host_config"):
        return {}

    try:
        config = loaded_skills_module.get_runtime_host_config(
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            user_text=user_text,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[host-config] {error}")
        return {}

    return config if isinstance(config, dict) else {}


def get_runtime_focus_window_title() -> str:
    runtime_config = get_adapter_runtime_host_config()
    focus_title = str(runtime_config.get("focus_window_title", "")).strip()
    if focus_title:
        return focus_title

    title = str(DYN_WINDOW_TITLE or "").strip()
    if not title or title == "None":
        return ""
    return title


def _tool_name(tool: dict) -> str:
    return str(tool.get("function", {}).get("name", "")).strip()


def get_declared_tool_name_set() -> set[str]:
    return set(get_declared_tool_names(DYN_TOOLS))


def _is_declared_adapter_tool(function_name: str) -> bool:
    return str(function_name or "").strip() in get_declared_tool_name_set()


def _clip_log_text(text: str, limit: int = 4000) -> str:
    clean = str(text or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 3, 0)] + "..."


def get_request_tools(user_text: str = "", request_state: dict | None = None) -> list[dict]:
    if not DYN_TOOLS:
        return []

    if loaded_skills_module and hasattr(loaded_skills_module, "get_active_tools"):
        try:
            selected_tools = loaded_skills_module.get_active_tools(
                all_tools=DYN_TOOLS,
                save_dir=args.save_dir,
                adapter_dir=args.adapter_dir,
                interaction_mode=args.interaction_mode,
                spoiler_level=args.spoiler_level,
                allow_ai_action=ALLOW_ACTION_TOOLS,
                action_permission=args.action_permission,
                user_text=user_text,
                request_state=request_state,
            )
            if isinstance(selected_tools, list):
                if selected_tools and isinstance(selected_tools[0], str):
                    selected_names = {str(item).strip() for item in selected_tools if str(item).strip()}
                    return [tool for tool in DYN_TOOLS if _tool_name(tool) in selected_names]
                selected_names = {_tool_name(tool) for tool in selected_tools if isinstance(tool, dict)}
                return [tool for tool in DYN_TOOLS if _tool_name(tool) in selected_names]
        except Exception as error:
            print(f"[tools] active tool selection failed: {error}")

    return list(DYN_TOOLS)


def try_fast_response(user_text: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "try_fast_response"):
        return None

    try:
        result = loaded_skills_module.try_fast_response(
            user_text=user_text,
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            action_permission=args.action_permission,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[fast-path] {error}")
        return None

    if isinstance(result, str):
        reply = result.strip()
        return {"reply": reply, "meta": {}} if reply else None

    if isinstance(result, dict) and str(result.get("reply", "")).strip():
        return {
            "reply": str(result.get("reply", "")).strip(),
            "meta": result.get("meta", {}) if isinstance(result.get("meta"), dict) else {},
        }
    return None


def get_runtime_request_settings(user_text: str = "", request_state: dict | None = None) -> dict[str, object]:
    settings = dict(DEFAULT_REQUEST_SETTINGS)

    if loaded_skills_module and hasattr(loaded_skills_module, "get_request_settings"):
        try:
            adapter_settings = loaded_skills_module.get_request_settings(
                save_dir=args.save_dir,
                adapter_dir=args.adapter_dir,
                interaction_mode=args.interaction_mode,
                spoiler_level=args.spoiler_level,
                allow_ai_action=ALLOW_ACTION_TOOLS,
                action_permission=args.action_permission,
                user_text=user_text,
                request_state=request_state,
            )
        except Exception as error:
            print(f"[request-settings] {error}")
            adapter_settings = None

        if isinstance(adapter_settings, dict):
            for key in (
                "max_context_visible_messages",
                "max_persisted_visible_messages",
                "restored_visible_messages",
            ):
                value = adapter_settings.get(key)
                if isinstance(value, int) and value >= 0:
                    settings[key] = value

            if "include_latest_user_image" in adapter_settings:
                settings["include_latest_user_image"] = bool(adapter_settings.get("include_latest_user_image"))

    if isinstance(args.request_visible_messages, int) and args.request_visible_messages >= 1:
        settings["max_context_visible_messages"] = args.request_visible_messages
    if isinstance(args.persisted_visible_messages, int) and args.persisted_visible_messages >= 1:
        settings["max_persisted_visible_messages"] = args.persisted_visible_messages
    if isinstance(args.restored_visible_messages, int) and args.restored_visible_messages >= 0:
        settings["restored_visible_messages"] = args.restored_visible_messages

    return settings


def get_forced_tool_plan(user_text: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_forced_tool_plan"):
        return None

    try:
        plan = loaded_skills_module.get_forced_tool_plan(
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            user_text=user_text,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[forced-tools] {error}")
        return None

    return plan if isinstance(plan, dict) else None


def _forced_tool_names(forced_tool_plan: dict | None) -> list[str]:
    if not isinstance(forced_tool_plan, dict):
        return []
    names: list[str] = []
    for tool in list(forced_tool_plan.get("tools", []) or []):
        if not isinstance(tool, dict):
            continue
        name = _tool_name(tool)
        if name and name not in names:
            names.append(name)
    return names


def get_shared_scene_snapshot(user_text: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_shared_scene_snapshot"):
        return None

    try:
        snapshot = loaded_skills_module.get_shared_scene_snapshot(
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            user_text=user_text,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[shared-scene] {error}")
        return None

    normalized = coerce_scene_snapshot(snapshot)
    return normalized if isinstance(normalized, dict) and normalized else None


def get_local_prompt_hints(user_text: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_local_prompt_hints"):
        return None

    try:
        hints = loaded_skills_module.get_local_prompt_hints(
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            user_text=user_text,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[local-prompt-hints] {error}")
        return None

    return hints if isinstance(hints, dict) else None


def get_local_scene_prior(user_text: str = "", request_state: dict | None = None) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "get_local_scene_prior"):
        return None

    try:
        prior = loaded_skills_module.get_local_scene_prior(
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            action_permission=args.action_permission,
            user_text=user_text,
            request_state=request_state,
        )
    except Exception as error:
        print(f"[local-scene-prior] {error}")
        return None

    return prior if isinstance(prior, dict) else None


def notify_adapter_user_message(user_text: str) -> None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "on_user_message"):
        return

    try:
        loaded_skills_module.on_user_message(
            user_text=user_text,
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            action_permission=args.action_permission,
            allow_ai_action=ALLOW_ACTION_TOOLS,
        )
    except Exception as error:
        print(f"[adapter] on_user_message failed: {error}")


def notify_adapter_assistant_reply(
    user_text: str,
    assistant_reply: str,
    tool_names: list[str] | None = None,
    *,
    fast_path: bool = False,
) -> None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "on_assistant_reply"):
        return

    try:
        loaded_skills_module.on_assistant_reply(
            user_text=user_text,
            assistant_reply=assistant_reply,
            tool_names=tool_names or [],
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            action_permission=args.action_permission,
            allow_ai_action=ALLOW_ACTION_TOOLS,
            fast_path=fast_path,
        )
    except Exception as error:
        print(f"[adapter] on_assistant_reply failed: {error}")


def postprocess_adapter_assistant_reply(user_text: str, assistant_reply: str) -> str:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "postprocess_assistant_reply"):
        return assistant_reply

    try:
        result = loaded_skills_module.postprocess_assistant_reply(
            user_text=user_text,
            assistant_reply=assistant_reply,
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            action_permission=args.action_permission,
            allow_ai_action=ALLOW_ACTION_TOOLS,
        )
    except Exception as error:
        print(f"[adapter] postprocess_assistant_reply failed: {error}")
        return assistant_reply

    clean_result = str(result or "").strip()
    return clean_result or assistant_reply


def maybe_record_adapter_consistency_case(
    *,
    request_id: str,
    request_state: dict | None,
    user_text: str,
    assistant_reply: str,
    fast_path_meta: dict | None = None,
    selected_tool_names: list[str] | None = None,
    successful_tool_names: list[str] | None = None,
    tool_results: list[dict] | None = None,
    tool_raw_outputs: list[dict] | None = None,
    forced_tool_plan: dict | None = None,
    response_path: str = "",
    tool_execution_mode: str = "",
    second_pass_reason: str = "",
    used_second_pass: bool = False,
    runtime_metrics: dict | None = None,
) -> dict | None:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "maybe_record_consistency_case"):
        return None

    try:
        return loaded_skills_module.maybe_record_consistency_case(
            request_id=request_id,
            request_state=request_state or {},
            user_text=user_text,
            assistant_reply=assistant_reply,
            fast_path_meta=fast_path_meta or {},
            selected_tool_names=selected_tool_names or [],
            successful_tool_names=successful_tool_names or [],
            tool_results=tool_results or [],
            tool_raw_outputs=tool_raw_outputs or [],
            forced_tool_plan=forced_tool_plan,
            response_path=response_path,
            tool_execution_mode=tool_execution_mode,
            second_pass_reason=second_pass_reason,
            used_second_pass=used_second_pass,
            runtime_metrics=runtime_metrics or {},
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
            action_permission=args.action_permission,
            allow_ai_action=ALLOW_ACTION_TOOLS,
        )
    except Exception as error:
        print(f"[adapter] maybe_record_consistency_case failed: {error}")
        return {"recorded": False, "error": str(error)}


def build_request_scene_meta(request_state: dict | None) -> dict[str, object]:
    state = request_state if isinstance(request_state, dict) else {}
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    alive_enemies = [
        enemy for enemy in enemies if isinstance(enemy, dict) and enemy.get("is_alive", True)
    ]
    return {
        "screen": str(state.get("screen", "UNKNOWN")).upper(),
        "floor": run.get("floor"),
        "hp": run.get("current_hp"),
        "max_hp": run.get("max_hp"),
        "gold": run.get("gold"),
        "deck_size": len(run.get("deck", [])) if isinstance(run.get("deck"), list) else None,
        "relic_count": len(run.get("relics", [])) if isinstance(run.get("relics"), list) else None,
        "alive_enemy_count": len(alive_enemies),
        "available_actions": list(state.get("available_actions", []) or [])[:8],
    }


SCENE_DISPLAY_NAMES = {
    "UNKNOWN": "未识别",
    "COMBAT": "战斗",
    "MAP": "地图",
    "REWARD": "奖励选牌",
    "CARD_SELECTION": "卡牌选择",
    "SHOP": "商店",
    "EVENT": "事件",
    "REST": "火堆",
    "GAME_OVER": "结算",
}


def _clip_runtime_text(text: str, limit: int = 120) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 3, 0)].rstrip() + "..."


def _format_runtime_name_list(items, limit: int = 4) -> str:
    clean_items = []
    for item in list(items or []):
        text = str(item or "").strip()
        if text and text not in clean_items:
            clean_items.append(text)
    if not clean_items:
        return ""
    shown = clean_items[:limit]
    suffix = "..." if len(clean_items) > limit else ""
    return ", ".join(shown) + suffix


def _extract_tool_debug_payloads(tool_raw_outputs: list[dict] | None) -> list[dict]:
    payloads: list[dict] = []
    for item in list(tool_raw_outputs or []):
        if not isinstance(item, dict):
            continue
        tool_name = str(item.get("name", "")).strip()
        result = item.get("result")
        if not isinstance(result, dict):
            continue

        summary = result.get("debug_summary")
        if not isinstance(summary, dict):
            local_result = result.get("local_result")
            if isinstance(local_result, dict):
                nested_summary = local_result.get("debug_summary")
                if isinstance(nested_summary, dict):
                    summary = nested_summary
        if not isinstance(summary, dict):
            continue

        compact = dict(summary)
        if tool_name and not str(compact.get("tool_name", "")).strip():
            compact["tool_name"] = tool_name
        payloads.append(compact)
    return payloads[:3]


def _compact_debug_summary(summary: dict | None) -> dict | None:
    if not isinstance(summary, dict):
        return None

    compact: dict[str, object] = {}
    for key in ("tool_name", "decision_kind", "recommended", "final_score", "confidence", "top_gap", "reason", "mode"):
        value = summary.get(key)
        if value not in (None, "", [], {}):
            compact[key] = value
    for key in ("top_options", "score_axes", "rerank_process"):
        value = summary.get(key)
        if isinstance(value, list) and value:
            compact[key] = value[:4]
    return compact or None


def _collect_runtime_debug_summaries(metrics: dict | None, fast_meta: dict | None) -> list[dict]:
    runtime_metrics = metrics if isinstance(metrics, dict) else {}
    fast_path_meta = fast_meta if isinstance(fast_meta, dict) else {}
    collected: list[dict] = []

    fast_summary = _compact_debug_summary(fast_path_meta.get("debug_summary"))
    if fast_summary:
        fast_summary.setdefault("source_kind", "fast_path")
        collected.append(fast_summary)

    local_scene_prior = runtime_metrics.get("local_scene_prior")
    if isinstance(local_scene_prior, dict):
        prior_summary = _compact_debug_summary(local_scene_prior.get("debug_summary"))
        if prior_summary:
            prior_summary.setdefault("source_kind", "local_prior")
            collected.append(prior_summary)

    local_prompt_hints = runtime_metrics.get("local_prompt_hints")
    if isinstance(local_prompt_hints, dict):
        hint_summary = _compact_debug_summary(local_prompt_hints.get("debug_summary"))
        if hint_summary:
            hint_summary.setdefault("source_kind", "prompt_hint")
            collected.append(hint_summary)

    for item in list(runtime_metrics.get("tool_debug_payloads", []) or []):
        summary = _compact_debug_summary(item)
        if not summary:
            continue
        summary.setdefault("source_kind", "tool")
        collected.append(summary)

    deduped: list[dict] = []
    seen = set()
    for item in collected:
        key = (
            str(item.get("decision_kind", "")).strip(),
            str(item.get("recommended", "")).strip(),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped[:3]


def _format_runtime_debug_value(value) -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):.2f}"
    text = str(value or "").strip()
    return text


def _render_runtime_debug_summary(summary: dict) -> list[str]:
    decision_kind = str(summary.get("decision_kind", "")).strip()
    tool_name = str(summary.get("tool_name", "")).strip()
    source_kind = str(summary.get("source_kind", "")).strip()
    title_map = {
        "card_pick": "选牌评分",
        "route_planning": "路线评分",
        "card_remove": "删牌评分",
        "card_upgrade": "升级评分",
    }
    title = title_map.get(decision_kind, "本地评分")
    if tool_name:
        title = f"{title} [{tool_name}]"
    elif source_kind == "fast_path":
        title = f"{title} [fast path]"
    elif source_kind == "local_prior":
        title = f"{title} [local prior]"
    elif source_kind == "prompt_hint":
        title = f"{title} [local hint]"

    lines = [title]

    recommended = str(summary.get("recommended", "")).strip()
    score = _format_runtime_debug_value(summary.get("final_score"))
    confidence = _format_runtime_debug_value(summary.get("confidence"))
    top_gap = _format_runtime_debug_value(summary.get("top_gap"))
    summary_parts = []
    if recommended:
        summary_parts.append(f"结论 {recommended}")
    if score:
        summary_parts.append(f"最终分 {score}")
    if confidence:
        summary_parts.append(f"置信 {confidence}")
    if top_gap:
        summary_parts.append(f"gap {top_gap}")
    if summary_parts:
        lines.append("  " + " | ".join(summary_parts))

    top_options = summary.get("top_options")
    if isinstance(top_options, list) and top_options:
        ranked = []
        for item in top_options[:4]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            item_score = _format_runtime_debug_value(item.get("score"))
            if not label:
                continue
            ranked.append(f"{label}({item_score})" if item_score else label)
        if ranked:
            lines.append("  重排序: " + " > ".join(ranked))

    score_axes = summary.get("score_axes")
    if isinstance(score_axes, list) and score_axes:
        axis_parts = []
        for item in score_axes[:4]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            value = str(item.get("value", "")).strip()
            if label and value:
                axis_parts.append(f"{label}={value}")
        if axis_parts:
            lines.append("  主轴: " + " | ".join(axis_parts))

    rerank_process = summary.get("rerank_process")
    if isinstance(rerank_process, list) and rerank_process:
        factors = []
        for item in rerank_process[:4]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            value = item.get("value")
            if not label or not isinstance(value, (int, float)):
                continue
            factors.append(f"{label} {value:+.2f}")
        if factors:
            lines.append("  主要过程: " + " | ".join(factors))

    reason = str(summary.get("reason", "")).strip()
    if reason:
        lines.append("  理由: " + _clip_runtime_text(reason, 120))

    return lines


def _extract_runtime_scene_details(scene_meta: dict[str, object], request_state: dict | None) -> list[str]:
    details: list[str] = []
    state = request_state if isinstance(request_state, dict) else {}
    screen = str(scene_meta.get("screen", "UNKNOWN")).upper()

    floor = scene_meta.get("floor")
    hp = scene_meta.get("hp")
    max_hp = scene_meta.get("max_hp")
    gold = scene_meta.get("gold")
    if isinstance(floor, int):
        details.append(f"层 {floor}")
    if isinstance(hp, int) and isinstance(max_hp, int):
        details.append(f"HP {hp}/{max_hp}")
    if isinstance(gold, int):
        details.append(f"金 {gold}")

    if screen == "COMBAT":
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
        alive_enemies = [
            enemy
            for enemy in (combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else [])
            if isinstance(enemy, dict) and enemy.get("is_alive", True)
        ]
        energy = player.get("energy")
        if isinstance(energy, int):
            details.append(f"能量 {energy}")
        if isinstance(hand, list) and hand:
            details.append(f"手牌 {len(hand)}")
        if alive_enemies:
            details.append(f"敌人 {len(alive_enemies)}")
    elif screen == "MAP":
        map_state = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
        nodes = map_state.get("available_nodes", []) if isinstance(map_state.get("available_nodes"), list) else []
        if nodes:
            details.append(f"可选点 {len(nodes)}")
    elif screen == "REWARD":
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        options = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
        if options:
            details.append(f"候选牌 {len(options)}")
    elif screen == "CARD_SELECTION":
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
        prompt = str(selection.get("prompt", "")).strip()
        if cards:
            details.append(f"候选 {len(cards)}")
        if prompt:
            details.append(_clip_runtime_text(prompt, 22))
    elif screen == "SHOP":
        shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
        cards = shop.get("cards", []) if isinstance(shop.get("cards"), list) else []
        relics = shop.get("relics", []) if isinstance(shop.get("relics"), list) else []
        potions = shop.get("potions", []) if isinstance(shop.get("potions"), list) else []
        if cards:
            details.append(f"牌 {len(cards)}")
        if relics:
            details.append(f"遗物 {len(relics)}")
        if potions:
            details.append(f"药水 {len(potions)}")
    elif screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        title = str(event.get("title", "")).strip()
        options = event.get("options", []) if isinstance(event.get("options"), list) else []
        if title:
            details.append(_clip_runtime_text(title, 24))
        if options:
            details.append(f"选项 {len(options)}")

    return details[:5]


def _build_scene_display_text(scene_meta: dict[str, object], request_state: dict | None) -> str:
    screen = str(scene_meta.get("screen", "UNKNOWN")).upper()
    scene_name = SCENE_DISPLAY_NAMES.get(screen, screen or "未识别")
    details = _extract_runtime_scene_details(scene_meta, request_state)
    if not details:
        return scene_name
    return f"{scene_name} | {' / '.join(details)}"


def _build_adapter_scene_override(user_text: str = "") -> dict[str, str]:
    if not loaded_skills_module or not hasattr(loaded_skills_module, "infer_scene_state"):
        return {}

    try:
        inferred = loaded_skills_module.infer_scene_state(
            user_text=user_text,
            save_dir=args.save_dir,
            adapter_dir=args.adapter_dir,
            interaction_mode=args.interaction_mode,
            spoiler_level=args.spoiler_level,
        )
    except Exception:
        return {}

    if not isinstance(inferred, dict):
        return {}

    scene_guess = str(inferred.get("scene_guess", "")).strip()
    need_type = str(inferred.get("player_need_type", "")).strip()
    urgency = str(inferred.get("urgency", "")).strip()
    scene_tags = inferred.get("scene_tags", []) if isinstance(inferred.get("scene_tags"), list) else []

    detail_parts = []
    if need_type:
        detail_parts.append(need_type)
    if urgency:
        detail_parts.append(urgency)
    if scene_tags:
        detail_parts.append(_format_runtime_name_list(scene_tags, limit=3))

    payload: dict[str, str] = {}
    if scene_guess:
        payload["scene_text"] = scene_guess if not detail_parts else f"{scene_guess} | {' / '.join(detail_parts)}"
    if scene_guess or detail_parts:
        evidence_label = "场景推断"
        if scene_guess:
            evidence_label += f" {scene_guess}"
        payload["evidence_text"] = evidence_label
    return payload


def _build_evidence_display_text(
    *,
    scene_meta: dict[str, object],
    runtime_metrics: dict | None,
    fast_path_meta: dict | None,
    selected_tool_names: list[str] | None,
    successful_tool_names: list[str] | None,
    image_attached: bool,
    enable_session_summary: bool,
) -> str:
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}
    evidence: list[str] = []

    if image_attached:
        evidence.append("截图")
    screen = str(scene_meta.get("screen", "UNKNOWN")).upper()
    if screen and screen != "UNKNOWN":
        evidence.append(f"状态 {screen}")

    if metrics.get("fast_path"):
        source = str(fast_meta.get("source", "local_rules")).strip() or "local_rules"
        confidence = fast_meta.get("confidence")
        if isinstance(confidence, (int, float)):
            evidence.append(f"本地快判 {source} {float(confidence):.2f}")
        else:
            evidence.append(f"本地快判 {source}")
    elif isinstance(metrics.get("local_scene_prior"), dict) and isinstance(
        metrics.get("local_scene_prior", {}).get("reply_lock"),
        dict,
    ):
        prior_lock = metrics.get("local_scene_prior", {}).get("reply_lock", {})
        prior_label = str(prior_lock.get("recommended_label", "")).strip()
        prior_confidence = metrics.get("local_scene_prior", {}).get("confidence")
        if prior_label and isinstance(prior_confidence, (int, float)):
            evidence.append(f"本地先验 {prior_label} {float(prior_confidence):.2f}")
        elif prior_label:
            evidence.append(f"本地先验 {prior_label}")
    elif isinstance(metrics.get("local_prompt_hints"), dict) and isinstance(
        metrics.get("local_prompt_hints", {}).get("reply_lock"),
        dict,
    ):
        hint_lock = metrics.get("local_prompt_hints", {}).get("reply_lock", {})
        hint_label = str(hint_lock.get("recommended_label", "")).strip()
        hint_confidence = hint_lock.get("confidence")
        if hint_label and isinstance(hint_confidence, (int, float)):
            evidence.append(f"本地提示 {hint_label} {float(hint_confidence):.2f}")
        elif hint_label:
            evidence.append(f"本地提示 {hint_label}")

    successful_text = _format_runtime_name_list(successful_tool_names)
    if successful_text:
        evidence.append(f"工具 {successful_text}")
    else:
        selected_text = _format_runtime_name_list(selected_tool_names)
        if selected_text:
            evidence.append(f"候选工具 {selected_text}")

    response_path = str(metrics.get("response_path", "")).strip()
    if response_path == "tool_direct_reply":
        evidence.append("直接采用工具结果")
    elif response_path.startswith("second_pass_after_"):
        evidence.append("工具后整合回复")
    elif response_path == "single_model_reply":
        evidence.append("模型直答")

    if metrics.get("used_second_pass"):
        evidence.append("二次整理")
    if enable_session_summary:
        evidence.append("会话总结")

    return "；".join(evidence[:5]) if evidence else "本轮暂无明确依据展示"


def _build_confidence_display(
    *,
    scene_meta: dict[str, object],
    runtime_metrics: dict | None,
    fast_path_meta: dict | None,
    selected_tool_names: list[str] | None,
    successful_tool_names: list[str] | None,
    image_attached: bool,
    vision_enabled: bool,
    vision_error: str,
) -> dict[str, object]:
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}
    score = 0.58
    reasons: list[str] = []

    confidence = fast_meta.get("confidence")
    if isinstance(confidence, (int, float)):
        score = float(confidence)
        if score < 0.78:
            reasons.append(f"本地快判置信度仅 {score:.2f}")

    if image_attached:
        score += 0.08
    elif vision_enabled:
        score -= 0.14
        if vision_error:
            reasons.append(f"本轮未附图：{_clip_runtime_text(vision_error, 24)}")
        else:
            reasons.append("本轮未附图")

    screen = str(scene_meta.get("screen", "UNKNOWN")).upper()
    if screen and screen != "UNKNOWN":
        score += 0.08
    else:
        score -= 0.12
        reasons.append("当前场景未识别")

    successful_count = len([item for item in list(successful_tool_names or []) if str(item).strip()])
    selected_count = len([item for item in list(selected_tool_names or []) if str(item).strip()])
    if successful_count:
        score += 0.1
    elif selected_count:
        score -= 0.03
    else:
        score -= 0.05

    tool_results = metrics.get("tool_results", []) if isinstance(metrics.get("tool_results"), list) else []
    if any(str(item.get("status", "")).strip() in {"error", "missing", "argument_error"} for item in tool_results if isinstance(item, dict)):
        score -= 0.1
        reasons.append("工具执行不完整")

    if not metrics.get("fast_path") and not successful_count and metrics.get("response_path") == "single_model_reply":
        reasons.append("本轮主要依赖模型直答")

    score = max(0.0, min(score, 0.99))
    if score >= 0.85:
        level = "high"
        text = f"高 ({score:.2f})"
    elif score >= 0.67:
        level = "medium"
        if reasons:
            text = f"中 ({score:.2f}) | " + "；".join(reasons[:2])
        else:
            text = f"中 ({score:.2f})"
    else:
        level = "low"
        if reasons:
            text = f"低 ({score:.2f}) | " + "；".join(reasons[:3])
        else:
            text = f"低 ({score:.2f}) | 当前信号偏弱"

    return {"level": level, "score": round(score, 2), "text": text}


def _build_local_confidence_display(
    *,
    runtime_metrics: dict | None,
    fast_path_meta: dict | None,
) -> dict[str, object]:
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}

    fast_confidence = fast_meta.get("confidence")
    fast_source = str(fast_meta.get("source", "local_rules")).strip() or "local_rules"
    fast_type = str(fast_meta.get("decision_type", "")).strip()
    if isinstance(fast_confidence, (int, float)):
        score = max(0.0, min(float(fast_confidence), 0.99))
        if score >= 0.9:
            level = "high"
            level_text = "高"
        elif score >= 0.75:
            level = "medium"
            level_text = "中"
        else:
            level = "low"
            level_text = "低"
        details = [part for part in [fast_type, fast_source] if part]
        text = f"{level_text} ({score:.2f})"
        if details:
            text += " | " + "；".join(details[:2])
        return {
            "level": level,
            "score": round(score, 2),
            "text": text,
            "source_kind": "fast_path",
        }
    if metrics.get("fast_path") and (fast_type or fast_source):
        details = [part for part in [fast_type, fast_source] if part]
        text = "已触发"
        if details:
            text += " | " + "；".join(details[:2])
        return {
            "level": "medium",
            "score": None,
            "text": text,
            "source_kind": "fast_path",
        }

    local_scene_prior = metrics.get("local_scene_prior", {}) if isinstance(metrics.get("local_scene_prior"), dict) else {}
    prior_reply_lock = local_scene_prior.get("reply_lock") if isinstance(local_scene_prior.get("reply_lock"), dict) else {}
    prior_label = str(prior_reply_lock.get("recommended_label", "")).strip()
    prior_decision_kind = str(prior_reply_lock.get("decision_kind", "")).strip()
    prior_confidence = local_scene_prior.get("confidence")
    prior_has_score = isinstance(prior_confidence, (int, float))
    if prior_label or prior_has_score:
        if prior_has_score:
            score = max(0.0, min(float(prior_confidence or 0.0), 0.99))
            if score >= 0.85:
                level = "high"
                level_text = "高"
            elif score >= 0.7:
                level = "medium"
                level_text = "中"
            else:
                level = "low"
                level_text = "低"
            text = f"{level_text} ({score:.2f})"
        else:
            score = None
            level = "medium"
            text = "已生成"
        details = []
        if prior_label:
            details.append(f"先验 {prior_label}")
        if prior_decision_kind:
            details.append(prior_decision_kind)
        if details:
            text += " | " + "；".join(details[:2])
        return {
            "level": level,
            "score": round(score, 2) if isinstance(score, (int, float)) else None,
            "text": text,
            "source_kind": "local_prior",
        }

    local_prompt_hints = metrics.get("local_prompt_hints", {}) if isinstance(metrics.get("local_prompt_hints"), dict) else {}
    reply_lock = local_prompt_hints.get("reply_lock") if isinstance(local_prompt_hints.get("reply_lock"), dict) else {}
    label = str(reply_lock.get("recommended_label", "")).strip()
    decision_kind = str(reply_lock.get("decision_kind", "")).strip()
    confidence = reply_lock.get("confidence")
    has_score = isinstance(confidence, (int, float))
    if label or has_score:
        if has_score:
            score = max(0.0, min(float(confidence or 0.0), 0.99))
            if score >= 0.85:
                level = "high"
                level_text = "高"
            elif score >= 0.7:
                level = "medium"
                level_text = "中"
            else:
                level = "low"
                level_text = "低"
            text = f"{level_text} ({score:.2f})"
        else:
            score = None
            level = "medium"
            text = "已生成"
        details = []
        if label:
            details.append(f"推荐 {label}")
        if decision_kind:
            details.append(decision_kind)
        if details:
            text += " | " + "；".join(details[:2])
        return {
            "level": level,
            "score": round(score, 2) if isinstance(score, (int, float)) else None,
            "text": text,
            "source_kind": "prompt_hint",
        }

    return {
        "level": "none",
        "score": None,
        "text": "未触发",
        "source_kind": "none",
    }


def build_runtime_panel_payload(
    *,
    user_text: str = "",
    request_state: dict | None = None,
    runtime_metrics: dict | None = None,
    fast_path_meta: dict | None = None,
    selected_tool_names: list[str] | None = None,
    successful_tool_names: list[str] | None = None,
    image_attached: bool = False,
    vision_enabled: bool = False,
    vision_error: str = "",
    enable_session_summary: bool = False,
) -> dict[str, object]:
    scene_meta = build_request_scene_meta(request_state)
    response_confidence = _build_confidence_display(
        scene_meta=scene_meta,
        runtime_metrics=runtime_metrics,
        fast_path_meta=fast_path_meta,
        selected_tool_names=selected_tool_names,
        successful_tool_names=successful_tool_names,
        image_attached=image_attached,
        vision_enabled=vision_enabled,
        vision_error=vision_error,
    )
    local_confidence = _build_local_confidence_display(
        runtime_metrics=runtime_metrics,
        fast_path_meta=fast_path_meta,
    )

    if not vision_enabled:
        image_text = "未启用视觉"
    elif image_attached:
        image_text = "本轮已附图"
    elif vision_error:
        image_text = f"本轮未附图 | {_clip_runtime_text(vision_error, 42)}"
    else:
        image_text = "本轮未附图"

    scene_text = _build_scene_display_text(scene_meta, request_state)
    evidence_text = _build_evidence_display_text(
        scene_meta=scene_meta,
        runtime_metrics=runtime_metrics,
        fast_path_meta=fast_path_meta,
        selected_tool_names=selected_tool_names,
        successful_tool_names=successful_tool_names,
        image_attached=image_attached,
        enable_session_summary=enable_session_summary,
    )
    if str(scene_meta.get("screen", "UNKNOWN")).upper() == "UNKNOWN":
        override = _build_adapter_scene_override(user_text=user_text)
        if override.get("scene_text"):
            scene_text = str(override.get("scene_text"))
        if override.get("evidence_text"):
            evidence_text = f"{override.get('evidence_text')}；{evidence_text}" if evidence_text else str(override.get("evidence_text"))

    return {
        "image_text": image_text,
        "scene_text": scene_text,
        "evidence_text": evidence_text,
        "response_confidence_text": str(response_confidence.get("text", "")).strip(),
        "response_confidence_level": str(response_confidence.get("level", "medium")).strip() or "medium",
        "local_confidence_text": str(local_confidence.get("text", "")).strip(),
        "local_confidence_level": str(local_confidence.get("level", "none")).strip() or "none",
        "confidence_text": str(response_confidence.get("text", "")).strip(),
        "confidence_level": str(response_confidence.get("level", "medium")).strip() or "medium",
    }


def build_runtime_debug_text(
    *,
    panel_payload: dict[str, object] | None = None,
    runtime_metrics: dict | None = None,
    fast_path_meta: dict | None = None,
    selected_tool_names: list[str] | None = None,
    successful_tool_names: list[str] | None = None,
) -> str:
    panel = panel_payload if isinstance(panel_payload, dict) else {}
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}

    adapter_name = DYN_WINDOW_TITLE if str(DYN_WINDOW_TITLE or "").strip() and DYN_WINDOW_TITLE != "None" else "通用运行时"
    adapter_path = str(getattr(loaded_skills_module, "__file__", "") or args.adapter_dir or "").strip()
    selected_text = _format_runtime_name_list(selected_tool_names, limit=8) or "无"
    success_text = _format_runtime_name_list(successful_tool_names, limit=8) or "无"
    declared_tool_text = _format_runtime_name_list([_tool_name(tool) for tool in DYN_TOOLS], limit=8) or "无"

    lines = [
        f"Skill/Adapter: {adapter_name}",
        f"Adapter Path: {adapter_path or '未加载'}",
        f"Declared Tools: {declared_tool_text}",
        f"Selected Tools: {selected_text}",
        f"Successful Tools: {success_text}",
    ]

    tool_calls = metrics.get("tool_calls", []) if isinstance(metrics.get("tool_calls"), list) else []
    if tool_calls:
        lines.append(f"Tool Calls: {_format_runtime_name_list(tool_calls, limit=8)}")

    response_path = str(metrics.get("response_path", "")).strip()
    tool_mode = str(metrics.get("tool_execution_mode", "")).strip()
    second_pass = bool(metrics.get("used_second_pass"))
    lines.extend(
        [
            f"Response Path: {response_path or 'pending'}",
            f"Execution Mode: {tool_mode or 'none'} | Second Pass: {'yes' if second_pass else 'no'}",
        ]
    )

    if fast_meta:
        source = str(fast_meta.get("source", "")).strip()
        decision_type = str(fast_meta.get("decision_type", "")).strip()
        confidence = fast_meta.get("confidence")
        fast_parts = []
        if source:
            fast_parts.append(f"source={source}")
        if decision_type:
            fast_parts.append(f"type={decision_type}")
        if isinstance(confidence, (int, float)):
            fast_parts.append(f"confidence={float(confidence):.2f}")
    if fast_parts:
        lines.append("Fast Path: " + " | ".join(fast_parts))

    local_scene_prior = metrics.get("local_scene_prior", {}) if isinstance(metrics.get("local_scene_prior"), dict) else {}
    local_prior_lock = local_scene_prior.get("reply_lock") if isinstance(local_scene_prior.get("reply_lock"), dict) else {}
    if local_prior_lock:
        prior_label = str(local_prior_lock.get("recommended_label", "")).strip()
        prior_confidence = local_scene_prior.get("confidence")
        prior_action = str(local_scene_prior.get("action_call", "")).strip()
        prior_reason = str(local_prior_lock.get("reason_summary", "")).strip()
        prior_parts = []
        if prior_label:
            prior_parts.append(f"label={prior_label}")
        if isinstance(prior_confidence, (int, float)):
            prior_parts.append(f"confidence={float(prior_confidence):.2f}")
        if prior_action:
            prior_parts.append(f"action={prior_action}")
        if prior_reason:
            prior_parts.append(f"reason={_clip_runtime_text(prior_reason, 90)}")
        if prior_parts:
            lines.append("Local Scene Prior: " + " | ".join(prior_parts))

    local_prompt_hints = metrics.get("local_prompt_hints", {}) if isinstance(metrics.get("local_prompt_hints"), dict) else {}
    local_reply_lock = local_prompt_hints.get("reply_lock") if isinstance(local_prompt_hints.get("reply_lock"), dict) else {}
    if local_reply_lock:
        local_label = str(local_reply_lock.get("recommended_label", "")).strip()
        local_confidence = local_reply_lock.get("confidence")
        local_reason = str(local_reply_lock.get("reason_summary", "")).strip()
        local_parts = []
        if local_label:
            local_parts.append(f"label={local_label}")
        if isinstance(local_confidence, (int, float)):
            local_parts.append(f"confidence={float(local_confidence):.2f}")
        if local_reason:
            local_parts.append(f"reason={_clip_runtime_text(local_reason, 90)}")
        if local_parts:
            lines.append("Local Prompt Hint: " + " | ".join(local_parts))

    lines.extend(
        [
            "",
            f"附图: {panel.get('image_text', '')}",
            f"场景: {panel.get('scene_text', '')}",
            f"依据: {panel.get('evidence_text', '')}",
            f"回答依据强度: {panel.get('response_confidence_text', panel.get('confidence_text', ''))}",
            f"本地快判置信: {panel.get('local_confidence_text', '未触发')}",
        ]
    )

    error_text = str(metrics.get("error", "")).strip()
    if error_text:
        lines.extend(["", "Error:", _clip_runtime_text(error_text, 300)])

    return "\n".join(line for line in lines if str(line).strip())


def build_runtime_debug_text_v2(
    *,
    panel_payload: dict[str, object] | None = None,
    runtime_metrics: dict | None = None,
    fast_path_meta: dict | None = None,
    selected_tool_names: list[str] | None = None,
    successful_tool_names: list[str] | None = None,
) -> str:
    panel = panel_payload if isinstance(panel_payload, dict) else {}
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}

    adapter_name = DYN_WINDOW_TITLE if str(DYN_WINDOW_TITLE or "").strip() and DYN_WINDOW_TITLE != "None" else "通用运行时"
    adapter_path = str(getattr(loaded_skills_module, "__file__", "") or args.adapter_dir or "").strip()
    response_path = str(metrics.get("response_path", "")).strip()
    tool_mode = str(metrics.get("tool_execution_mode", "")).strip()
    second_pass = bool(metrics.get("used_second_pass"))
    first_model_api = str(metrics.get("first_model_api", "")).strip()
    second_model_api = str(metrics.get("second_model_api", "")).strip()
    first_model_ms = metrics.get("first_model_ms")
    second_model_ms = metrics.get("second_model_ms")

    exposed_tools = selected_tool_names if isinstance(selected_tool_names, list) else metrics.get("selected_tool_names", [])
    if not isinstance(exposed_tools, list):
        exposed_tools = []
    if metrics.get("fast_path"):
        exposed_tools = []

    executed_tools = metrics.get("tool_calls", []) if isinstance(metrics.get("tool_calls"), list) else []
    if not isinstance(executed_tools, list):
        executed_tools = []
    ai_called_tools = executed_tools if tool_mode == "llm_tool_calls" else []
    if not isinstance(ai_called_tools, list):
        ai_called_tools = []
    success_tools = successful_tool_names if isinstance(successful_tool_names, list) else metrics.get("successful_tool_names", [])
    if not isinstance(success_tools, list):
        success_tools = []

    local_reply_lock = metrics.get("local_prompt_hints", {}) if isinstance(metrics.get("local_prompt_hints"), dict) else {}
    local_reply_lock = local_reply_lock.get("reply_lock") if isinstance(local_reply_lock.get("reply_lock"), dict) else {}
    local_scene_prior = metrics.get("local_scene_prior", {}) if isinstance(metrics.get("local_scene_prior"), dict) else {}
    local_prior_lock = local_scene_prior.get("reply_lock") if isinstance(local_scene_prior.get("reply_lock"), dict) else {}

    local_active = bool(metrics.get("fast_path")) or response_path.startswith("fast_path") or bool(fast_meta)
    local_hint_only = (not local_active) and bool(local_reply_lock)
    local_prior_only = (not local_active) and (not local_hint_only) and bool(local_prior_lock)

    if response_path.startswith("fast_path"):
        origin_title = "本地快判主导"
        origin_detail = "命中 adapter 本地快判，本轮正文优先来自本地规则。"
        ai_status = "BYPASSED（本轮正文未走模型）"
    elif tool_mode == "forced_tool_plan" and response_path == "tool_direct_reply":
        origin_title = "适配器工具主导"
        origin_detail = "工具由 adapter 直接执行并返回，不是模型主动发起。"
        ai_status = "BYPASSED（直接采用工具结果）"
    elif tool_mode == "llm_tool_calls":
        origin_title = "模型工具调用主导"
        origin_detail = "模型先调用工具，再由模型整理最终回复。"
        ai_status = "ACTIVE（模型主动调用工具）"
    elif response_path == "second_pass_after_forced_tools":
        origin_title = "工具先行 + 模型整合"
        origin_detail = "工具先执行，模型负责读取结果并生成正文。"
        ai_status = "ACTIVE（工具后模型整合）"
    elif response_path == "single_model_reply":
        origin_title = "模型直答主导"
        origin_detail = "本轮未触发本地接管，正文主要来自模型。"
        ai_status = "ACTIVE（模型直接回复）"
    elif response_path == "unresolved":
        origin_title = "等待请求"
        origin_detail = "当前还没有可分析的一轮有效请求。"
        ai_status = "PENDING（等待请求）"
    else:
        origin_title = "混合链路"
        origin_detail = "本地规则、工具和模型共同参与。"
        ai_status = "ACTIVE（混合链路）"

    if local_active:
        local_status = "ACTIVE（本地快判已接管）"
    elif local_hint_only:
        local_status = "HINT_ONLY（仅本地提示，不直接接管正文）"
    elif local_prior_only:
        local_status = "PRIOR_ONLY（先验提供给模型，不直接接管正文）"
    else:
        local_status = "IDLE（本轮未命中本地快判）"

    shared_scene_snapshot = metrics.get("shared_scene_snapshot", {}) if isinstance(metrics.get("shared_scene_snapshot"), dict) else {}
    shared_scene_summary = build_scene_snapshot_summary(shared_scene_snapshot)
    shared_prior_contract = build_local_decision_summary(local_scene_prior, source_kind="scene_prior")
    shared_hint_contract = build_local_decision_summary(metrics.get("local_prompt_hints", {}), source_kind="prompt_hint")

    local_parts: list[str] = []
    fast_source = str(fast_meta.get("source", "")).strip()
    fast_type = str(fast_meta.get("decision_type", "")).strip()
    fast_action = str(fast_meta.get("action_name", "")).strip()
    fast_label = str(fast_meta.get("label", "")).strip() or str(fast_meta.get("recommended_label", "")).strip()
    fast_confidence = fast_meta.get("confidence")
    if fast_source:
        local_parts.append(f"来源: {fast_source}")
    if fast_type:
        local_parts.append(f"类型: {fast_type}")
    if fast_action:
        local_parts.append(f"动作: {fast_action}")
    if fast_label:
        local_parts.append(f"标签: {fast_label}")
    if isinstance(fast_confidence, (int, float)):
        local_parts.append(f"置信度: {float(fast_confidence):.2f}")

    hint_parts: list[str] = []
    hint_label = str(local_reply_lock.get("recommended_label", "")).strip()
    hint_reason = str(local_reply_lock.get("reason_summary", "")).strip()
    hint_confidence = local_reply_lock.get("confidence")
    if hint_label:
        hint_parts.append(f"提示建议: {hint_label}")
    if isinstance(hint_confidence, (int, float)):
        hint_parts.append(f"提示置信度: {float(hint_confidence):.2f}")
    if hint_reason:
        hint_parts.append(f"提示原因: {_clip_runtime_text(hint_reason, 110)}")

    prior_parts: list[str] = []
    prior_label = str(local_prior_lock.get("recommended_label", "")).strip()
    prior_reason = str(local_prior_lock.get("reason_summary", "")).strip()
    prior_confidence = local_scene_prior.get("confidence")
    prior_action = str(local_scene_prior.get("action_call", "")).strip()
    prior_threshold = local_scene_prior.get("prompt_hint_threshold")
    if prior_label:
        prior_parts.append(f"先验建议: {prior_label}")
    if isinstance(prior_confidence, (int, float)):
        prior_parts.append(f"先验置信度: {float(prior_confidence):.2f}")
    if isinstance(prior_threshold, (int, float)):
        prior_parts.append(f"提示阈值: {float(prior_threshold):.2f}")
    if prior_action:
        prior_parts.append(f"建议动作: {prior_action}")
    if prior_reason:
        prior_parts.append(f"先验原因: {_clip_runtime_text(prior_reason, 110)}")

    lines = [
        "【总览】",
        f"主导来源: {origin_title}",
        f"判定说明: {origin_detail}",
        f"适配器: {adapter_name}",
        f"适配器路径: {adapter_path or '未加载'}",
        f"响应路径: {response_path or 'pending'}",
        f"执行模式: {tool_mode or 'none'} | 二次整理: {'yes' if second_pass else 'no'}",
        f"运行配置: interaction_mode={args.interaction_mode} | spoiler_level={args.spoiler_level} | action_permission={args.action_permission}",
        f"视觉状态: {'enabled' if args.enable_vision else 'disabled'} | {panel.get('image_text', '未启用视觉')}",
        "",
        "【本地快判】",
        f"状态: {local_status}",
        f"本地快判强度: {panel.get('local_confidence_text', '未触发')}",
    ]
    if shared_scene_summary:
        lines.append("共享场景契约: " + shared_scene_summary)
    if shared_prior_contract:
        lines.append("共享先验契约: " + shared_prior_contract)
    if shared_hint_contract:
        lines.append("共享提示契约: " + shared_hint_contract)
    if local_parts:
        lines.extend(local_parts)
    if prior_parts:
        lines.extend(prior_parts)
    if hint_parts:
        lines.extend(hint_parts)
    if not local_parts and not prior_parts and not hint_parts:
        lines.append("说明: 本轮没有可展示的本地快判细节。")

    lines.extend(
        [
            "",
            "【模型与工具】",
            f"状态: {ai_status}",
            f"回答依据强度: {panel.get('response_confidence_text', panel.get('confidence_text', ''))}",
            f"对外暴露工具: {_format_runtime_name_list(exposed_tools, limit=8) or '无'}",
            f"模型主动调用工具: {_format_runtime_name_list(ai_called_tools, limit=8) or '无'}",
            f"实际执行工具: {_format_runtime_name_list(executed_tools, limit=8) or '无'}",
            f"执行成功工具: {_format_runtime_name_list(success_tools, limit=8) or '无'}",
        ]
    )
    if first_model_api or second_model_api:
        api_parts = []
        if first_model_api:
            api_parts.append(f"首轮 API: {first_model_api}")
        if second_model_api:
            api_parts.append(f"二轮 API: {second_model_api}")
        lines.append(" | ".join(api_parts))
    if isinstance(first_model_ms, (int, float)) or isinstance(second_model_ms, (int, float)):
        timing_parts = []
        if isinstance(first_model_ms, (int, float)) and float(first_model_ms) > 0:
            timing_parts.append(f"首轮模型耗时: {float(first_model_ms):.1f}ms")
        if isinstance(second_model_ms, (int, float)) and float(second_model_ms) > 0:
            timing_parts.append(f"二轮模型耗时: {float(second_model_ms):.1f}ms")
        if timing_parts:
            lines.append(" | ".join(timing_parts))

    lines.extend(
        [
            "",
            "【场景与证据】",
            f"附图: {panel.get('image_text', '')}",
            f"场景: {panel.get('scene_text', '')}",
            f"证据: {panel.get('evidence_text', '')}",
            "说明: “本地快判”是 adapter 本地规则链路；“模型与工具”是 LLM 与工具链路。",
        ]
    )
    debug_summaries = _collect_runtime_debug_summaries(metrics, fast_meta)
    if debug_summaries:
        lines.extend(["", "【评分与重排序】"])
        for summary in debug_summaries:
            lines.extend(_render_runtime_debug_summary(summary))
            lines.append("")
    error_text = str(metrics.get("error", "")).strip()
    if error_text:
        lines.extend(["【错误】", _clip_runtime_text(error_text, 300)])
    return "\n".join(line for line in lines if str(line).strip())

    panel = panel_payload if isinstance(panel_payload, dict) else {}
    metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    fast_meta = fast_path_meta if isinstance(fast_path_meta, dict) else {}

    adapter_name = DYN_WINDOW_TITLE if str(DYN_WINDOW_TITLE or "").strip() and DYN_WINDOW_TITLE != "None" else "通用运行时"
    adapter_path = str(getattr(loaded_skills_module, "__file__", "") or args.adapter_dir or "").strip()
    response_path = str(metrics.get("response_path", "")).strip()
    tool_mode = str(metrics.get("tool_execution_mode", "")).strip()
    second_pass = bool(metrics.get("used_second_pass"))
    first_model_api = str(metrics.get("first_model_api", "")).strip()
    second_model_api = str(metrics.get("second_model_api", "")).strip()
    first_model_ms = metrics.get("first_model_ms")
    second_model_ms = metrics.get("second_model_ms")

    exposed_tools = selected_tool_names if isinstance(selected_tool_names, list) else metrics.get("selected_tool_names", [])
    if not isinstance(exposed_tools, list):
        exposed_tools = []
    if metrics.get("fast_path"):
        exposed_tools = []

    executed_tools = metrics.get("tool_calls", []) if isinstance(metrics.get("tool_calls"), list) else []
    ai_called_tools = executed_tools if tool_mode == "llm_tool_calls" else []
    if not isinstance(ai_called_tools, list):
        ai_called_tools = []
    if not isinstance(executed_tools, list):
        executed_tools = []

    success_tools = successful_tool_names if isinstance(successful_tool_names, list) else metrics.get("successful_tool_names", [])
    if not isinstance(success_tools, list):
        success_tools = []

    local_reply_lock = metrics.get("local_prompt_hints", {}) if isinstance(metrics.get("local_prompt_hints"), dict) else {}
    local_reply_lock = (
        local_reply_lock.get("reply_lock")
        if isinstance(local_reply_lock.get("reply_lock"), dict)
        else {}
    )
    local_scene_prior = metrics.get("local_scene_prior", {}) if isinstance(metrics.get("local_scene_prior"), dict) else {}
    local_prior_lock = (
        local_scene_prior.get("reply_lock")
        if isinstance(local_scene_prior.get("reply_lock"), dict)
        else {}
    )

    local_active = bool(metrics.get("fast_path")) or response_path.startswith("fast_path") or bool(fast_meta)
    local_hint_only = (not local_active) and bool(local_reply_lock)
    local_prior_only = (not local_active) and (not local_hint_only) and bool(local_prior_lock)
    if response_path.startswith("fast_path"):
        origin_title = "本地快判主导"
        origin_detail = "命中适配器本地快判，本轮正文主要来自本地规则，不依赖 AI 模型生成。"
        ai_status = "BYPASSED（本轮正文未走 AI 模型）"
    elif tool_mode == "forced_tool_plan" and response_path == "tool_direct_reply":
        origin_title = "适配器工具主导"
        origin_detail = "工具由适配器直接执行并返回结果，不是 AI 主动发起工具调用。"
        ai_status = "BYPASSED（直接采用工具结果）"
    elif tool_mode == "llm_tool_calls":
        origin_title = "AI 工具调用主导"
        origin_detail = "AI 首轮主动调用工具，再经过第二轮整理生成最终回复。"
        ai_status = "ACTIVE（AI 主动调用工具）"
    elif response_path == "second_pass_after_forced_tools":
        origin_title = "适配器工具 + AI 整合"
        origin_detail = "工具先由适配器执行，AI 负责读取工具结果并整理成正文。"
        ai_status = "ACTIVE（工具后由 AI 二次整合）"
    elif response_path == "single_model_reply":
        origin_title = "AI 直答主导"
        origin_detail = "本轮没有快判接管，正文主要来自 AI 模型直答。"
        ai_status = "ACTIVE（AI 直接回复）"
    elif response_path == "unresolved":
        origin_title = "等待请求"
        origin_detail = "当前还没有完成一轮有效请求，调试信息处于待刷新状态。"
        ai_status = "PENDING（等待请求）"
    else:
        origin_title = "混合链路"
        origin_detail = "本地规则、工具和 AI 可能共同参与了这轮处理，请结合下方两块信息一起看。"
        ai_status = "ACTIVE（混合链路）"

    if local_active:
        local_status = "ACTIVE（本地快判已接管）"
    elif local_hint_only:
        local_status = "HINT_ONLY（只有本地提示锁，没有直接接管正文）"
    elif local_prior_only:
        local_status = "PRIOR_ONLY（本地结果已暴露给 AI，但未直接接管正文）"
    else:
        local_status = "IDLE（本轮未命中本地快判）"

    shared_scene_snapshot = metrics.get("shared_scene_snapshot", {}) if isinstance(metrics.get("shared_scene_snapshot"), dict) else {}
    shared_scene_summary = build_scene_snapshot_summary(shared_scene_snapshot)
    shared_prior_contract = build_local_decision_summary(local_scene_prior, source_kind="scene_prior")
    shared_hint_contract = build_local_decision_summary(
        metrics.get("local_prompt_hints", {}),
        source_kind="prompt_hint",
    )

    local_parts: list[str] = []
    fast_source = str(fast_meta.get("source", "")).strip()
    fast_type = str(fast_meta.get("decision_type", "")).strip()
    fast_action = str(fast_meta.get("action_name", "")).strip()
    fast_label = str(fast_meta.get("label", "")).strip() or str(fast_meta.get("recommended_label", "")).strip()
    fast_confidence = fast_meta.get("confidence")
    if fast_source:
        local_parts.append(f"来源: {fast_source}")
    if fast_type:
        local_parts.append(f"类型: {fast_type}")
    if fast_action:
        local_parts.append(f"动作: {fast_action}")
    if fast_label:
        local_parts.append(f"标签: {fast_label}")
    if isinstance(fast_confidence, (int, float)):
        local_parts.append(f"置信度: {float(fast_confidence):.2f}")

    hint_parts: list[str] = []
    hint_label = str(local_reply_lock.get("recommended_label", "")).strip()
    hint_reason = str(local_reply_lock.get("reason_summary", "")).strip()
    hint_confidence = local_reply_lock.get("confidence")
    if hint_label:
        hint_parts.append(f"推荐: {hint_label}")
    if isinstance(hint_confidence, (int, float)):
        hint_parts.append(f"提示锁置信: {float(hint_confidence):.2f}")
    if hint_reason:
        hint_parts.append(f"提示原因: {_clip_runtime_text(hint_reason, 110)}")

    prior_parts: list[str] = []
    prior_label = str(local_prior_lock.get("recommended_label", "")).strip()
    prior_reason = str(local_prior_lock.get("reason_summary", "")).strip()
    prior_confidence = local_scene_prior.get("confidence")
    prior_action = str(local_scene_prior.get("action_call", "")).strip()
    prior_threshold = local_scene_prior.get("prompt_hint_threshold")
    if prior_label:
        prior_parts.append(f"先验推荐: {prior_label}")
    if isinstance(prior_confidence, (int, float)):
        prior_parts.append(f"先验置信: {float(prior_confidence):.2f}")
    if isinstance(prior_threshold, (int, float)):
        prior_parts.append(f"提示阈值: {float(prior_threshold):.2f}")
    if prior_action:
        prior_parts.append(f"建议动作: {prior_action}")
    if prior_reason:
        prior_parts.append(f"先验原因: {_clip_runtime_text(prior_reason, 110)}")

    lines = [
        "【链路总览】",
        f"主导来源: {origin_title}",
        f"判定说明: {origin_detail}",
        f"适配器: {adapter_name}",
        f"适配器路径: {adapter_path or '未加载'}",
        f"响应路径: {response_path or 'pending'}",
        f"执行模式: {tool_mode or 'none'} | 二次整理: {'yes' if second_pass else 'no'}",
        "",
        "【本地快判 / Local】",
        f"状态: {local_status}",
        f"本地快判强度: {panel.get('local_confidence_text', '未触发')}",
    ]
    lines.insert(
        7,
        f"Runtime Config: interaction_mode={args.interaction_mode} | spoiler_level={args.spoiler_level} | action_permission={args.action_permission}",
    )
    lines.insert(
        8,
        f"Vision: {'enabled' if args.enable_vision else 'disabled'} | State: {panel.get('image_text', '未启用视觉')}",
    )

    if shared_scene_summary:
        lines.append("Shared Scene Contract: " + shared_scene_summary)
    if shared_prior_contract:
        lines.append("Shared Prior Contract: " + shared_prior_contract)
    if shared_hint_contract:
        lines.append("Shared Prompt Contract: " + shared_hint_contract)

    if local_parts:
        lines.extend(local_parts)
    if prior_parts:
        lines.extend(prior_parts)
    if hint_parts:
        lines.extend(hint_parts)
    if not local_parts and not prior_parts and not hint_parts:
        lines.append("说明: 本轮没有可展示的本地快判细节。")

    lines.extend(
        [
            "",
            "【AI / 模型 / Tools】",
            f"状态: {ai_status}",
            f"回答依据强度: {panel.get('response_confidence_text', panel.get('confidence_text', ''))}",
            f"对外暴露工具: {_format_runtime_name_list(exposed_tools, limit=8) or '无'}",
            f"LLM 主动调用工具: {_format_runtime_name_list(ai_called_tools, limit=8) or '无'}",
            f"实际执行工具: {_format_runtime_name_list(executed_tools, limit=8) or '无'}",
            f"执行成功工具: {_format_runtime_name_list(success_tools, limit=8) or '无'}",
        ]
    )

    if first_model_api or second_model_api:
        api_parts = []
        if first_model_api:
            api_parts.append(f"首轮 API: {first_model_api}")
        if second_model_api:
            api_parts.append(f"二轮 API: {second_model_api}")
        lines.append(" | ".join(api_parts))

    if isinstance(first_model_ms, (int, float)) or isinstance(second_model_ms, (int, float)):
        timing_parts = []
        if isinstance(first_model_ms, (int, float)) and float(first_model_ms) > 0:
            timing_parts.append(f"首轮模型耗时: {float(first_model_ms):.1f}ms")
        if isinstance(second_model_ms, (int, float)) and float(second_model_ms) > 0:
            timing_parts.append(f"二轮模型耗时: {float(second_model_ms):.1f}ms")
        if timing_parts:
            lines.append(" | ".join(timing_parts))

    lines.extend(
        [
            "",
            "【场景与证据】",
            f"附图: {panel.get('image_text', '')}",
            f"场景: {panel.get('scene_text', '')}",
            f"依据: {panel.get('evidence_text', '')}",
            "区分提示: “本地快判”表示 adapter 本地规则或快判链路；“AI / 模型”只表示 LLM 相关链路。",
        ]
    )

    debug_summaries = _collect_runtime_debug_summaries(metrics, fast_meta)
    if debug_summaries:
        lines.extend(["", "【评分与重排序】"])
        for summary in debug_summaries:
            lines.extend(_render_runtime_debug_summary(summary))
            lines.append("")

    error_text = str(metrics.get("error", "")).strip()
    if error_text:
        lines.extend(["【错误】", _clip_runtime_text(error_text, 300)])

    return "\n".join(line for line in lines if str(line).strip())


def _classify_debug_line_tag(line: str) -> str | None:
    stripped = str(line or "").strip()
    if not stripped:
        return None
    if stripped.startswith("【总览】") or stripped.startswith("【场景与证据】") or stripped.startswith("【评分与重排序】") or stripped.startswith("【错误】"):
        return "debug_heading"
    if stripped.startswith("【本地快判】"):
        return "debug_local_heading"
    if stripped.startswith("【模型与工具】"):
        return "debug_ai_heading"
    if stripped.startswith("主导来源: 本地快判"):
        return "debug_local_highlight"
    if stripped.startswith("主导来源: AI") or stripped.startswith("主导来源: 模型"):
        return "debug_ai_highlight"
    if stripped.startswith("主导来源: 适配器工具") or stripped.startswith("主导来源: 工具先行 + 模型整合"):
        return "debug_tool_highlight"
    if stripped.startswith("状态: ACTIVE（本地快判"):
        return "debug_local_highlight"
    if stripped.startswith("状态: ACTIVE（模型") or stripped.startswith("状态: ACTIVE（混合链路"):
        return "debug_ai_highlight"
    if stripped.startswith("状态: BYPASSED") or stripped.startswith("状态: IDLE") or stripped.startswith("状态: HINT_ONLY") or stripped.startswith("状态: PENDING"):
        return "debug_muted"
    if stripped.startswith("说明:"):
        return "debug_hint"
    if stripped.startswith("【链路总览】") or stripped.startswith("【场景与证据】") or stripped.startswith("【评分与重排序】") or stripped.startswith("【错误】"):
        return "debug_heading"
    if stripped.startswith("【本地快判"):
        return "debug_local_heading"
    if stripped.startswith("【AI / 模型"):
        return "debug_ai_heading"
    if stripped.startswith("主导来源: 本地快判"):
        return "debug_local_highlight"
    if stripped.startswith("主导来源: AI"):
        return "debug_ai_highlight"
    if stripped.startswith("主导来源: 适配器工具"):
        return "debug_tool_highlight"
    if stripped.startswith("主导来源: 适配器工具 + AI"):
        return "debug_tool_highlight"
    if stripped.startswith("状态: ACTIVE（本地快判"):
        return "debug_local_highlight"
    if stripped.startswith("状态: ACTIVE（AI"):
        return "debug_ai_highlight"
    if stripped.startswith("状态: BYPASSED") or stripped.startswith("状态: IDLE") or stripped.startswith("状态: HINT_ONLY") or stripped.startswith("状态: PENDING"):
        return "debug_muted"
    if stripped.startswith("区分提示:"):
        return "debug_hint"
    return None


def load_session_summary() -> dict | None:
    if not args.enable_session_summary or not os.path.exists(SESSION_SUMMARY_FILE):
        return None

    try:
        with open(SESSION_SUMMARY_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def get_role_card() -> str:
    role_card = str(getattr(args, "role_card", "") or args.prompt).strip()
    return role_card or DEFAULT_ROLE_CARD


def format_session_summary(summary: dict | None) -> str:
    if not summary:
        return ""

    lines = []
    latest_goal = str(summary.get("latest_player_goal", "")).strip()
    if latest_goal:
        lines.append(f"Player goal: {latest_goal}")

    recent_player_messages = [str(item).strip() for item in summary.get("recent_player_messages", []) if str(item).strip()]
    recent_assistant_messages = [
        str(item).strip()
        for item in summary.get("recent_assistant_messages", [])
        if str(item).strip() and not _should_skip_assistant_history(item)
    ]
    if recent_player_messages:
        lines.append("Recent player notes: " + " | ".join(recent_player_messages[-2:]))
    if recent_assistant_messages:
        lines.append("Recent companion notes: " + " | ".join(recent_assistant_messages[-2:]))

    return "\n".join(lines)


def build_system_prompt(user_text: str = "", request_state: dict | None = None) -> str:
    context = get_dynamic_context(user_text=user_text, request_state=request_state)
    shared_scene_snapshot = get_shared_scene_snapshot(user_text=user_text, request_state=request_state)
    role_card = get_role_card()
    runtime_host_config = get_adapter_runtime_host_config(user_text=user_text, request_state=request_state)
    rules = [
        "You are embedded in a game companion runtime.",
        "Base your advice on current context first.",
        "If a tool exists for a specific game fact, prefer the tool over guessing.",
        "Never invent visible game facts such as costs, damage, statuses, or legal actions.",
        "For a concrete gameplay choice, lead with the card name, option name or board position and a short visible justification summary.",
        "Do not reveal hidden chain-of-thought.",
        "Treat the role card as persona and tone only. Runtime rules and game facts always win.",
    ]
    if args.action_permission == "analysis_only":
        rules.append("In analysis-only mode, avoid command names, indexes, and parameter formats unless the player explicitly asks.")
    else:
        rules.append("Do not answer with raw parameters only when the player asks for a recommendation.")
        rules.append("Only include exact parameters when the player explicitly asks for them or needs them to operate.")

    mode_rules = {
        "companion": "Be warm, immersive and emotionally supportive.",
        "advisor": "Be concise and useful. Give practical guidance without too much flavor text.",
        "coach": "Be structured. Explain recommendation, reason and next step clearly.",
        "autopilot": "Be direct and operational, but treat this as an experimental mode rather than a complete autonomous agent.",
    }
    spoiler_rules = {
        "none": "Avoid spoilers. Use gentle nudges and questions instead of direct answers.",
        "hint": "Give light hints only. Avoid explicit solutions unless the player clearly asks for them.",
        "normal": "You may explain goals and reasoning, but avoid unnecessary late-game reveals.",
        "explicit": "Direct answers and step-by-step solutions are allowed.",
    }
    adapter_spoiler_rules = runtime_host_config.get("spoiler_rules")
    if isinstance(adapter_spoiler_rules, dict):
        for key, value in adapter_spoiler_rules.items():
            if key in spoiler_rules and str(value).strip():
                spoiler_rules[key] = str(value).strip()
    action_rules = {
        "analysis_only": "Do not attempt actions. Analyze visible choices in plain player language and avoid command names, indexes, or parameter formats.",
        "suggest_only": "Do not use action tools. Suggest names, options or positions in plain text first; only add exact commands and arguments when the player explicitly asks.",
        "auto_action": "This is an experimental execution permission. Only use action tools when confidence is high, the action is low-risk, and the tool path is clearly available.",
    }

    rules.append(f"Interaction mode: {args.interaction_mode}. {mode_rules[args.interaction_mode]}")
    rules.append(f"Spoiler level: {args.spoiler_level}. {spoiler_rules[args.spoiler_level]}")
    rules.append(f"Action permission: {args.action_permission}. {action_rules[args.action_permission]}")
    extra_system_rules = runtime_host_config.get("extra_system_rules")
    if isinstance(extra_system_rules, list):
        for item in extra_system_rules:
            text = str(item).strip()
            if text:
                rules.append(text)

    previous_summary = format_session_summary(load_session_summary())
    sections = [
        "Runtime rules:\n" + "\n".join(f"- {rule}" for rule in rules),
        f"Role card:\n{role_card}",
    ]
    if context:
        sections.append(f"Game context:\n{context}")
    shared_scene_prompt = build_scene_snapshot_prompt(shared_scene_snapshot)
    if shared_scene_prompt:
        sections.append(shared_scene_prompt)
    if previous_summary:
        sections.append(f"Previous session summary:\n{previous_summary}")
    return "\n\n".join(sections)


def extract_text_content(message: dict) -> str:
    content = message.get("content", "")
    text = _coerce_message_content(content)
    if text:
        return text
    if isinstance(content, list):
        return "[image message]"
    return str(content)


def load_recent_memory(limit: int | None = None) -> list[dict]:
    if limit is None:
        limit = int(get_runtime_request_settings().get("restored_visible_messages", RESTORED_VISIBLE_MESSAGES))
    if limit <= 0 or not os.path.exists(MEMORY_FILE):
        return []

    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as file:
            history = json.load(file)
    except Exception:
        return []

    if not isinstance(history, list):
        return []

    recent_messages = []
    for message in history:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        content = extract_text_content(message)
        if role == "assistant" and _should_skip_assistant_history(content):
            continue
        recent_messages.append({"role": role, "content": content})
    return recent_messages[-limit:]


def summarize_tool_output(function_name: str, result) -> str:
    if isinstance(result, (dict, list)):
        content = json.dumps(result, ensure_ascii=False)
    else:
        content = str(result)

    content = content.strip()
    if not content:
        content = f"{function_name} completed."
    if len(content) > MAX_TOOL_CONTENT_CHARS:
        content = content[:MAX_TOOL_CONTENT_CHARS].rstrip() + "\n...[tool output truncated]"
    return content


def strip_manual_action_guidance(reply: str) -> str:
    lines = []
    for raw_line in str(reply or "").splitlines():
        line = raw_line.strip()
        if line.startswith("手动操作时："):
            continue
        if line.startswith("操作：手动时"):
            continue
        lines.append(raw_line)
    return "\n".join(lines).strip()


def invoke_adapter_tool(
    function_name: str,
    function_args: dict | None = None,
    *,
    latest_user_text: str = "",
    request_state: dict | None = None,
) -> dict:
    payload = {
        "name": function_name,
        "status": "missing",
        "result": None,
        "error": "",
        "args_preview": _clip_log_text(json.dumps(function_args or {}, ensure_ascii=False), 280),
        "output_preview": "",
        "elapsed_ms": 0.0,
    }

    if not _is_declared_adapter_tool(function_name):
        payload["status"] = "undeclared"
        payload["error"] = f"tool not declared in TOOLS: {function_name}"
        return payload

    if not loaded_skills_module or not hasattr(loaded_skills_module, function_name):
        payload["error"] = f"tool missing: {function_name}"
        return payload

    target = getattr(loaded_skills_module, function_name)
    if not callable(target):
        payload["error"] = f"tool missing: {function_name}"
        return payload
    tool_started_at = time.perf_counter()
    try:
        runtime_function_args = dict(function_args or {})
        runtime_function_args.setdefault("user_text", latest_user_text)
        if not str(runtime_function_args.get("save_dir", "")).strip():
            runtime_function_args["save_dir"] = args.save_dir
        if not str(runtime_function_args.get("adapter_dir", "")).strip():
            runtime_function_args["adapter_dir"] = args.adapter_dir
        if not str(runtime_function_args.get("interaction_mode", "")).strip():
            runtime_function_args["interaction_mode"] = args.interaction_mode
        if not str(runtime_function_args.get("spoiler_level", "")).strip():
            runtime_function_args["spoiler_level"] = args.spoiler_level
        runtime_function_args.setdefault("request_state", request_state)
        result = target(**runtime_function_args)
        payload["status"] = "ok"
        payload["result"] = result
        payload["output_preview"] = _clip_log_text(summarize_tool_output(function_name, result), 280)
    except Exception as error:
        payload["status"] = "error"
        payload["error"] = _clip_log_text(str(error), 280)
    finally:
        payload["elapsed_ms"] = round((time.perf_counter() - tool_started_at) * 1000, 1)

    return payload


def build_second_pass_messages(base_messages: list[dict], tool_outputs: list[dict]) -> list[dict]:
    if not tool_outputs:
        return base_messages

    lock_messages = []
    tool_context_chunks = []
    for item in tool_outputs:
        if not isinstance(item, dict):
            continue
        tool_name = str(item.get("name", "")).strip() or "tool"
        result = item.get("result")
        tool_context = summarize_tool_output(tool_name, result)
        if tool_context:
            tool_context_chunks.append(f"Tool result from {tool_name}:\n{tool_context}")
        if not isinstance(result, dict):
            continue
        reply_lock = result.get("reply_lock")
        if not isinstance(reply_lock, dict):
            continue

        label = str(reply_lock.get("recommended_label", "")).strip()
        reason = str(reply_lock.get("reason_summary", "")).strip()
        confidence = reply_lock.get("confidence")
        decision_kind = str(reply_lock.get("decision_kind", "")).strip() or "local tool"
        continuation = str(reply_lock.get("continuation_summary", "")).strip()
        milestones = str(reply_lock.get("milestone_summary", "")).strip()
        if not label:
            continue

        confidence_text = ""
        if isinstance(confidence, (int, float)):
            confidence_text = f" Confidence={float(confidence):.2f}."
        reason_text = f" Reason summary: {reason}" if reason else ""
        extra_text = ""
        if decision_kind == "route_planning":
            if continuation:
                extra_text += f" Continuation: {continuation}"
            if milestones:
                extra_text += f" Milestones: {milestones}"
            extra_text += " Final reply should directly include the follow-up route and key milestones. Do not ask whether the user wants more route planning."
        lock_messages.append(
            f"{decision_kind} reply lock: final recommendation must remain `{label}`.{confidence_text}"
            f"{reason_text}{extra_text} You may explain the recommendation, but do not replace it with another card, route, or option."
        )

    if not lock_messages:
        if not tool_context_chunks:
            return base_messages
        return list(base_messages) + [{"role": "system", "content": "\n\n".join(tool_context_chunks)}]

    appended_messages = []
    if tool_context_chunks:
        appended_messages.append({"role": "system", "content": "\n\n".join(tool_context_chunks)})
    appended_messages.append({"role": "system", "content": "\n".join(lock_messages)})
    return list(base_messages) + appended_messages


def _should_prefer_responses_api(model_name: str) -> bool:
    clean = str(model_name or "").strip().lower()
    return clean.startswith("gpt-5")


def _convert_chat_tools_to_responses_tools(tools: list[dict] | None) -> list[dict]:
    normalized = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        if str(tool.get("type", "")).strip() != "function":
            continue
        function_data = tool.get("function", {})
        if not isinstance(function_data, dict):
            continue
        function_name = str(function_data.get("name", "")).strip()
        if not function_name:
            continue
        normalized.append(
            {
                "type": "function",
                "name": function_name,
                "description": str(function_data.get("description", "")).strip(),
                "parameters": function_data.get("parameters", {"type": "object", "properties": {}}),
            }
        )
    return normalized


def _convert_chat_message_content_to_responses(content) -> str | list[dict]:
    if isinstance(content, list):
        converted_parts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type", "")).strip()
            if item_type == "text":
                text_value = _coerce_text_fragment(item.get("text"))
                if text_value:
                    converted_parts.append({"type": "input_text", "text": text_value})
            elif item_type == "image_url":
                image_payload = item.get("image_url", {})
                image_url = str(_response_field(image_payload, "url", "")).strip()
                if not image_url:
                    continue
                converted_part = {"type": "input_image", "image_url": image_url}
                detail = str(_response_field(image_payload, "detail", "")).strip()
                if detail:
                    converted_part["detail"] = detail
                converted_parts.append(converted_part)
        if converted_parts:
            return converted_parts
        text_value = _coerce_message_content(content)
        return text_value or ""
    return str(content or "").strip()


def _convert_chat_messages_to_responses_input(messages: list[dict]) -> list[dict]:
    converted = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "")).strip()
        if role not in {"system", "user", "assistant"}:
            continue
        if role == "assistant" and message.get("tool_calls"):
            content_text = extract_text_content(message)
            reasoning_content = str(message.get("reasoning_content", "") or "").strip()
            assistant_payload: dict[str, object] = {"role": role}
            if content_text:
                assistant_payload["content"] = content_text
            if reasoning_content:
                assistant_payload["reasoning_content"] = reasoning_content
            if len(assistant_payload) > 1:
                converted.append(assistant_payload)
            continue

        content = _convert_chat_message_content_to_responses(message.get("content", ""))
        if not content:
            continue
        converted.append({"role": role, "content": content})
    return converted


def _execute_model_request(client: OpenAI, payload: dict) -> tuple[object, str]:
    model_name = str(payload.get("model", "")).strip() or AI_MODEL_NAME
    if _should_prefer_responses_api(model_name):
        responses_payload = {
            "model": model_name,
            "input": _convert_chat_messages_to_responses_input(payload.get("messages", [])),
            "temperature": payload.get("temperature", 0.4),
        }
        response_tools = _convert_chat_tools_to_responses_tools(payload.get("tools", []))
        if response_tools:
            responses_payload["tools"] = response_tools
        if "tool_choice" in payload and payload.get("tool_choice") is not None:
            responses_payload["tool_choice"] = payload.get("tool_choice")
        try:
            return client.responses.create(**responses_payload), "responses"
        except Exception as error:
            print(f"[model] responses.create failed, fallback to chat.completions: {error}")
    return client.chat.completions.create(**payload), "chat_completions"


def _local_prompt_system_messages(local_prompt_hints: dict | None) -> list[dict]:
    hints = local_prompt_hints if isinstance(local_prompt_hints, dict) else {}
    messages = hints.get("system_messages", [])
    if not isinstance(messages, list):
        return []

    normalized = []
    for item in messages:
        text = str(item or "").strip()
        if text:
            normalized.append({"role": "system", "content": text})
    return normalized


def build_session_summary(chat_history: list[dict]) -> dict:
    recent_user_messages = []
    recent_assistant_messages = []

    for message in reversed(chat_history):
        role = message.get("role")
        if role == "user" and len(recent_user_messages) < 2:
            recent_user_messages.append(extract_text_content(message))
        elif role == "assistant" and len(recent_assistant_messages) < 2 and not message.get("tool_calls"):
            content = extract_text_content(message)
            if content and not _should_skip_assistant_history(content):
                recent_assistant_messages.append(content)

        if len(recent_user_messages) >= 2 and len(recent_assistant_messages) >= 2:
            break

    recent_user_messages.reverse()
    recent_assistant_messages.reverse()

    return {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "interaction_mode": args.interaction_mode,
        "spoiler_level": args.spoiler_level,
        "action_permission": args.action_permission,
        "latest_player_goal": recent_user_messages[-1] if recent_user_messages else "",
        "recent_player_messages": recent_user_messages,
        "recent_assistant_messages": recent_assistant_messages,
    }


def build_api_voice_url(template: str, text: str) -> str:
    encoded_text = urllib.parse.quote(text)
    ref_audio_path = urllib.parse.quote(AUDIO_SETTINGS.get("default_ref_audio_path", ""))
    project_dir = urllib.parse.quote(project_config.PROJECT_DIR)

    if "{text}" in template or "{ref_audio_path}" in template or "{project_dir}" in template:
        return template.format(
            text=encoded_text,
            ref_audio_path=ref_audio_path,
            project_dir=project_dir,
        )

    return template.replace("{}", encoded_text)


def format_model_error_message(error: Exception) -> str:
    raw = str(error or "").strip() or type(error).__name__
    lower = raw.lower()

    if "timed out" in lower or "timeout" in lower:
        return (
            f"模型请求超时。请检查 API 地址是否可访问、服务是否在线。"
            f" 当前 base_url={AI_BASE_URL or '<empty>'}，model={AI_MODEL_NAME or '<empty>'}。"
        )
    if "connection" in lower or "connect" in lower:
        return (
            f"模型服务连接失败。请检查 base_url 是否正确。"
            f" 当前 base_url={AI_BASE_URL or '<empty>'}。"
        )
    if "401" in lower or "unauthorized" in lower or "invalid api key" in lower:
        return f"API key 无效或未授权，请检查 {project_config.SETTINGS_FILE} 里的 api_key。"
    if "404" in lower or ("model" in lower and "not found" in lower):
        return f"模型或接口不存在，请检查 model={AI_MODEL_NAME or '<empty>'} 和 base_url 配置。"
    if "blocked" in lower:
        return (
            f"模型请求被服务端拒绝（blocked）。这通常不是 api_key 缺失，而是当前请求内容、"
            f"模型/接口兼容性或服务端风控触发。当前 base_url={AI_BASE_URL or '<empty>'}，"
            f"model={AI_MODEL_NAME or '<empty>'}。"
        )
    if "base_url" in lower:
        return f"API 地址配置异常，请检查 base_url={AI_BASE_URL or '<empty>'}。"
    return f"模型请求失败：{raw}。请检查 api_key、base_url、model 是否匹配。"


def _response_field(value, key: str, default=None):
    if isinstance(value, dict):
        return value.get(key, default)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump(exclude_none=True)
        except TypeError:
            try:
                dumped = model_dump()
            except Exception:
                dumped = None
        except Exception:
            dumped = None
        if isinstance(dumped, dict):
            return dumped.get(key, default)
    return getattr(value, key, default)


def _coerce_text_fragment(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            text = _coerce_text_fragment(item)
            if text:
                parts.append(text)
        return "\n".join(parts)
    if isinstance(value, dict):
        item_type = str(value.get("type", "") or "").strip()
        if item_type in {"text", "output_text"}:
            for candidate in (value.get("text"), value.get("value"), value.get("output_text")):
                text = _coerce_text_fragment(candidate)
                if text:
                    return text
        if item_type == "refusal":
            return _coerce_text_fragment(value.get("refusal")) or _coerce_text_fragment(value.get("text"))
        if item_type == "message":
            return _coerce_message_content(value.get("content"))

        for key in ("text", "value", "output_text"):
            text = _coerce_text_fragment(value.get(key))
            if text:
                return text

        content = value.get("content")
        if content is not None:
            return _coerce_message_content(content)
        return ""

    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump(exclude_none=True)
        except TypeError:
            try:
                dumped = model_dump()
            except Exception:
                dumped = None
        except Exception:
            dumped = None
        if dumped is not None and dumped is not value:
            return _coerce_text_fragment(dumped)

    return str(value).strip()


def _coerce_message_content(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            item_type = str(_response_field(item, "type", "")).strip()
            if item_type == "refusal":
                continue
            text_value = _coerce_text_fragment(item)
            if text_value:
                parts.append(text_value)
        return "\n".join(part for part in parts if part)
    content = _response_field(value, "content", None)
    if content is not None:
        return _coerce_message_content(content)
    for key in ("text", "value", "output_text", "content_parts", "parts"):
        text_value = _coerce_text_fragment(_response_field(value, key, None))
        if text_value:
            return text_value
    return _coerce_text_fragment(value)


def _coerce_refusal_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
                continue
            item_type = str(_response_field(item, "type", "")).strip()
            if item_type == "refusal":
                text_value = _coerce_text_fragment(_response_field(item, "refusal", None))
                if not text_value:
                    text_value = _coerce_text_fragment(_response_field(item, "text", None))
            else:
                text_value = _coerce_text_fragment(_response_field(item, "refusal", None))
            if text_value:
                parts.append(text_value)
        return "\n".join(part for part in parts if part)
    refusal_text = _coerce_text_fragment(_response_field(value, "refusal", None))
    if refusal_text:
        return refusal_text
    content = _response_field(value, "content", None)
    if content is not None:
        return _coerce_refusal_text(content)
    return ""


def _normalize_tool_calls(raw_tool_calls) -> list[dict]:
    normalized = []
    if raw_tool_calls is None:
        return normalized
    if isinstance(raw_tool_calls, dict):
        raw_tool_calls = [raw_tool_calls]
    for index, call in enumerate(list(raw_tool_calls or []), 1):
        item_type = str(_response_field(call, "type", "")).strip()
        if item_type == "function_call":
            function_name = str(_response_field(call, "name", "")).strip()
            if not function_name:
                continue
            normalized.append(
                {
                    "id": str(_response_field(call, "call_id", f"tool_{index}")).strip() or f"tool_{index}",
                    "name": function_name,
                    "arguments": str(_response_field(call, "arguments", "{}") or "{}"),
                }
            )
            continue
        function_data = _response_field(call, "function", {})
        function_name = str(_response_field(function_data, "name", "")).strip()
        if not function_name:
            continue
        normalized.append(
            {
                "id": str(_response_field(call, "id", f"tool_{index}")).strip() or f"tool_{index}",
                "name": function_name,
                "arguments": str(_response_field(function_data, "arguments", "{}") or "{}"),
            }
        )
    return normalized


def _coerce_finish_reason(value) -> str:
    finish_reason = str(_response_field(value, "finish_reason", "") or "").strip()
    if finish_reason:
        return finish_reason

    incomplete_details = _response_field(value, "incomplete_details", None)
    incomplete_reason = str(_response_field(incomplete_details, "reason", "") or "").strip()
    if incomplete_reason:
        return incomplete_reason

    status = str(_response_field(value, "status", "") or "").strip()
    if status == "completed":
        return "stop"
    return ""


def _extract_output_response_fields(response) -> tuple[str, list[dict], str]:
    content_parts = []
    refusal_parts = []
    tool_calls = []

    for item in list(_response_field(response, "output", []) or []):
        item_type = str(_response_field(item, "type", "")).strip()
        if item_type == "message":
            content = _coerce_message_content(_response_field(item, "content", []))
            if content:
                content_parts.append(content)
            refusal = _coerce_refusal_text(_response_field(item, "content", []))
            if refusal:
                refusal_parts.append(refusal)
            continue
        if item_type in {"output_text", "text"}:
            content = _coerce_text_fragment(item)
            if content:
                content_parts.append(content)
            refusal = _coerce_refusal_text(item)
            if refusal:
                refusal_parts.append(refusal)
            continue
        if item_type == "refusal":
            refusal = _coerce_refusal_text(item)
            if refusal:
                refusal_parts.append(refusal)
            continue
        if item_type == "function_call":
            tool_calls.extend(_normalize_tool_calls([item]))
            continue

    return (
        "\n".join(part for part in content_parts if part).strip(),
        tool_calls,
        "\n".join(part for part in refusal_parts if part).strip(),
    )


def _coerce_non_negative_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            return None
    return max(0, number)


def _extract_usage_metrics(response) -> dict[str, int | str]:
    usage = _response_field(response, "usage", None)
    if usage is None:
        return {}

    input_tokens = _coerce_non_negative_int(_response_field(usage, "input_tokens", None))
    output_tokens = _coerce_non_negative_int(_response_field(usage, "output_tokens", None))
    prompt_tokens = _coerce_non_negative_int(_response_field(usage, "prompt_tokens", None))
    completion_tokens = _coerce_non_negative_int(_response_field(usage, "completion_tokens", None))
    total_tokens = _coerce_non_negative_int(_response_field(usage, "total_tokens", None))

    prompt_value = input_tokens if input_tokens is not None else prompt_tokens
    completion_value = output_tokens if output_tokens is not None else completion_tokens
    if total_tokens is None and prompt_value is not None and completion_value is not None:
        total_tokens = prompt_value + completion_value

    output_token_details = _response_field(usage, "output_tokens_details", None)
    if output_token_details is None:
        output_token_details = _response_field(usage, "completion_tokens_details", None)
    input_token_details = _response_field(usage, "input_tokens_details", None)
    reasoning_tokens = _coerce_non_negative_int(_response_field(output_token_details, "reasoning_tokens", None))
    cached_input_tokens = _coerce_non_negative_int(_response_field(input_token_details, "cached_tokens", None))

    usage_source = ""
    if input_tokens is not None or output_tokens is not None:
        usage_source = "responses"
    elif prompt_tokens is not None or completion_tokens is not None:
        usage_source = "chat_completions"

    metrics: dict[str, int | str] = {}
    if prompt_value is not None:
        metrics["prompt_tokens"] = prompt_value
    if completion_value is not None:
        metrics["completion_tokens"] = completion_value
    if total_tokens is not None:
        metrics["total_tokens"] = total_tokens
    if reasoning_tokens is not None:
        metrics["reasoning_tokens"] = reasoning_tokens
    if cached_input_tokens is not None:
        metrics["cached_input_tokens"] = cached_input_tokens
    if metrics and usage_source:
        metrics["usage_source"] = usage_source
    return metrics


def _combine_usage_metrics(*usage_sets: dict[str, int | str] | None) -> dict[str, int | str]:
    numeric_keys = (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "reasoning_tokens",
        "cached_input_tokens",
    )
    combined: dict[str, int | str] = {}
    sources: list[str] = []
    for key in numeric_keys:
        values = [
            int(usage.get(key, 0) or 0)
            for usage in usage_sets
            if isinstance(usage, dict) and key in usage and usage.get(key) not in (None, "")
        ]
        if values:
            combined[key] = sum(values)
    for usage in usage_sets:
        if not isinstance(usage, dict):
            continue
        source = str(usage.get("usage_source", "") or "").strip()
        if source and source not in sources:
            sources.append(source)
    if sources:
        combined["usage_source"] = " + ".join(sources)
    return combined


def _build_usage_metric_bundle(
    first_usage: dict[str, int | str] | None = None,
    second_usage: dict[str, int | str] | None = None,
) -> dict[str, int | str]:
    bundle: dict[str, int | str] = {}
    if isinstance(first_usage, dict) and first_usage:
        for key, value in first_usage.items():
            bundle[f"first_{key}"] = value
    if isinstance(second_usage, dict) and second_usage:
        for key, value in second_usage.items():
            bundle[f"second_{key}"] = value
    bundle.update(_combine_usage_metrics(first_usage, second_usage))
    return bundle


def parse_chat_completion_response(response) -> dict:
    if isinstance(response, str):
        if "<!doctype html>" in response.lower() or "<html" in response.lower():
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        return {"content": response.strip(), "tool_calls": [], "refusal": "", "finish_reason": ""}

    choices = _response_field(response, "choices")
    if isinstance(choices, list) and choices:
        first_choice = choices[0]
        message = _response_field(first_choice, "message")
        finish_reason = str(_response_field(first_choice, "finish_reason", "") or "").strip()
        if isinstance(message, str):
            return {"content": message.strip(), "tool_calls": [], "refusal": "", "finish_reason": finish_reason}
        if message is not None:
            return {
                "content": _coerce_message_content(_response_field(message, "content", "")),
                "tool_calls": _normalize_tool_calls(_response_field(message, "tool_calls", [])),
                "refusal": _coerce_refusal_text(_response_field(message, "refusal", "")),
                "finish_reason": finish_reason,
            }

    content = _coerce_message_content(_response_field(response, "content", ""))
    tool_calls = _normalize_tool_calls(_response_field(response, "tool_calls", []))
    refusal = _coerce_refusal_text(_response_field(response, "refusal", ""))
    finish_reason = str(_response_field(response, "finish_reason", "") or "").strip()
    if content or tool_calls:
        if content and ("<!doctype html>" in content.lower() or "<html" in content.lower()) and not tool_calls:
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        return {"content": content, "tool_calls": tool_calls, "refusal": refusal, "finish_reason": finish_reason}

    return {
        "content": str(response).strip(),
        "tool_calls": [],
        "refusal": refusal,
        "finish_reason": finish_reason,
    }


def _is_placeholder_reply(text: Any) -> bool:
    clean = str(text or "").strip()
    return clean in {"...", "…"}


def _is_placeholder_reply(text: Any) -> bool:
    return str(text or "").strip() == "..."


def parse_chat_completion_response(response) -> dict:
    if isinstance(response, str):
        if "<!doctype html>" in response.lower() or "<html" in response.lower():
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        return {"content": response.strip(), "tool_calls": [], "refusal": "", "finish_reason": ""}

    choices = _response_field(response, "choices")
    if isinstance(choices, list) and choices:
        first_choice = choices[0]
        message = _response_field(first_choice, "message")
        finish_reason = _coerce_finish_reason(first_choice) or _coerce_finish_reason(response)
        if isinstance(message, str):
            return {"content": message.strip(), "tool_calls": [], "refusal": "", "finish_reason": finish_reason}
        if message is not None:
            content = _coerce_message_content(_response_field(message, "content", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "content_parts", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "parts", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "output_text", None))
            tool_calls = _normalize_tool_calls(_response_field(message, "tool_calls", []))
            if not tool_calls:
                tool_calls = _normalize_tool_calls(_response_field(message, "function_call", None))
            refusal = _coerce_refusal_text(_response_field(message, "refusal", ""))
            if not refusal:
                refusal = _coerce_refusal_text(_response_field(message, "content", None))
            return {
                "content": content,
                "tool_calls": tool_calls,
                "refusal": refusal,
                "finish_reason": finish_reason,
            }

    content = _coerce_message_content(_response_field(response, "content", ""))
    if not content:
        content = _coerce_message_content(_response_field(response, "content_parts", None))
    if not content:
        content = _coerce_message_content(_response_field(response, "parts", None))
    if not content:
        content = _coerce_message_content(_response_field(response, "output_text", None))
    tool_calls = _normalize_tool_calls(_response_field(response, "tool_calls", []))
    if not tool_calls:
        tool_calls = _normalize_tool_calls(_response_field(response, "function_call", None))
    refusal = _coerce_refusal_text(_response_field(response, "refusal", ""))
    output_content, output_tool_calls, output_refusal = _extract_output_response_fields(response)
    if output_content and not content:
        content = output_content
    if output_tool_calls and not tool_calls:
        tool_calls = output_tool_calls
    if output_refusal and not refusal:
        refusal = output_refusal
    finish_reason = _coerce_finish_reason(response)
    if content or tool_calls:
        if content and ("<!doctype html>" in content.lower() or "<html" in content.lower()) and not tool_calls:
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        return {"content": content, "tool_calls": tool_calls, "refusal": refusal, "finish_reason": finish_reason}

    return {
        "content": str(response).strip(),
        "tool_calls": [],
        "refusal": refusal,
        "finish_reason": finish_reason,
    }


def _is_placeholder_reply(text: Any) -> bool:
    clean = str(text or "").strip()
    return clean in {"...", "…"}


def _is_runtime_failure_reply(text) -> bool:
    clean = str(text or "").strip()
    if not clean:
        return False
    failure_prefixes = (
        "模型直答未返回正文",
        "工具后续回答未返回正文",
        "强制工具后续回答未返回正文",
        "模型请求超时",
        "模型服务连接失败",
        "API key 无效或未授权",
        "模型或接口不存在",
        "API 地址配置异常",
        "模型请求失败",
    )
    return clean.startswith(failure_prefixes)


def _should_skip_assistant_history(text) -> bool:
    return _is_placeholder_reply(text) or _is_runtime_failure_reply(text)


def _resolve_model_reply(parsed_response: dict, *, stage: str) -> tuple[str, bool]:
    content = str(parsed_response.get("content", "") or "").strip()
    if content and not _is_placeholder_reply(content):
        return content, False

    refusal = str(parsed_response.get("refusal", "") or "").strip()
    finish_reason = str(parsed_response.get("finish_reason", "") or "").strip()
    stage_label = {
        "single_pass": "模型直答",
        "tool_second_pass": "工具后续回答",
        "forced_tool_second_pass": "强制工具后续回答",
    }.get(stage, "模型回答")

    if refusal:
        reply = f"{stage_label}未返回正文，服务端给出了拒答信息：{_clip_log_text(refusal, 160)}"
    elif finish_reason == "content_filter":
        reply = f"{stage_label}未返回正文，结果疑似被内容过滤拦截。请换一种表述重试。"
    elif finish_reason:
        reply = f"{stage_label}未返回正文（finish_reason={finish_reason}）。请重试一次。"
    else:
        reply = f"{stage_label}未返回正文。请重试一次。"
    return reply, True


def _should_retry_empty_visible_reply(parsed_response: dict, empty_reply: bool) -> bool:
    if not empty_reply:
        return False
    if not isinstance(parsed_response, dict):
        return False
    if parsed_response.get("tool_calls"):
        return False
    if str(parsed_response.get("refusal", "") or "").strip():
        return False
    if str(parsed_response.get("content", "") or "").strip():
        return False
    return True


def _build_empty_reply_retry_messages(messages: list[dict], *, stage: str) -> list[dict]:
    base_instruction = (
        "The previous attempt returned no visible assistant text. "
        "You must answer now with a normal user-facing plain text reply. "
        "Do not leave the reply blank. "
        "If the available information is inconclusive, say that clearly and give the next best step."
    )
    stage_instruction = {
        "tool_second_pass": (
            "Use the tool results already provided in the conversation. "
            "Do not ask for another tool call."
        ),
        "forced_tool_second_pass": (
            "Use the forced-tool results already provided in the conversation. "
            "Do not ask for another tool call."
        ),
    }.get(stage, "")
    instruction = " ".join(part for part in (base_instruction, stage_instruction) if part).strip()
    return list(messages) + [{"role": "system", "content": instruction}]


def _retry_empty_reply_once(
    client: OpenAI,
    payload: dict,
    *,
    stage: str,
) -> tuple[dict, str, bool, float, str, dict[str, int | str]]:
    retry_payload = dict(payload)
    retry_payload["messages"] = _build_empty_reply_retry_messages(payload.get("messages", []), stage=stage)
    retry_started_at = time.perf_counter()
    retry_response_raw, retry_model_api = _execute_model_request(client, retry_payload)
    retry_response = parse_chat_completion_response(retry_response_raw)
    retry_model_ms = round((time.perf_counter() - retry_started_at) * 1000, 1)
    retry_reply, retry_empty_reply = _resolve_model_reply(retry_response, stage=stage)
    retry_usage_metrics = _extract_usage_metrics(retry_response_raw)
    return retry_response, retry_reply, retry_empty_reply, retry_model_ms, retry_model_api, retry_usage_metrics


def _looks_like_serialized_response_dump(text: Any) -> bool:
    clean = str(text or "").strip()
    if not clean.startswith("Response("):
        return False

    markers = (
        "Response(id='resp_",
        "object='response'",
        "output=",
        "usage=ResponseUsage(",
        "parallel_tool_calls=",
    )
    return sum(marker in clean for marker in markers) >= 2


def _is_placeholder_reply(text: Any) -> bool:
    return str(text or "").strip() == "..."


def _should_skip_assistant_history(text) -> bool:
    return (
        _is_placeholder_reply(text)
        or _is_runtime_failure_reply(text)
        or _looks_like_serialized_response_dump(text)
    )


def parse_chat_completion_response(response) -> dict:
    if isinstance(response, str):
        if "<!doctype html>" in response.lower() or "<html" in response.lower():
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        return {
            "content": response.strip(),
            "tool_calls": [],
            "refusal": "",
            "finish_reason": "",
            "reasoning_content": "",
        }

    choices = _response_field(response, "choices")
    if isinstance(choices, list) and choices:
        first_choice = choices[0]
        message = _response_field(first_choice, "message")
        finish_reason = _coerce_finish_reason(first_choice) or _coerce_finish_reason(response)
        if isinstance(message, str):
            return {
                "content": message.strip(),
                "tool_calls": [],
                "refusal": "",
                "finish_reason": finish_reason,
                "reasoning_content": "",
            }
        if message is not None:
            content = _coerce_message_content(_response_field(message, "content", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "content_parts", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "parts", None))
            if not content:
                content = _coerce_message_content(_response_field(message, "output_text", None))
            tool_calls = _normalize_tool_calls(_response_field(message, "tool_calls", []))
            if not tool_calls:
                tool_calls = _normalize_tool_calls(_response_field(message, "function_call", None))
            refusal = _coerce_refusal_text(_response_field(message, "refusal", ""))
            if not refusal:
                refusal = _coerce_refusal_text(_response_field(message, "content", None))
            reasoning_content = _coerce_message_content(_response_field(message, "reasoning_content", None))
            if not reasoning_content:
                reasoning_content = _coerce_message_content(_response_field(message, "reasoning", None))
            return {
                "content": content,
                "tool_calls": tool_calls,
                "refusal": refusal,
                "finish_reason": finish_reason,
                "reasoning_content": reasoning_content,
            }

    content = _coerce_message_content(_response_field(response, "content", ""))
    if not content:
        content = _coerce_message_content(_response_field(response, "content_parts", None))
    if not content:
        content = _coerce_message_content(_response_field(response, "parts", None))
    if not content:
        content = _coerce_message_content(_response_field(response, "output_text", None))
    tool_calls = _normalize_tool_calls(_response_field(response, "tool_calls", []))
    if not tool_calls:
        tool_calls = _normalize_tool_calls(_response_field(response, "function_call", None))
    refusal = _coerce_refusal_text(_response_field(response, "refusal", ""))
    output_content, output_tool_calls, output_refusal = _extract_output_response_fields(response)
    if output_content and not content:
        content = output_content
    if output_tool_calls and not tool_calls:
        tool_calls = output_tool_calls
    if output_refusal and not refusal:
        refusal = output_refusal
    finish_reason = _coerce_finish_reason(response)
    if content or tool_calls:
        if content and ("<!doctype html>" in content.lower() or "<html" in content.lower()) and not tool_calls:
            raise RuntimeError("API returned HTML instead of a model response. Check whether base_url points to the API endpoint.")
        reasoning_content = _coerce_message_content(_response_field(response, "reasoning_content", None))
        if not reasoning_content:
            reasoning_content = _coerce_message_content(_response_field(response, "reasoning", None))
        return {
            "content": content,
            "tool_calls": tool_calls,
            "refusal": refusal,
            "finish_reason": finish_reason,
            "reasoning_content": reasoning_content,
        }

    return {
        "content": "",
        "tool_calls": [],
        "refusal": refusal,
        "finish_reason": finish_reason,
        "reasoning_content": _coerce_message_content(_response_field(response, "reasoning_content", None)),
    }


class CompanionGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Nexus AI 对话窗")
        self.root.geometry("360x560")
        self.root.minsize(360, 560)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.9)
        self.root.configure(bg="#1A1A1A")
        self.adapter_dashboard_payload = get_adapter_dashboard_payload()
        self.has_adapter_dashboard = isinstance(self.adapter_dashboard_payload, dict)
        window_title = DYN_WINDOW_TITLE if str(DYN_WINDOW_TITLE or "").strip() and DYN_WINDOW_TITLE != "None" else "Nexus AI"
        self.window_title = window_title
        self.root.title(window_title)
        if self.has_adapter_dashboard:
            self.root.geometry("620x860")
            self.root.minsize(540, 800)
            self.root.attributes("-alpha", 0.97)
            self.root.configure(bg="#10131A")

        self.client = (
            OpenAI(
                api_key=AI_API_KEY,
                base_url=AI_BASE_URL,
                timeout=AI_REQUEST_TIMEOUT_SECONDS,
                max_retries=1,
            )
            if AI_API_KEY
            else None
        )
        self.chat_history: list[dict] = []
        self.sub_processes: list[subprocess.Popen] = []
        self.last_vision_error = ""
        self.last_vision_attached = False
        self.runtime_panel_vars = {
            "image": tk.StringVar(value="未启用视觉" if not args.enable_vision else "等待本轮附图"),
            "scene": tk.StringVar(value="等待当前场景判断"),
            "evidence": tk.StringVar(value="等待本轮请求"),
            "response_confidence": tk.StringVar(value="等待本轮请求"),
            "local_confidence": tk.StringVar(value="等待本轮请求"),
        }
        self.runtime_response_confidence_value = None
        self.runtime_local_confidence_value = None
        self.debug_window: tk.Toplevel | None = None
        self.debug_text_widget: tk.Text | None = None
        self.debug_window_visible = True
        self.debug_status_var = tk.StringVar(value="Waiting for dashboard")
        self.debug_visualize_button: tk.Button | None = None
        self.debug_last_dashboard_path = ""
        self.latest_panel_payload: dict[str, object] = {}
        self.latest_runtime_metrics: dict = {}
        self.latest_fast_path_meta: dict = {}
        self.latest_selected_tool_names: list[str] = []
        self.latest_successful_tool_names: list[str] = []
        self.dashboard_frame: tk.Frame | None = None
        self.dashboard_canvas: tk.Canvas | None = None
        self.dashboard_title_var = tk.StringVar(value="")
        self.dashboard_subtitle_var = tk.StringVar(value="")
        self.dashboard_focus_badge_var = tk.StringVar(value="")
        self.dashboard_focus_prompt_var = tk.StringVar(value="")
        self.dashboard_summary_var = tk.StringVar(value="")
        self.dashboard_focus_chip_label: tk.Label | None = None
        self.dashboard_subtitle_label: tk.Label | None = None
        self.dashboard_focus_prompt_label: tk.Label | None = None
        self.dashboard_summary_label: tk.Label | None = None
        self.library_browser_window: tk.Toplevel | None = None
        self.library_tree: ttk.Treeview | None = None
        self.library_preview_text: tk.Text | None = None
        self.library_browser_title_var = tk.StringVar(value="")
        self.library_browser_path_var = tk.StringVar(value="")
        self.library_preview_meta_var = tk.StringVar(value="")
        self.library_browser_status_var = tk.StringVar(value="点圆盘扇区浏览知识库")
        self.library_browser_item_map: dict[str, dict] = {}
        self.library_browser_payload: dict | None = None
        self.library_browser_top_id = ""
        self.library_upgrade_button: tk.Button | None = None
        self.ui_style = ttk.Style()

        self.enable_vision = args.enable_vision
        self.enable_voice_in = args.enable_voice_input
        self.enable_voice_out = args.enable_voice_output
        self.enable_ai_action = ALLOW_ACTION_TOOLS
        self.enable_session_summary = args.enable_session_summary
        self.runtime_panel_vars["image"].set("未启用视觉" if not self.enable_vision else "等待本轮附图")
        self.runtime_panel_vars["scene"].set("等待当前场景判断")
        self.runtime_panel_vars["evidence"].set("等待本轮请求")
        self.runtime_panel_vars["response_confidence"].set("等待本轮请求")
        self.runtime_panel_vars["local_confidence"].set("等待本轮请求")
        self.library_browser_status_var.set("点击圆盘扇区浏览知识库")

        self.voice_mapping = {
            "Default (EdgeTTS)": {"type": "edge", "id": "zh-CN-XiaoxiaoNeural"}
        }
        self.startup_notes: list[str] = []
        self.is_recording = False
        self.audio_frames = []
        self.audio_stream = None

        self.edge_tts = None
        self.pygame = None
        self.sounddevice = None
        self.kaldi_recognizer_cls = None
        self.asr_model = None

        self.init_audio_system()
        self.setup_ui()
        self.show_debug_window()
        self.init_system()
        self.entry.focus_set()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self.safe_hotkey_poll, daemon=True).start()

    def on_close(self) -> None:
        try:
            if self.pygame:
                self.pygame.mixer.quit()
        except Exception:
            pass
        try:
            if self.debug_window and self.debug_window.winfo_exists():
                self.debug_window.destroy()
        except Exception:
            pass
        self.root.destroy()

    def get_idle_status_text(self) -> str:
        status_text = "在线（按 ` 隐藏或显示）"
        if self.enable_voice_in:
            status_text = "在线（按住 Alt 说话，按 ` 隐藏或显示）"

        if not self.enable_vision:
            return status_text
        if self.last_vision_attached:
            return f"{status_text} | 视觉: 本轮已附图"
        if self.last_vision_error:
            short_error = self.last_vision_error.replace("\n", " ").strip()
            if len(short_error) > 60:
                short_error = short_error[:57].rstrip() + "..."
            return f"{status_text} | 视觉: 本轮失败({short_error})"
        return f"{status_text} | 视觉: 待命"

    def get_request_status_text(self) -> str:
        if self.enable_vision:
            return "准备请求并抓取当前画面..."
        return "正在准备请求..."

    def get_analysis_status_text(self) -> str:
        if not self.enable_vision:
            return "正在分析当前局面..."
        if self.last_vision_attached:
            return "视觉已附图，正在分析当前画面..."
        reason = self.last_vision_error or "未拿到截图"
        reason = reason.replace("\n", " ").strip()
        if len(reason) > 60:
            reason = reason[:57].rstrip() + "..."
        return f"视觉未附图：{reason}，本轮按文本继续..."

    def get_idle_status_text(self) -> str:
        status_text = "鍦ㄧ嚎锛堟寜 ` 闅愯棌鎴栨樉绀猴級"
        if self.enable_voice_in:
            status_text = "鍦ㄧ嚎锛堟寜浣?Alt 璇磋瘽锛屾寜 ` 闅愯棌鎴栨樉绀猴級"
        return status_text

    def get_idle_status_text(self) -> str:
        status_text = "在线（按 ` 隐藏/显示）"
        if self.enable_voice_in:
            status_text = "在线（按住 Alt 说话，按 ` 隐藏/显示）"
        return status_text

    def get_request_status_text(self) -> str:
        if self.enable_vision:
            return "正在准备请求并抓取当前画面..."
        return "正在准备请求..."

    def get_analysis_status_text(self) -> str:
        if not self.enable_vision:
            return "正在分析当前局面..."
        if self.last_vision_attached:
            return "视觉已附图，正在分析当前画面..."
        reason = (self.last_vision_error or "未拿到截图").replace("\n", " ").strip()
        if len(reason) > 60:
            reason = reason[:57].rstrip() + "..."
        return f"视觉未附图：{reason}，本轮按文本继续..."

    def init_audio_system(self) -> None:
        if self.enable_voice_out:
            try:
                import edge_tts

                self.edge_tts = edge_tts
            except Exception as error:
                self.startup_notes.append(f"语音输出警告：缺少 edge_tts（{error}）")

            try:
                import pygame

                self.pygame = pygame
                self.pygame.mixer.init()
            except Exception as error:
                self.pygame = None
                self.startup_notes.append(f"语音输出警告：缺少 pygame（{error}）")

            voices_config_file = AUDIO_SETTINGS.get("voices_config_file", "")
            if voices_config_file and os.path.exists(voices_config_file):
                try:
                    with open(voices_config_file, "r", encoding="utf-8") as file:
                        voices = json.load(file)
                    self.voice_mapping.update(project_config.resolve_placeholders(voices))
                except Exception as error:
                    self.startup_notes.append(f"语音配置警告：{error}")
            else:
                self.startup_notes.append("语音输出警告：未找到语音配置文件")

            if AUDIO_SETTINGS.get("tts_backend_auto_start", False):
                tts_backend_bat = AUDIO_SETTINGS.get("tts_backend_bat", "")
                if tts_backend_bat and os.path.exists(tts_backend_bat):
                    try:
                        popen_kwargs = {
                            "cwd": os.path.dirname(tts_backend_bat),
                        }
                        popen_kwargs.update(project_config.get_hidden_subprocess_kwargs())
                        process = subprocess.Popen(tts_backend_bat, **popen_kwargs)
                        self.sub_processes.append(process)
                    except Exception as error:
                        self.startup_notes.append(f"TTS 后端警告：{error}")

        if self.enable_voice_in:
            try:
                import sounddevice
                from vosk import KaldiRecognizer, Model

                self.sounddevice = sounddevice
                self.kaldi_recognizer_cls = KaldiRecognizer
                model_path = AUDIO_SETTINGS.get("vosk_model_path", "")
                if model_path and os.path.exists(model_path):
                    self.asr_model = Model(model_path)
                else:
                    self.enable_voice_in = False
                    self.startup_notes.append("语音输入已关闭：未找到 vosk 模型路径")
            except Exception as error:
                self.enable_voice_in = False
                self.startup_notes.append(f"语音输入已关闭：{error}")

    def speak_text(self, text: str) -> None:
        if not self.enable_voice_out:
            return

        clean_text = text.replace("*", "").replace("~", "").strip()
        if not clean_text:
            return

        try:
            voice_config = self.voice_mapping.get(
                self.voice_combo.get(),
                {"type": "edge", "id": "zh-CN-XiaoxiaoNeural"},
            )
        except Exception:
            voice_config = {"type": "edge", "id": "zh-CN-XiaoxiaoNeural"}

        def _speak_thread() -> None:
            temp_dir = AUDIO_SETTINGS.get("temp_tts_dir", project_config.get_runtime_data_subdir("temp_tts", create=True))
            os.makedirs(temp_dir, exist_ok=True)
            temp_path = os.path.join(temp_dir, f"temp_tts_{int(time.time() * 1000)}")

            try:
                if voice_config.get("type") == "edge":
                    if not self.edge_tts or not self.pygame:
                        return
                    temp_file = temp_path + ".mp3"
                    asyncio.run(
                        self.edge_tts.Communicate(
                            clean_text,
                            voice_config.get("id", "zh-CN-XiaoxiaoNeural"),
                            rate="+10%",
                        ).save(temp_file)
                    )
                    if os.path.exists(temp_file):
                        self.pygame.mixer.music.load(temp_file)
                        self.pygame.mixer.music.play()
                        while self.pygame.mixer.music.get_busy():
                            time.sleep(0.1)
                        try:
                            self.pygame.mixer.music.unload()
                        except Exception:
                            pass
                        try:
                            os.remove(temp_file)
                        except Exception:
                            pass
                elif voice_config.get("type") == "api":
                    temp_file = temp_path + ".wav"
                    template = voice_config.get("url", "")
                    target_url = build_api_voice_url(template, clean_text)
                    response = requests.get(target_url, timeout=150)
                    if response.status_code == 200:
                        with open(temp_file, "wb") as file:
                            file.write(response.content)
                        if os.path.exists(temp_file):
                            import winsound

                            winsound.PlaySound(temp_file, winsound.SND_FILENAME)
                            try:
                                os.remove(temp_file)
                            except Exception:
                                pass
            except Exception as error:
                print(f"[voice] {error}")

        threading.Thread(target=_speak_thread, daemon=True).start()

    def safe_hotkey_poll(self) -> None:
        VK_TOGGLE = 0xC0
        VK_ALT = 0xA4
        toggle_pressed = False
        recording_pressed = False

        while True:
            if ctypes.windll.user32.GetAsyncKeyState(VK_TOGGLE) & 0x8000:
                if not toggle_pressed:
                    toggle_pressed = True
                    self.root.after(0, self.toggle_focus)
            else:
                toggle_pressed = False

            if self.enable_voice_in:
                if ctypes.windll.user32.GetAsyncKeyState(VK_ALT) & 0x8000:
                    if not recording_pressed:
                        recording_pressed = True
                        self.root.after(0, self.start_recording)
                else:
                    if recording_pressed:
                        recording_pressed = False
                        self.root.after(0, self.stop_recording_and_send)

            time.sleep(0.02)

    def start_recording(self) -> None:
        if self.is_recording or not self.enable_voice_in or not self.sounddevice or not self.asr_model:
            return

        self.is_recording = True
        self.status_label.config(text="正在听写... 松开 Alt 后发送")
        self.audio_frames = []
        self.audio_stream = self.sounddevice.InputStream(
            samplerate=16000,
            channels=1,
            dtype="int16",
            callback=lambda indata, _frames, _time_info, _status: self.audio_frames.append(indata.copy())
            if self.is_recording
            else None,
        )
        self.audio_stream.start()

    def stop_recording_and_send(self) -> None:
        self.is_recording = False
        try:
            self.audio_stream.stop()
            self.audio_stream.close()
        except Exception:
            pass

        self.status_label.config(text="正在转写语音...")
        threading.Thread(
            target=self.process_audio_and_send,
            args=(list(self.audio_frames),),
            daemon=True,
        ).start()

    def process_audio_and_send(self, frames) -> None:
        if not self.asr_model or not self.kaldi_recognizer_cls:
            return

        try:
            import numpy as np

            if not frames:
                return

            audio_data = np.concatenate(frames, axis=0)
            recognizer = self.kaldi_recognizer_cls(self.asr_model, 16000)
            recognizer.AcceptWaveform(audio_data.tobytes())
            result = json.loads(recognizer.FinalResult()).get("text", "").strip()

            if result:
                self.root.after(0, lambda: self.entry.config(state="normal"))
                self.root.after(0, lambda: self.entry.delete(0, tk.END))
                self.root.after(0, lambda: self.entry.insert(0, result))
                self.root.after(0, lambda: self.send_message(None))
            else:
                self.root.after(0, lambda: self.status_label.config(text="没有识别到语音"))
                self.root.after(0, lambda: self.entry.config(state="normal"))
        except Exception as error:
            self.root.after(0, lambda: self.show_reply(f"[语音错误] {error}", True))

    def capture_screen_base64(self) -> str | None:
        if not self.enable_vision:
            self.last_vision_error = ""
            return None

        try:
            from mss import mss
            from PIL import Image

            with mss() as sct:
                screenshot = sct.grab(sct.monitors[1])
                image = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
                image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=60)
                self.last_vision_error = ""
                return base64.b64encode(buffer.getvalue()).decode("utf-8")
        except Exception as error:
            self.last_vision_error = str(error)
            print(f"[vision] {error}")
            return None

    def send_message(self, _event) -> None:
        user_text = self.entry.get().strip()
        if not user_text:
            return

        self.append_message(user_text, "user")
        self.entry.delete(0, tk.END)
        self.entry.config(state="disabled")
        self.status_label.config(text=self.get_request_status_text())
        self.apply_runtime_panel_payload(
            {
                "image_text": "正在抓取截图..." if self.enable_vision else "未启用视觉",
                "scene_text": "正在读取当前场景",
                "evidence_text": "准备本轮依据",
                "response_confidence_text": "等待本轮分析",
                "response_confidence_level": "medium",
                "local_confidence_text": "等待本轮快判",
                "local_confidence_level": "none",
            }
        )
        threading.Thread(target=self.process_vision_and_fetch, args=(user_text,), daemon=True).start()

    def process_vision_and_fetch(self, user_text: str) -> None:
        image_data = self.capture_screen_base64() if self.enable_vision else None
        self.last_vision_attached = bool(image_data)
        if self.enable_vision and not image_data and not self.last_vision_error:
            self.last_vision_error = "capture returned no image"
        update_runtime_capture_state(
            image_data,
            vision_error=str(self.last_vision_error or ""),
            user_text=user_text,
        )

        if image_data:
            user_payload = {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}},
                ],
            }
        else:
            user_payload = {"role": "user", "content": user_text}

        self.chat_history.append(user_payload)
        notify_adapter_user_message(user_text)
        self.refresh_adapter_dashboard()
        self.refresh_runtime_panel()
        self.root.after(0, lambda: self.status_label.config(text=self.get_analysis_status_text()))
        self.root.after(100, self.auto_resume_game_after_send)
        self.fetch_response()

    def prepare_request_messages(
        self,
        request_state: dict | None = None,
        local_prompt_hints: dict | None = None,
    ) -> list[dict]:
        request_settings = get_runtime_request_settings(self.get_latest_user_text(), request_state=request_state)
        visible_limit = int(request_settings.get("max_context_visible_messages", MAX_CONTEXT_VISIBLE_MESSAGES))
        include_latest_user_image = bool(request_settings.get("include_latest_user_image", True))
        fresh_system_prompt = build_system_prompt(self.get_latest_user_text(), request_state=request_state)
        messages = [{"role": "system", "content": fresh_system_prompt}]
        messages.extend(_local_prompt_system_messages(local_prompt_hints))
        relevant_messages = []
        visible_count = 0

        for message in reversed(self.chat_history):
            if message.get("role") == "system":
                continue
            if message.get("role") == "assistant" and not message.get("tool_calls"):
                content = extract_text_content(message)
                if _should_skip_assistant_history(content):
                    continue

            relevant_messages.append(message)
            role = message.get("role")
            if role in {"user", "assistant"} and not message.get("tool_calls"):
                visible_count += 1
            if visible_count >= visible_limit:
                break

        ordered_messages = list(reversed(relevant_messages))
        latest_image_user_index = -1
        for index, message in enumerate(ordered_messages):
            if message.get("role") == "user" and isinstance(message.get("content"), list):
                latest_image_user_index = index

        for index, message in enumerate(ordered_messages):
            if message.get("role") == "user" and isinstance(message.get("content"), list):
                if index == latest_image_user_index and include_latest_user_image:
                    messages.append(message)
                else:
                    messages.append({"role": "user", "content": extract_text_content(message)})
                continue
            messages.append(message)

        return messages

    def get_latest_user_text(self) -> str:
        for message in reversed(self.chat_history):
            if message.get("role") == "user":
                return extract_text_content(message)
        return ""

    def get_log_file_path(self) -> str:
        if args.adapter_dir:
            return project_config.get_adapter_runtime_file(args.adapter_dir, "ceshi.json")
        return os.path.join(project_config.PROJECT_DIR, "ceshi.json")

    def log_request_start(
        self,
        payload: dict | None,
        active_tools: list[dict],
        fast_path_meta: dict | None = None,
        scene_meta: dict | None = None,
    ) -> str:
        log_file = self.get_log_file_path()
        request_id = f"req-{int(time.time() * 1000)}"

        try:
            os.makedirs(os.path.dirname(log_file), exist_ok=True)
            log_data = []
            if os.path.exists(log_file) and os.path.getsize(log_file) > 5:
                with open(log_file, "r", encoding="utf-8") as file:
                    log_data = json.load(file)

            log_entry = {
                "request_id": request_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                "request_path": "fast_path" if fast_path_meta else "llm",
                "scene_meta": dict(scene_meta or {}),
                "payload_meta": {
                    "message_count": 0,
                    "tool_count": len(active_tools),
                    "tool_names": [_tool_name(tool) for tool in active_tools],
                    "system_chars": 0,
                    "user_chars": 0,
                },
            }

            if payload:
                log_payload = json.loads(json.dumps(payload))
                compact_messages = []
                for message in log_payload.get("messages", []):
                    if not isinstance(message, dict):
                        continue
                    content_text = extract_text_content(message)
                    compact_message = {
                        "role": str(message.get("role", "")).strip(),
                        "content": _clip_log_text(content_text, 180),
                    }
                    if isinstance(message.get("content"), list) and any(
                        isinstance(item, dict) and item.get("type") == "image_url" for item in message["content"]
                    ):
                        compact_message["image_attached"] = True
                    compact_messages.append(compact_message)

                system_content = ""
                user_chars = 0
                for message in log_payload.get("messages", []):
                    if message.get("role") == "system":
                        system_content = str(message.get("content", ""))
                    elif message.get("role") == "user":
                        user_chars += len(extract_text_content(message))

                log_entry["exact_payload_sent_to_ai"] = {
                    "model": str(log_payload.get("model", "")).strip(),
                    "messages": compact_messages,
                    "tool_names": [_tool_name(tool) for tool in active_tools],
                }
                image_attached = False
                for message in log_payload.get("messages", []):
                    if not isinstance(message.get("content"), list):
                        continue
                    if any(item.get("type") == "image_url" for item in message["content"]):
                        image_attached = True
                        break
                log_entry["payload_meta"] = {
                    "message_count": len(log_payload.get("messages", [])),
                    "tool_count": len(active_tools),
                    "tool_names": [_tool_name(tool) for tool in active_tools],
                    "system_chars": len(system_content),
                    "user_chars": user_chars,
                    "vision_enabled": bool(self.enable_vision),
                    "image_attached": image_attached,
                    "vision_error": "" if image_attached else str(self.last_vision_error or ""),
                }
            else:
                log_entry["payload_meta"].update(
                    {
                        "vision_enabled": bool(self.enable_vision),
                        "image_attached": bool(self.last_vision_attached),
                        "vision_error": str(self.last_vision_error or ""),
                    }
                )

            if fast_path_meta:
                log_entry["fast_path_meta"] = fast_path_meta
                log_entry["payload_meta"]["user_chars"] = int(fast_path_meta.get("user_text_chars", 0) or 0)

            log_data.append(log_entry)
            log_data = log_data[-50:]

            with open(log_file, "w", encoding="utf-8") as file:
                json.dump(log_data, file, ensure_ascii=False, indent=2)
        except Exception as error:
            print(f"[log] {error}")

        return request_id

    def finalize_request_log(self, request_id: str, metrics: dict, *, assistant_reply: str = "") -> None:
        if not request_id:
            return

        log_file = self.get_log_file_path()
        try:
            if not os.path.exists(log_file) or os.path.getsize(log_file) <= 5:
                return

            with open(log_file, "r", encoding="utf-8") as file:
                log_data = json.load(file)

            if not isinstance(log_data, list):
                return

            compact_metrics = metrics if isinstance(metrics, dict) else {}
            if isinstance(compact_metrics, dict):
                trimmed_metrics = {}
                for key in (
                    "fast_path",
                    "response_path",
                    "tool_execution_mode",
                    "second_pass_reason",
                    "used_second_pass",
                    "first_model_ms",
                    "tool_total_ms",
                    "second_model_ms",
                    "total_ms",
                    "first_finish_reason",
                    "first_refusal",
                    "second_finish_reason",
                    "second_refusal",
                    "model_empty_reply",
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "reasoning_tokens",
                    "cached_input_tokens",
                    "usage_source",
                    "first_prompt_tokens",
                    "first_completion_tokens",
                    "first_total_tokens",
                    "first_reasoning_tokens",
                    "first_cached_input_tokens",
                    "first_usage_source",
                    "second_prompt_tokens",
                    "second_completion_tokens",
                    "second_total_tokens",
                    "second_reasoning_tokens",
                    "second_cached_input_tokens",
                    "second_usage_source",
                ):
                    value = compact_metrics.get(key)
                    if value not in (None, "", [], {}):
                        trimmed_metrics[key] = value
                for key in ("selected_tool_names", "successful_tool_names", "tool_calls"):
                    value = compact_metrics.get(key)
                    if isinstance(value, list) and value:
                        trimmed_metrics[key] = [str(item).strip() for item in value[:6] if str(item).strip()]
                scene_meta = compact_metrics.get("scene_meta")
                if isinstance(scene_meta, dict) and scene_meta:
                    trimmed_metrics["scene_meta"] = {
                        key: scene_meta.get(key)
                        for key in ("screen", "floor", "hp", "max_hp", "gold", "deck_size", "relic_count")
                        if scene_meta.get(key) not in (None, "", [], {})
                    }
                tool_timings = compact_metrics.get("tool_timings")
                if isinstance(tool_timings, list) and tool_timings:
                    trimmed_metrics["tool_timings"] = [
                        {
                            "name": str(item.get("name", "")).strip(),
                            "ms": item.get("ms"),
                            "status": str(item.get("status", "")).strip(),
                        }
                        for item in tool_timings[:6]
                        if isinstance(item, dict)
                    ]
                tool_results = compact_metrics.get("tool_results")
                if isinstance(tool_results, list) and tool_results:
                    trimmed_metrics["tool_results"] = [
                        {
                            "name": str(item.get("name", "")).strip(),
                            "status": str(item.get("status", "")).strip(),
                            "args_preview": _clip_log_text(item.get("args_preview", ""), 80),
                            "output_preview": _clip_log_text(item.get("output_preview", ""), 120),
                        }
                        for item in tool_results[:4]
                        if isinstance(item, dict)
                    ]
                tool_debug_payloads = compact_metrics.get("tool_debug_payloads")
                if isinstance(tool_debug_payloads, list) and tool_debug_payloads:
                    trimmed_debug_payloads = []
                    for item in tool_debug_payloads[:3]:
                        compact_summary = _compact_debug_summary(item)
                        if compact_summary:
                            trimmed_debug_payloads.append(compact_summary)
                    if trimmed_debug_payloads:
                        trimmed_metrics["tool_debug_payloads"] = trimmed_debug_payloads
                local_prompt_hints = compact_metrics.get("local_prompt_hints")
                if isinstance(local_prompt_hints, dict):
                    compact_summary = _compact_debug_summary(local_prompt_hints.get("debug_summary"))
                    if compact_summary:
                        trimmed_metrics["local_prompt_debug"] = compact_summary
                shared_scene_snapshot = compact_metrics.get("shared_scene_snapshot")
                if isinstance(shared_scene_snapshot, dict):
                    trimmed_scene = {
                        key: shared_scene_snapshot.get(key)
                        for key in ("scene_kind", "title", "summary", "focus")
                        if shared_scene_snapshot.get(key) not in (None, "", [], {})
                    }
                    actions = shared_scene_snapshot.get("available_actions")
                    if isinstance(actions, list) and actions:
                        trimmed_scene["available_actions"] = [
                            {
                                "name": str(item.get("name", "")).strip(),
                                "label": str(item.get("label", "")).strip(),
                            }
                            for item in actions[:4]
                            if isinstance(item, dict)
                        ]
                    choice_groups = shared_scene_snapshot.get("choice_groups")
                    if isinstance(choice_groups, list) and choice_groups:
                        trimmed_scene["choice_groups"] = [
                            {
                                "title": str(item.get("title", "")).strip(),
                                "kind": str(item.get("kind", "")).strip(),
                                "option_count": len(item.get("options", []) or []) if isinstance(item, dict) else 0,
                            }
                            for item in choice_groups[:2]
                            if isinstance(item, dict)
                        ]
                    summary_text = build_scene_snapshot_summary(shared_scene_snapshot)
                    if summary_text:
                        trimmed_scene["summary_text"] = summary_text
                    if trimmed_scene:
                        trimmed_metrics["shared_scene_snapshot"] = trimmed_scene
                local_scene_prior = compact_metrics.get("local_scene_prior")
                if isinstance(local_scene_prior, dict):
                    trimmed_prior: dict[str, object] = {}
                    for key in ("screen", "confidence", "prompt_hint_threshold", "is_high_confidence"):
                        value = local_scene_prior.get(key)
                        if value not in (None, "", [], {}):
                            trimmed_prior[key] = value
                    action_call = str(local_scene_prior.get("action_call", "")).strip()
                    if action_call:
                        trimmed_prior["action_call"] = _clip_log_text(action_call, 120)
                    reply_lock = local_scene_prior.get("reply_lock")
                    if isinstance(reply_lock, dict):
                        trimmed_reply_lock = {
                            key: reply_lock.get(key)
                            for key in (
                                "decision_kind",
                                "recommended_label",
                                "confidence",
                                "reason_summary",
                                "action_name",
                                "option_index",
                                "card_index",
                                "target_index",
                                "source",
                            )
                            if reply_lock.get(key) not in (None, "", [], {})
                        }
                        if trimmed_reply_lock:
                            trimmed_prior["reply_lock"] = trimmed_reply_lock
                    compact_summary = _compact_debug_summary(local_scene_prior.get("debug_summary"))
                    if compact_summary:
                        trimmed_prior["debug_summary"] = compact_summary
                    if trimmed_prior:
                        trimmed_metrics["local_scene_prior"] = trimmed_prior
                compact_metrics = trimmed_metrics

            for entry in reversed(log_data):
                if entry.get("request_id") == request_id:
                    entry["runtime_metrics"] = compact_metrics
                    scene_meta = compact_metrics.get("scene_meta") if isinstance(compact_metrics, dict) else None
                    if isinstance(scene_meta, dict):
                        entry["scene_meta"] = scene_meta
                    consistency_case = metrics.get("consistency_case") if isinstance(metrics, dict) else None
                    if isinstance(consistency_case, dict):
                        entry["consistency_case"] = consistency_case
                        entry["consistency_case_recorded"] = bool(consistency_case.get("recorded"))
                        entry["consistency_case_summary"] = str(consistency_case.get("summary", "")).strip()
                    clean_reply = _clip_log_text(assistant_reply)
                    if clean_reply:
                        if _looks_like_serialized_response_dump(clean_reply):
                            clean_reply = "[invalid model response object omitted from assistant log]"
                        entry["assistant_reply"] = _clip_log_text(clean_reply, 180)
                        entry["assistant_reply_preview"] = _clip_log_text(clean_reply, 120)
                        entry["assistant_reply_chars"] = len(str(assistant_reply or "").strip())
                    break
            else:
                return

            with open(log_file, "w", encoding="utf-8") as file:
                json.dump(log_data[-50:], file, ensure_ascii=False, indent=2)
        except Exception as error:
            print(f"[log] {error}")

    def save_memory(self) -> None:
        request_settings = get_runtime_request_settings(self.get_latest_user_text())
        persisted_limit = int(
            request_settings.get("max_persisted_visible_messages", MAX_PERSISTED_VISIBLE_MESSAGES)
        )
        clean_history = []
        for message in self.chat_history:
            if "tool_calls" in message or message.get("role") == "tool":
                continue

            if message.get("role") == "user":
                clean_history.append({"role": "user", "content": extract_text_content(message)})
            elif message.get("role") == "assistant":
                content = extract_text_content(message)
                if _should_skip_assistant_history(content):
                    continue
                clean_history.append({"role": "assistant", "content": content})

        clean_history = clean_history[-persisted_limit:] if persisted_limit > 0 else []

        temp_file = MEMORY_FILE + ".tmp"
        os.makedirs(os.path.dirname(MEMORY_FILE), exist_ok=True)
        with open(temp_file, "w", encoding="utf-8") as file:
            json.dump(clean_history, file, ensure_ascii=False)
        os.replace(temp_file, MEMORY_FILE)
        self.save_session_summary()

    def save_session_summary(self) -> None:
        if not self.enable_session_summary:
            return

        try:
            summary = build_session_summary(self.chat_history)
            temp_file = SESSION_SUMMARY_FILE + ".tmp"
            os.makedirs(os.path.dirname(SESSION_SUMMARY_FILE), exist_ok=True)
            with open(temp_file, "w", encoding="utf-8") as file:
                json.dump(summary, file, ensure_ascii=False, indent=2)
            os.replace(temp_file, SESSION_SUMMARY_FILE)
        except Exception as error:
            print(f"[summary] {error}")

    def fetch_response(self) -> None:
        request_id = ""
        request_started_at = time.perf_counter()
        first_model_ms = 0.0
        second_model_ms = 0.0
        tool_total_ms = 0.0
        tool_timings: list[dict] = []
        tool_call_names: list[str] = []
        successful_tool_names: list[str] = []
        tool_results: list[dict] = []
        tool_raw_outputs: list[dict] = []
        case_record: dict | None = None
        used_second_pass = False
        selected_tools: list[dict] = []
        fast_path_meta: dict = {}
        local_scene_prior: dict = {}
        shared_scene_snapshot: dict = {}
        scene_meta: dict = {}
        local_prompt_hints: dict = {}
        forced_tool_plan: dict | None = None
        response_path = "unresolved"
        tool_execution_mode = "none"
        second_pass_reason = ""
        first_model_api = ""
        second_model_api = ""
        second_reply_retry_used = False
        second_reply_retry_count = 0
        second_reply_retry_finish_reason = ""
        first_usage_metrics: dict[str, int | str] = {}
        second_usage_metrics: dict[str, int | str] = {}

        try:
            latest_user_text = self.get_latest_user_text()
            request_state = get_request_state_snapshot()
            scene_meta = build_request_scene_meta(request_state)
            shared_scene_snapshot = dict(get_shared_scene_snapshot(latest_user_text, request_state=request_state) or {})
            local_scene_prior = dict(get_local_scene_prior(latest_user_text, request_state=request_state) or {})
            self.refresh_runtime_panel(
                request_state=request_state,
                runtime_metrics={
                    key: value
                    for key, value in (
                        ("shared_scene_snapshot", shared_scene_snapshot),
                        ("local_scene_prior", local_scene_prior),
                    )
                    if value
                }
                or None,
            )
            fast_response = try_fast_response(latest_user_text, request_state=request_state)
            if fast_response:
                fast_path_meta = dict(fast_response.get("meta", {}))
                fast_path_meta["user_text_chars"] = len(latest_user_text)
                request_id = self.log_request_start(None, [], fast_path_meta, scene_meta)
                reply = str(fast_response.get("reply", "")).strip()
                response_path = "fast_path"
                fast_selected_tool_names: list[str] = []
                fast_action_name = str(fast_path_meta.get("action_name", "")).strip()
                if args.action_permission == "auto_action" and ALLOW_ACTION_TOOLS and fast_action_name:
                    tool_execution_mode = "fast_path_auto_action"
                    fast_selected_tool_names = ["execute_action"]
                    tool_call_names.append("execute_action")
                    execute_args = {"command": fast_action_name}
                    for key in ("card_index", "target_index", "option_index"):
                        value = fast_path_meta.get(key)
                        if isinstance(value, int):
                            execute_args[key] = value

                    tool_payload = invoke_adapter_tool(
                        "execute_action",
                        execute_args,
                        latest_user_text=latest_user_text,
                        request_state=request_state,
                    )
                    tool_total_ms += float(tool_payload.get("elapsed_ms", 0.0) or 0.0)
                    tool_timings.append(
                        {
                            "name": "execute_action",
                            "ms": float(tool_payload.get("elapsed_ms", 0.0) or 0.0),
                            "status": str(tool_payload.get("status", "unknown")),
                        }
                    )
                    if tool_payload.get("status") == "ok":
                        successful_tool_names.append("execute_action")
                        tool_raw_outputs.append({"name": "execute_action", "result": tool_payload.get("result")})
                        tool_results.append(
                            {
                                "name": "execute_action",
                                "status": "ok",
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "output_preview": str(tool_payload.get("output_preview", "")),
                            }
                        )
                        response_path = "fast_path_auto_action"
                        execution_summary = str(tool_payload.get("output_preview", "")).strip()
                        base_reply = strip_manual_action_guidance(reply)
                        if execution_summary:
                            reply = "\n\n".join(
                                [
                                    base_reply,
                                    f"操作：已自动执行当前推荐动作。\n执行结果：{execution_summary}",
                                ]
                            ).strip()
                        else:
                            reply = "\n\n".join(
                                [
                                    base_reply,
                                    "操作：已自动执行当前推荐动作。",
                                ]
                            ).strip()
                    else:
                        failure_reason = str(tool_payload.get("error", "")).strip() or "execute_action failed"
                        tool_results.append(
                            {
                                "name": "execute_action",
                                "status": str(tool_payload.get("status", "error")),
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "error": failure_reason,
                            }
                        )
                        if tool_payload.get("status") == "missing":
                            tool_execution_mode = "fast_path_auto_action_missing"
                        else:
                            tool_execution_mode = "fast_path_auto_action_error"
                        response_path = "fast_path_auto_action_failed"
                        base_reply = strip_manual_action_guidance(reply)
                        reply = "\n\n".join(
                            [
                                base_reply,
                                f"操作：自动执行失败，请按上面的推荐手动操作。原因：{failure_reason}",
                            ]
                        ).strip()

                reply = postprocess_adapter_assistant_reply(latest_user_text, reply)
                self.chat_history.append({"role": "assistant", "content": reply})
                notify_adapter_assistant_reply(
                    latest_user_text,
                    reply,
                    successful_tool_names,
                    fast_path=True,
                )
                self.save_memory()
                runtime_metrics = {
                    "fast_path": True,
                    "scene_meta": scene_meta,
                    "shared_scene_snapshot": shared_scene_snapshot,
                    "fast_path_meta": fast_path_meta,
                    "local_scene_prior": local_scene_prior,
                    "local_prompt_hints": local_prompt_hints,
                    "response_path": response_path,
                    "tool_execution_mode": tool_execution_mode,
                    "second_pass_reason": second_pass_reason,
                    "selected_tool_names": fast_selected_tool_names,
                    "successful_tool_names": successful_tool_names,
                    "tool_calls": tool_call_names,
                    "tool_results": tool_results,
                    "tool_timings": tool_timings,
                    "tool_debug_payloads": _extract_tool_debug_payloads(tool_raw_outputs),
                    "used_second_pass": False,
                    "first_model_ms": 0.0,
                    "tool_total_ms": round(tool_total_ms, 1),
                    "second_model_ms": 0.0,
                    "total_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                    "reply_chars": len(reply),
                    **_build_usage_metric_bundle(first_usage_metrics, second_usage_metrics),
                }
                case_record = maybe_record_adapter_consistency_case(
                    request_id=request_id,
                    request_state=request_state,
                    user_text=latest_user_text,
                    assistant_reply=reply,
                    fast_path_meta=fast_path_meta,
                    selected_tool_names=fast_selected_tool_names,
                    successful_tool_names=successful_tool_names,
                    tool_results=tool_results,
                    tool_raw_outputs=tool_raw_outputs,
                    forced_tool_plan=None,
                    response_path=response_path,
                    tool_execution_mode=tool_execution_mode,
                    second_pass_reason=second_pass_reason,
                    used_second_pass=False,
                    runtime_metrics=runtime_metrics,
                )
                if isinstance(case_record, dict):
                    runtime_metrics["consistency_case"] = case_record
                self.finalize_request_log(request_id, runtime_metrics, assistant_reply=reply)
                self.refresh_runtime_panel(
                    request_state=request_state,
                    runtime_metrics=runtime_metrics,
                    fast_path_meta=fast_path_meta,
                    selected_tool_names=fast_selected_tool_names,
                    successful_tool_names=successful_tool_names,
                )
                self.root.after(0, self.show_reply, reply, False, True)
                self.speak_text(reply)
                return

            if not self.client:
                raise RuntimeError(f"缺少 AI API Key，请先编辑 {project_config.SETTINGS_FILE}。")

            local_prompt_hints = dict(get_local_prompt_hints(latest_user_text, request_state=request_state) or {})
            request_messages = self.prepare_request_messages(
                request_state=request_state,
                local_prompt_hints=local_prompt_hints,
            )
            selected_tools = get_request_tools(latest_user_text, request_state=request_state)
            forced_tool_plan = get_forced_tool_plan(latest_user_text, request_state=request_state)
            forced_tool_names = _forced_tool_names(forced_tool_plan)
            if forced_tool_names:
                forced_name_set = set(forced_tool_names)
                forced_tools = [tool for tool in DYN_TOOLS if _tool_name(tool) in forced_name_set]
                if forced_tools:
                    selected_tools = forced_tools
                    payload_tool_choice = str((forced_tool_plan or {}).get("tool_choice", "")).strip() or "required"
                else:
                    payload_tool_choice = ""
            else:
                payload_tool_choice = ""
            payload = {
                "model": AI_MODEL_NAME,
                "messages": request_messages,
                "temperature": 0.4,
            }
            if selected_tools:
                payload["tools"] = selected_tools
            if payload_tool_choice:
                payload["tool_choice"] = payload_tool_choice

            self.refresh_runtime_panel(
                request_state=request_state,
                runtime_metrics={
                    key: value
                    for key, value in (
                        ("shared_scene_snapshot", shared_scene_snapshot),
                        ("local_scene_prior", local_scene_prior),
                    )
                    if value
                }
                or None,
                selected_tool_names=[_tool_name(tool) for tool in selected_tools],
            )

            request_id = self.log_request_start(payload, selected_tools, scene_meta=scene_meta)

            forced_calls = forced_tool_plan.get("tools", []) if isinstance(forced_tool_plan, dict) else []
            if False and isinstance(forced_calls, list) and forced_calls:
                tool_execution_mode = "forced_tool_plan"
                self.root.after(0, lambda: self.status_label.config(text="正在执行工具..."))

                for forced_call in forced_calls:
                    if not isinstance(forced_call, dict):
                        continue
                    function_name = str(forced_call.get("name", "")).strip()
                    if not function_name:
                        continue

                    tool_call_names.append(function_name)
                    function_args = forced_call.get("arguments", {})
                    if not isinstance(function_args, dict):
                        function_args = {}
                    tool_payload = invoke_adapter_tool(
                        function_name,
                        function_args,
                        latest_user_text=latest_user_text,
                        request_state=request_state,
                    )
                    tool_total_ms += float(tool_payload.get("elapsed_ms", 0.0) or 0.0)
                    timing_entry = {
                        "name": function_name,
                        "ms": float(tool_payload.get("elapsed_ms", 0.0) or 0.0),
                        "status": str(tool_payload.get("status", "unknown")),
                    }
                    tool_timings.append(timing_entry)
                    if tool_payload.get("status") == "ok":
                        tool_raw_outputs.append({"name": function_name, "result": tool_payload.get("result")})
                        successful_tool_names.append(function_name)
                        tool_results.append(
                            {
                                "name": function_name,
                                "status": "ok",
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "output_preview": str(tool_payload.get("output_preview", "")),
                            }
                        )
                    else:
                        tool_results.append(
                            {
                                "name": function_name,
                                "status": str(tool_payload.get("status", "error")),
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "error": str(tool_payload.get("error", "")),
                            }
                        )

                direct_reply = ""
                if len(tool_raw_outputs) == 1:
                    first_result = tool_raw_outputs[0].get("result")
                    if isinstance(first_result, dict):
                        direct_reply = str(first_result.get("direct_reply", "")).strip()
                if direct_reply:
                    response_path = "tool_direct_reply"
                    reply = postprocess_adapter_assistant_reply(latest_user_text, direct_reply)
                    self.chat_history.append({"role": "assistant", "content": reply})
                    notify_adapter_assistant_reply(
                        latest_user_text,
                        reply,
                        successful_tool_names,
                        fast_path=False,
                    )
                    self.save_memory()
                    runtime_metrics = {
                        "fast_path": False,
                        "scene_meta": scene_meta,
                        "shared_scene_snapshot": shared_scene_snapshot,
                        "local_scene_prior": local_scene_prior,
                        "local_prompt_hints": local_prompt_hints,
                        "forced_tool_plan": forced_tool_plan,
                        "response_path": response_path,
                        "tool_execution_mode": tool_execution_mode,
                        "second_pass_reason": second_pass_reason,
                        "selected_tool_names": [_tool_name(tool) for tool in selected_tools],
                        "successful_tool_names": successful_tool_names,
                        "tool_calls": tool_call_names,
                        "tool_results": tool_results,
                        "tool_timings": tool_timings,
                        "tool_debug_payloads": _extract_tool_debug_payloads(tool_raw_outputs),
                        "used_second_pass": used_second_pass,
                        "first_model_ms": first_model_ms,
                        "tool_total_ms": round(tool_total_ms, 1),
                        "second_model_ms": second_model_ms,
                        "total_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                        "reply_chars": len(reply),
                        **_build_usage_metric_bundle(first_usage_metrics, second_usage_metrics),
                    }
                    case_record = maybe_record_adapter_consistency_case(
                        request_id=request_id,
                        request_state=request_state,
                        user_text=latest_user_text,
                        assistant_reply=reply,
                        fast_path_meta=fast_path_meta,
                        selected_tool_names=runtime_metrics["selected_tool_names"],
                        successful_tool_names=successful_tool_names,
                        tool_results=tool_results,
                        tool_raw_outputs=tool_raw_outputs,
                        forced_tool_plan=forced_tool_plan,
                        response_path=response_path,
                        tool_execution_mode=tool_execution_mode,
                        second_pass_reason=second_pass_reason,
                        used_second_pass=used_second_pass,
                        runtime_metrics=runtime_metrics,
                    )
                    if isinstance(case_record, dict):
                        runtime_metrics["consistency_case"] = case_record
                    self.finalize_request_log(request_id, runtime_metrics, assistant_reply=reply)
                    self.refresh_runtime_panel(
                        request_state=request_state,
                        runtime_metrics=runtime_metrics,
                        selected_tool_names=runtime_metrics["selected_tool_names"],
                        successful_tool_names=successful_tool_names,
                    )
                    self.root.after(0, self.show_reply, reply, False, True)
                    self.speak_text(reply)
                    return

                second_started_at = time.perf_counter()
                used_second_pass = True
                second_pass_reason = "forced_tool_plan_without_direct_reply"
                response_path = "second_pass_after_forced_tools"
                second_pass_messages = build_second_pass_messages(request_messages, tool_raw_outputs)
                second_response_raw, second_model_api = _execute_model_request(
                    self.client,
                    {
                        "model": AI_MODEL_NAME,
                        "messages": second_pass_messages,
                        "temperature": 0.5,
                    },
                )
                second_response = parse_chat_completion_response(second_response_raw)
                second_usage_metrics = _extract_usage_metrics(second_response_raw)
                second_model_ms = round((time.perf_counter() - second_started_at) * 1000, 1)
                reply, second_empty_reply = _resolve_model_reply(second_response, stage="forced_tool_second_pass")
                if _should_retry_empty_visible_reply(second_response, second_empty_reply):
                    (
                        second_response,
                        reply,
                        second_empty_reply,
                        retry_model_ms,
                        retry_model_api,
                        retry_usage_metrics,
                    ) = _retry_empty_reply_once(
                        self.client,
                        {
                            "model": AI_MODEL_NAME,
                            "messages": second_pass_messages,
                            "temperature": 0.5,
                        },
                        stage="forced_tool_second_pass",
                    )
                    second_model_ms = round(second_model_ms + retry_model_ms, 1)
                    second_model_api = " -> ".join(
                        part for part in (second_model_api, f"{retry_model_api} (retry)") if part
                    )
                    second_usage_metrics = _combine_usage_metrics(second_usage_metrics, retry_usage_metrics)
                    second_reply_retry_used = True
                    second_reply_retry_count = 1
                    second_reply_retry_finish_reason = str(second_response.get("finish_reason", "") or "").strip()

                reply = postprocess_adapter_assistant_reply(latest_user_text, reply)
                self.chat_history.append({"role": "assistant", "content": reply})
                notify_adapter_assistant_reply(
                    latest_user_text,
                    reply,
                    successful_tool_names,
                    fast_path=False,
                )
                self.save_memory()
                runtime_metrics = {
                    "fast_path": False,
                    "scene_meta": scene_meta,
                    "shared_scene_snapshot": shared_scene_snapshot,
                    "local_scene_prior": local_scene_prior,
                    "local_prompt_hints": local_prompt_hints,
                    "forced_tool_plan": forced_tool_plan,
                    "response_path": response_path,
                    "tool_execution_mode": tool_execution_mode,
                    "second_pass_reason": second_pass_reason,
                    "selected_tool_names": [_tool_name(tool) for tool in selected_tools],
                    "successful_tool_names": successful_tool_names,
                    "tool_calls": tool_call_names,
                    "tool_results": tool_results,
                    "tool_timings": tool_timings,
                    "tool_debug_payloads": _extract_tool_debug_payloads(tool_raw_outputs),
                    "used_second_pass": used_second_pass,
                    "first_model_ms": first_model_ms,
                    "first_model_api": first_model_api,
                    "tool_total_ms": round(tool_total_ms, 1),
                    "second_model_ms": second_model_ms,
                    "second_model_api": second_model_api,
                    "total_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                    "reply_chars": len(reply),
                    "second_finish_reason": str(second_response.get("finish_reason", "")).strip(),
                    "second_refusal": _clip_log_text(second_response.get("refusal", ""), 160),
                    "second_reply_retry_used": second_reply_retry_used,
                    "second_reply_retry_count": second_reply_retry_count,
                    "second_reply_retry_finish_reason": second_reply_retry_finish_reason,
                    "model_empty_reply": bool(second_empty_reply),
                    **_build_usage_metric_bundle(first_usage_metrics, second_usage_metrics),
                }
                case_record = maybe_record_adapter_consistency_case(
                    request_id=request_id,
                    request_state=request_state,
                    user_text=latest_user_text,
                    assistant_reply=reply,
                    fast_path_meta=fast_path_meta,
                    selected_tool_names=runtime_metrics["selected_tool_names"],
                    successful_tool_names=successful_tool_names,
                    tool_results=tool_results,
                    tool_raw_outputs=tool_raw_outputs,
                    forced_tool_plan=forced_tool_plan,
                    response_path=response_path,
                    tool_execution_mode=tool_execution_mode,
                    second_pass_reason=second_pass_reason,
                    used_second_pass=used_second_pass,
                    runtime_metrics=runtime_metrics,
                )
                if isinstance(case_record, dict):
                    runtime_metrics["consistency_case"] = case_record
                self.finalize_request_log(request_id, runtime_metrics, assistant_reply=reply)
                self.refresh_runtime_panel(
                    request_state=request_state,
                    runtime_metrics=runtime_metrics,
                    selected_tool_names=runtime_metrics["selected_tool_names"],
                    successful_tool_names=successful_tool_names,
                )
                self.root.after(0, self.show_reply, reply, False, True)
                self.speak_text(reply)
                return

            first_started_at = time.perf_counter()
            first_response_raw, first_model_api = _execute_model_request(self.client, payload)
            first_response = parse_chat_completion_response(first_response_raw)
            first_usage_metrics = _extract_usage_metrics(first_response_raw)
            first_model_ms = round((time.perf_counter() - first_started_at) * 1000, 1)
            second_response = {}
            second_empty_reply = False

            if first_response.get("tool_calls"):
                tool_execution_mode = "llm_tool_calls"
                self.root.after(0, lambda: self.status_label.config(text="正在执行工具..."))
                self.chat_history.append(
                    {
                        "role": "assistant",
                        "content": first_response.get("content", ""),
                        "reasoning_content": first_response.get("reasoning_content", ""),
                        "tool_calls": [
                            {
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }
                            for call in first_response.get("tool_calls", [])
                        ],
                    }
                )

                for tool_call in first_response.get("tool_calls", []):
                    function_name = tool_call["name"]
                    tool_call_names.append(function_name)
                    raw_args = tool_call.get("arguments", "{}") or "{}"
                    if raw_args.strip().startswith("```"):
                        raw_args = raw_args.strip().strip("`").removeprefix("json").strip()

                    try:
                        function_args = json.loads(raw_args)
                    except Exception as error:
                        tool_results.append(
                            {
                                "name": function_name,
                                "status": "argument_error",
                                "args_preview": _clip_log_text(raw_args, 280),
                                "error": _clip_log_text(str(error), 280),
                            }
                        )
                        tool_timings.append({"name": function_name, "ms": 0.0, "status": "argument_error"})
                        self.chat_history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call["id"],
                                "content": f"tool argument error: {error}",
                            }
                        )
                        continue

                    tool_payload = invoke_adapter_tool(
                        function_name,
                        function_args,
                        latest_user_text=latest_user_text,
                        request_state=request_state,
                    )
                    tool_total_ms += float(tool_payload.get("elapsed_ms", 0.0) or 0.0)
                    tool_timings.append(
                        {
                            "name": function_name,
                            "ms": float(tool_payload.get("elapsed_ms", 0.0) or 0.0),
                            "status": str(tool_payload.get("status", "unknown")),
                        }
                    )
                    if tool_payload.get("status") == "ok":
                        tool_raw_outputs.append({"name": function_name, "result": tool_payload.get("result")})
                        self.chat_history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call["id"],
                                "content": summarize_tool_output(function_name, tool_payload.get("result")),
                            }
                        )
                        successful_tool_names.append(function_name)
                        tool_results.append(
                            {
                                "name": function_name,
                                "status": "ok",
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "output_preview": str(tool_payload.get("output_preview", "")),
                            }
                        )
                    else:
                        error_text = str(tool_payload.get("error", "")).strip() or f"tool {tool_payload.get('status', 'error')}"
                        tool_results.append(
                            {
                                "name": function_name,
                                "status": str(tool_payload.get("status", "error")),
                                "args_preview": str(tool_payload.get("args_preview", "")),
                                "error": error_text,
                            }
                        )
                        self.chat_history.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call["id"],
                                "content": error_text,
                            }
                        )

                second_started_at = time.perf_counter()
                used_second_pass = True
                second_pass_reason = "llm_tool_calls"
                response_path = "second_pass_after_tool_calls"
                second_pass_messages = build_second_pass_messages(
                    request_messages,
                    tool_raw_outputs,
                )
                second_response_raw, second_model_api = _execute_model_request(
                    self.client,
                    {
                        "model": AI_MODEL_NAME,
                        "messages": second_pass_messages,
                        "temperature": 0.5,
                    },
                )
                second_response = parse_chat_completion_response(second_response_raw)
                second_usage_metrics = _extract_usage_metrics(second_response_raw)
                second_model_ms = round((time.perf_counter() - second_started_at) * 1000, 1)
                reply, second_empty_reply = _resolve_model_reply(second_response, stage="tool_second_pass")
                if _should_retry_empty_visible_reply(second_response, second_empty_reply):
                    (
                        second_response,
                        reply,
                        second_empty_reply,
                        retry_model_ms,
                        retry_model_api,
                        retry_usage_metrics,
                    ) = _retry_empty_reply_once(
                        self.client,
                        {
                            "model": AI_MODEL_NAME,
                            "messages": second_pass_messages,
                            "temperature": 0.5,
                        },
                        stage="tool_second_pass",
                    )
                    second_model_ms = round(second_model_ms + retry_model_ms, 1)
                    second_model_api = " -> ".join(
                        part for part in (second_model_api, f"{retry_model_api} (retry)") if part
                    )
                    second_usage_metrics = _combine_usage_metrics(second_usage_metrics, retry_usage_metrics)
                    second_reply_retry_used = True
                    second_reply_retry_count = 1
                    second_reply_retry_finish_reason = str(second_response.get("finish_reason", "") or "").strip()
            else:
                response_path = "single_model_reply"
                reply, second_empty_reply = _resolve_model_reply(first_response, stage="single_pass")

            reply = postprocess_adapter_assistant_reply(latest_user_text, reply)
            self.chat_history.append({"role": "assistant", "content": reply})
            notify_adapter_assistant_reply(
                latest_user_text,
                reply,
                successful_tool_names,
                fast_path=False,
            )
            self.save_memory()
            runtime_metrics = {
                "fast_path": False,
                "scene_meta": scene_meta,
                "shared_scene_snapshot": shared_scene_snapshot,
                "local_scene_prior": local_scene_prior,
                "local_prompt_hints": local_prompt_hints,
                "forced_tool_plan": forced_tool_plan,
                "response_path": response_path,
                "tool_execution_mode": tool_execution_mode,
                "second_pass_reason": second_pass_reason,
                "selected_tool_names": [_tool_name(tool) for tool in selected_tools],
                "successful_tool_names": successful_tool_names,
                "tool_calls": tool_call_names,
                "tool_results": tool_results,
                "tool_timings": tool_timings,
                "tool_debug_payloads": _extract_tool_debug_payloads(tool_raw_outputs),
                "used_second_pass": used_second_pass,
                "first_model_ms": first_model_ms,
                "first_model_api": first_model_api,
                "tool_total_ms": round(tool_total_ms, 1),
                "second_model_ms": second_model_ms,
                "second_model_api": second_model_api,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                "reply_chars": len(reply),
                "first_finish_reason": str(first_response.get("finish_reason", "")).strip(),
                "first_refusal": _clip_log_text(first_response.get("refusal", ""), 160),
                "second_finish_reason": str(second_response.get("finish_reason", "")).strip() if isinstance(second_response, dict) else "",
                "second_refusal": _clip_log_text(second_response.get("refusal", ""), 160) if isinstance(second_response, dict) else "",
                "second_reply_retry_used": second_reply_retry_used,
                "second_reply_retry_count": second_reply_retry_count,
                "second_reply_retry_finish_reason": second_reply_retry_finish_reason,
                "model_empty_reply": bool(second_empty_reply),
                **_build_usage_metric_bundle(first_usage_metrics, second_usage_metrics),
            }
            case_record = maybe_record_adapter_consistency_case(
                request_id=request_id,
                request_state=request_state,
                user_text=latest_user_text,
                assistant_reply=reply,
                fast_path_meta=fast_path_meta,
                selected_tool_names=runtime_metrics["selected_tool_names"],
                successful_tool_names=successful_tool_names,
                tool_results=tool_results,
                tool_raw_outputs=tool_raw_outputs,
                forced_tool_plan=forced_tool_plan,
                response_path=response_path,
                tool_execution_mode=tool_execution_mode,
                second_pass_reason=second_pass_reason,
                used_second_pass=used_second_pass,
                runtime_metrics=runtime_metrics,
            )
            if isinstance(case_record, dict):
                runtime_metrics["consistency_case"] = case_record
            self.finalize_request_log(request_id, runtime_metrics, assistant_reply=reply)
            self.refresh_runtime_panel(
                request_state=request_state,
                runtime_metrics=runtime_metrics,
                selected_tool_names=runtime_metrics["selected_tool_names"],
                successful_tool_names=successful_tool_names,
            )
            self.root.after(0, self.show_reply, reply, False, True)
            self.speak_text(reply)
        except Exception as error:
            display_error = format_model_error_message(error)
            error_metrics = {
                "fast_path": False,
                "scene_meta": scene_meta,
                "fast_path_meta": fast_path_meta,
                "local_scene_prior": local_scene_prior,
                "local_prompt_hints": local_prompt_hints,
                "forced_tool_plan": forced_tool_plan,
                "response_path": response_path,
                "tool_execution_mode": tool_execution_mode,
                "second_pass_reason": second_pass_reason,
                "selected_tool_names": [_tool_name(tool) for tool in selected_tools],
                "successful_tool_names": successful_tool_names,
                "tool_calls": tool_call_names,
                "tool_results": tool_results,
                "tool_timings": tool_timings,
                "tool_debug_payloads": _extract_tool_debug_payloads(tool_raw_outputs),
                "used_second_pass": used_second_pass,
                "first_model_ms": first_model_ms,
                "first_model_api": first_model_api,
                "tool_total_ms": round(tool_total_ms, 1),
                "second_model_ms": second_model_ms,
                "second_model_api": second_model_api,
                "total_ms": round((time.perf_counter() - request_started_at) * 1000, 1),
                "error": display_error,
                **_build_usage_metric_bundle(first_usage_metrics, second_usage_metrics),
            }
            self.finalize_request_log(request_id, error_metrics)
            self.refresh_runtime_panel(
                request_state=request_state if "request_state" in locals() else None,
                runtime_metrics=error_metrics,
                fast_path_meta=fast_path_meta,
                selected_tool_names=error_metrics["selected_tool_names"],
                successful_tool_names=successful_tool_names,
            )
            self.root.after(0, self.show_reply, f"[运行时错误] {display_error}", True, True)

    def show_reply(self, reply: str, is_error: bool = False, include_decision_summary: bool = False) -> None:
        if self.has_adapter_dashboard and not is_error and not self.chat_history:
            welcome_message = self.get_dashboard_welcome_message()
            if welcome_message:
                reply = welcome_message
        if self._looks_garbled(str(reply)):
            if is_error:
                reply = "请求失败，请重试。"
            else:
                return
        self.status_label.config(text=self.get_idle_status_text())
        self.append_message(reply, "sys" if is_error else "assistant")
        if include_decision_summary:
            decision_summary = self._build_visible_decision_summary_text()
            if decision_summary:
                self.append_message(decision_summary, "decision")
        self.entry.config(state="normal")
        if not is_error:
            self.refresh_adapter_dashboard()

    def get_dashboard_welcome_message(self, request_state: dict | None = None) -> str:
        payload = get_adapter_dashboard_payload(request_state)
        if not isinstance(payload, dict):
            return ""
        welcome_message = str(payload.get("welcome_message", "")).strip()
        if welcome_message:
            return welcome_message
        focus_prompt = str(payload.get("focus_prompt", "")).strip()
        return f"我们先从这个问题开始：{focus_prompt}" if focus_prompt else ""

    def refresh_adapter_dashboard(self, request_state: dict | None = None) -> None:
        if not self.has_adapter_dashboard:
            return
        payload = get_adapter_dashboard_payload(request_state)
        if not isinstance(payload, dict):
            return
        self.adapter_dashboard_payload = payload
        self.root.after(0, lambda payload=payload: self.apply_adapter_dashboard_payload(payload))

    def apply_adapter_dashboard_payload(self, payload: dict | None = None) -> None:
        if not self.has_adapter_dashboard or not isinstance(payload, dict):
            return
        self.dashboard_title_var.set(str(payload.get("title", "")).strip() or "Knowledge Atlas")
        self.dashboard_subtitle_var.set(str(payload.get("subtitle", "")).strip())
        focus_badge = str(payload.get("focus_badge", "")).strip()
        focus_prompt = str(payload.get("focus_prompt", "")).strip()
        summary_lines = payload.get("summary_lines", [])
        if not isinstance(summary_lines, list):
            summary_lines = []
        summary_text = "\n".join(f"- {str(line).strip()}" for line in summary_lines if str(line).strip())
        self.dashboard_focus_badge_var.set(focus_badge or "当前重点")
        self.dashboard_focus_prompt_var.set(focus_prompt or "从一次问题开始，把每轮对话沉淀成结构化知识。")
        self.dashboard_summary_var.set(summary_text or "- 知识库圆盘会按本地沉淀内容的厚度持续变化。")
        if self.dashboard_focus_chip_label:
            has_focus = bool(focus_prompt)
            self.dashboard_focus_chip_label.configure(
                bg="#17324C" if has_focus else "#16202C",
                fg="#A9D3FF" if has_focus else "#7F96AD",
            )
        self.update_dashboard_detail_layout()
        self.draw_adapter_dashboard(payload)

    def render_adapter_dashboard_legend(self, payload: dict | None = None) -> None:
        del payload

    def configure_ui_styles(self) -> None:
        apply_ttk_theme(self.ui_style)

    def update_dashboard_detail_layout(self, width: int | None = None) -> None:
        target_width = width
        if target_width is None and self.dashboard_frame and self.dashboard_frame.winfo_exists():
            target_width = self.dashboard_frame.winfo_width()
        wraplength = max(int(target_width or 0) - 96, 280)
        for widget in (
            self.dashboard_subtitle_label,
            self.dashboard_focus_prompt_label,
            self.dashboard_summary_label,
        ):
            if widget and widget.winfo_exists():
                widget.configure(wraplength=wraplength)

    def draw_adapter_dashboard(self, payload: dict | None = None) -> None:
        if not self.dashboard_canvas or not isinstance(payload, dict):
            return
        colors = GUI_XIANG_THEME["colors"]
        fonts = GUI_XIANG_THEME["fonts"]
        canvas = self.dashboard_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 520)
        height = max(canvas.winfo_height(), 340)
        center_x = width / 2
        center_y = height / 2 - 6
        outer_radius = min(width * 0.28, height * 0.40, 140)
        inner_radius = outer_radius * 0.54
        box = (center_x - outer_radius, center_y - outer_radius, center_x + outer_radius, center_y + outer_radius)
        segments = payload.get("segments", [])
        if not isinstance(segments, list):
            segments = []

        canvas.create_rectangle(0, 0, width, height, fill=colors["bg_base"], outline="")
        canvas.create_oval(
            center_x - outer_radius - 32,
            center_y - outer_radius - 32,
            center_x + outer_radius + 32,
            center_y + outer_radius + 32,
            fill=colors["bg_base"],
            outline="",
        )
        canvas.create_oval(
            center_x - outer_radius - 14,
            center_y - outer_radius - 14,
            center_x + outer_radius + 14,
            center_y + outer_radius + 14,
            fill="",
            outline=colors["border"],
            width=1,
        )
        canvas.create_oval(
            center_x - outer_radius - 6,
            center_y - outer_radius - 6,
            center_x + outer_radius + 6,
            center_y + outer_radius + 6,
            fill=colors["bg_surface"],
            outline=colors["border"],
            width=2,
        )

        for segment in segments:
            if not isinstance(segment, dict):
                continue
            start = float(segment.get("start", 90.0) or 90.0)
            extent = float(segment.get("extent", 0.0) or 0.0)
            if abs(extent) < 0.8:
                continue
            segment_id = str(segment.get("id", "")).strip()
            segment_label = str(segment.get("label", "")).strip()
            segment_tag = f"dashboard_segment::{segment_id}" if segment_id else ""
            tags = (segment_tag, "dashboard_segment") if segment_tag else ()
            segment_color = str(segment.get("color", colors["accent_moonlight"]))
            canvas.create_arc(
                center_x - outer_radius - 10,
                center_y - outer_radius - 10,
                center_x + outer_radius + 10,
                center_y + outer_radius + 10,
                start=start,
                extent=extent,
                style=tk.ARC,
                outline=segment_color,
                width=6,
                tags=tags,
            )
            canvas.create_arc(
                *box,
                start=start,
                extent=extent,
                style=tk.PIESLICE,
                outline=colors["bg_base"],
                width=2,
                fill=segment_color,
                tags=tags,
            )
            if segment_tag:
                canvas.tag_bind(
                    segment_tag,
                    "<Button-1>",
                    lambda _event, top_id=segment_id, top_label=segment_label: self.show_library_browser_for_segment(top_id, top_label),
                )
                canvas.tag_bind(segment_tag, "<Enter>", lambda _event, target=canvas: target.configure(cursor="hand2"))
                canvas.tag_bind(segment_tag, "<Leave>", lambda _event, target=canvas: target.configure(cursor=""))

        canvas.create_oval(
            center_x - inner_radius,
            center_y - inner_radius,
            center_x + inner_radius,
            center_y + inner_radius,
            fill=colors["bg_base"],
            outline=colors["border"],
            width=2,
        )
        canvas.create_oval(
            center_x - inner_radius + 12,
            center_y - inner_radius + 12,
            center_x + inner_radius - 12,
            center_y + inner_radius - 12,
            fill="",
            outline=colors["border"],
            width=1,
        )

        text_radius = inner_radius + (outer_radius - inner_radius) * 0.57
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            start = float(segment.get("start", 90.0) or 90.0)
            extent = float(segment.get("extent", 0.0) or 0.0)
            if abs(extent) < 13:
                continue
            segment_id = str(segment.get("id", "")).strip()
            segment_label = str(segment.get("label", "")).strip()
            segment_tag = f"dashboard_segment::{segment_id}" if segment_id else ""
            tags = (segment_tag, "dashboard_segment_label") if segment_tag else ()
            mid_angle = math.radians(start + extent / 2.0)
            label_x = center_x + math.cos(mid_angle) * text_radius
            label_y = center_y - math.sin(mid_angle) * text_radius
            primary_text = segment_label or str(segment.get("label_text", "")).strip()
            secondary_text = ""
            if abs(extent) >= 54:
                secondary_text = str(segment.get("share_text", "")).strip()
            elif abs(extent) >= 28:
                secondary_text = str(segment.get("value_text", "")).strip()
            label_text = primary_text if not secondary_text else f"{primary_text}\n{secondary_text}"
            font_size = 10
            if abs(extent) < 42:
                font_size = 9
            if abs(extent) < 24:
                font_size = 8
            canvas.create_text(
                label_x,
                label_y,
                text=label_text,
                fill=colors["text_primary"],
                font=("Segoe UI", font_size, "bold"),
                justify="center",
                width=max(int(outer_radius * 0.30), 60),
                tags=tags,
            )
            if segment_tag:
                canvas.tag_bind(
                    segment_tag,
                    "<Button-1>",
                    lambda _event, top_id=segment_id, top_label=segment_label: self.show_library_browser_for_segment(top_id, top_label),
                )
                canvas.tag_bind(segment_tag, "<Enter>", lambda _event, target=canvas: target.configure(cursor="hand2"))
                canvas.tag_bind(segment_tag, "<Leave>", lambda _event, target=canvas: target.configure(cursor=""))

        center_tag = "dashboard_library_center"
        canvas.create_text(
            center_x,
            center_y - 28,
            text=str(payload.get("center_title", "")).strip(),
            fill=colors["text_secondary"],
            font=fonts["body"],
            tags=(center_tag,),
        )
        canvas.create_text(
            center_x,
            center_y + 2,
            text=str(payload.get("center_value", "")).strip(),
            fill=colors["accent_moonlight"],
            font=fonts["h1"],
            tags=(center_tag,),
        )
        canvas.create_text(
            center_x,
            center_y + 30,
            text=str(payload.get("center_subtitle", "")).strip(),
            fill=colors["text_secondary"],
            font=fonts["small"],
            tags=(center_tag,),
        )
        canvas.create_text(
            center_x,
            height - 18,
            text="点击扇区进入该类目的结构化知识目录",
            fill=colors["text_secondary"],
            font=fonts["small"],
            tags=(center_tag,),
        )
        canvas.tag_bind(center_tag, "<Button-1>", lambda _event: self.show_library_browser_for_segment("", "Knowledge Library"))
        canvas.tag_bind(center_tag, "<Enter>", lambda _event, target=canvas: target.configure(cursor="hand2"))
        canvas.tag_bind(center_tag, "<Leave>", lambda _event, target=canvas: target.configure(cursor=""))

    def ensure_library_browser_window(self) -> None:
        if self.library_browser_window and self.library_browser_window.winfo_exists():
            return

        self.configure_ui_styles()
        self.library_browser_window = tk.Toplevel(self.root)
        self.library_browser_window.title("Knowledge Browser")
        self.library_browser_window.geometry("1080x720")
        self.library_browser_window.minsize(860, 560)
        self.library_browser_window.configure(bg="#09111B")
        self.library_browser_window.protocol("WM_DELETE_WINDOW", self.close_library_browser_window)
        self.library_preview_meta_var.set("选择左侧目录或文档后，这里会显示类型、路径和内容预览。")

        header = tk.Frame(
            self.library_browser_window,
            bg="#0E1726",
            highlightthickness=1,
            highlightbackground="#223448",
        )
        header.pack(fill=tk.X, padx=14, pady=(14, 10))
        header_top = tk.Frame(header, bg="#0E1726")
        header_top.pack(fill=tk.X, padx=14, pady=(14, 8))
        tk.Label(
            header_top,
            textvariable=self.library_browser_title_var,
            bg="#0E1726",
            fg="#F8FAFC",
            font=("Segoe UI", 15, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            header_top,
            text="从大类下钻到子类、文档与具体内容",
            bg="#0E1726",
            fg="#6F859B",
            font=("Segoe UI", 8),
            anchor="e",
        ).pack(side=tk.RIGHT, padx=(12, 0))

        path_shell = tk.Frame(
            header,
            bg="#0A1320",
            highlightthickness=1,
            highlightbackground="#1D3044",
        )
        path_shell.pack(fill=tk.X, padx=14, pady=(0, 14))
        tk.Label(
            path_shell,
            text="ROOT",
            bg="#0A1320",
            fg="#7F96AD",
            font=("Segoe UI", 8, "bold"),
        ).pack(side=tk.LEFT, padx=(10, 8), pady=8)
        tk.Label(
            path_shell,
            textvariable=self.library_browser_path_var,
            bg="#0A1320",
            fg="#7F96AD",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10), pady=8)

        toolbar = tk.Frame(self.library_browser_window, bg="#09111B")
        toolbar.pack(fill=tk.X, padx=14, pady=(0, 10))
        tk.Button(
            toolbar,
            text="打开所选",
            bg="#2563EB",
            fg="#F8FAFC",
            bd=0,
            activebackground="#1D4ED8",
            activeforeground="#F8FAFC",
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.open_selected_library_item,
        ).pack(side=tk.LEFT)
        tk.Button(
            toolbar,
            text="打开目录",
            bg="#162334",
            fg="#D5E2F0",
            bd=0,
            activebackground="#203248",
            activeforeground="#F8FAFC",
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.open_library_root_path,
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            toolbar,
            text="刷新",
            bg="#162334",
            fg="#D5E2F0",
            bd=0,
            activebackground="#203248",
            activeforeground="#F8FAFC",
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.refresh_library_browser,
        ).pack(side=tk.LEFT, padx=(8, 0))

        self.library_upgrade_button = tk.Button(
            toolbar,
            text="KB Structure Upgrade",
            bg="#17304A",
            fg="#D6ECFF",
            bd=0,
            activebackground="#214566",
            activeforeground="#FFFFFF",
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.upgrade_library_structure_from_browser,
        )
        self.library_upgrade_button.pack(side=tk.LEFT, padx=(8, 0))
        if not self._library_supports_structure_upgrade():
            self.library_upgrade_button.config(state="disabled")

        tk.Button(
            toolbar,
            text="启动B站桥接",
            bg="#162334",
            fg="#D5E2F0",
            bd=0,
            activebackground="#203248",
            activeforeground="#F8FAFC",
            padx=14,
            pady=7,
            cursor="hand2",
            command=self.start_bili_bridge_from_library,
        ).pack(side=tk.LEFT, padx=(8, 0))

        body = tk.PanedWindow(
            self.library_browser_window,
            orient=tk.HORIZONTAL,
            sashwidth=8,
            sashrelief=tk.FLAT,
            showhandle=False,
            bg="#09111B",
        )
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 10))

        tree_container = tk.Frame(body, bg="#0E1726", highlightthickness=1, highlightbackground="#223448")
        preview_container = tk.Frame(body, bg="#0E1726", highlightthickness=1, highlightbackground="#223448")
        body.add(tree_container, minsize=280)
        body.add(preview_container, minsize=420)

        tree_header_row = tk.Frame(tree_container, bg="#0E1726")
        tree_header_row.pack(fill=tk.X, padx=12, pady=(12, 6))
        tk.Label(
            tree_header_row,
            text="目录树",
            bg="#0E1726",
            fg="#DCE8F5",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        tk.Label(
            tree_header_row,
            text="单击预览，双击打开",
            bg="#0E1726",
            fg="#7F96AD",
            font=("Segoe UI", 8),
            anchor="e",
        ).pack(side=tk.RIGHT)
        tk.Label(
            tree_container,
            text="点击任意节点即可查看层级关系与对应文件。",
            bg="#0E1726",
            fg="#6F859B",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=(0, 8))

        tree_frame = tk.Frame(tree_container, bg="#0E1726")
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        tree_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, style="Knowledge.Vertical.TScrollbar")
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.library_tree = ttk.Treeview(
            tree_frame,
            show="tree",
            yscrollcommand=tree_scroll.set,
            selectmode="browse",
            style="Knowledge.Treeview",
        )
        self.library_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.config(command=self.library_tree.yview)
        self.library_tree.bind("<<TreeviewSelect>>", self.on_library_tree_select)
        self.library_tree.bind("<Double-1>", self.on_library_tree_open)
        self.library_tree.bind("<Return>", self.on_library_tree_open)

        preview_header_row = tk.Frame(preview_container, bg="#0E1726")
        preview_header_row.pack(fill=tk.X, padx=12, pady=(12, 4))
        tk.Label(
            preview_header_row,
            text="内容预览",
            bg="#0E1726",
            fg="#DCE8F5",
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        tk.Label(
            preview_header_row,
            text="适合直接阅读的文件会在右侧展开",
            bg="#0E1726",
            fg="#7F96AD",
            font=("Segoe UI", 8),
            anchor="e",
        ).pack(side=tk.RIGHT)

        tk.Label(
            preview_container,
            textvariable=self.library_preview_meta_var,
            bg="#0E1726",
            fg="#7F96AD",
            font=("Segoe UI", 8),
            anchor="w",
            justify="left",
        ).pack(fill=tk.X, padx=12, pady=(0, 8))

        preview_frame = tk.Frame(preview_container, bg="#0E1726")
        preview_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        preview_scroll = ttk.Scrollbar(preview_frame, orient=tk.VERTICAL, style="Knowledge.Vertical.TScrollbar")
        preview_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.library_preview_text = tk.Text(
            preview_frame,
            wrap=tk.WORD,
            state="disabled",
            bg="#0A1320",
            fg="#E6EEF7",
            insertbackground="#E6EEF7",
            font=("Segoe UI", 10),
            bd=0,
            padx=14,
            pady=14,
            yscrollcommand=preview_scroll.set,
        )
        self.library_preview_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        preview_scroll.config(command=self.library_preview_text.yview)

        status_bar = tk.Frame(self.library_browser_window, bg="#09111B")
        status_bar.pack(fill=tk.X, padx=14, pady=(0, 14))
        status = tk.Label(
            status_bar,
            textvariable=self.library_browser_status_var,
            bg="#09111B",
            fg="#7F96AD",
            font=("Segoe UI", 8),
            anchor="w",
        )
        status.pack(fill=tk.X)
        self._sanitize_widget_texts(self.library_browser_window)

    def close_library_browser_window(self) -> None:
        if self.library_browser_window and self.library_browser_window.winfo_exists():
            self.library_browser_window.destroy()
        self.library_browser_window = None
        self.library_tree = None
        self.library_preview_text = None
        self.library_browser_item_map = {}

    def show_library_browser_for_segment(self, top_id: str = "", top_label: str = "") -> None:
        payload = get_adapter_library_browser_payload(top_id=top_id, request_state=get_request_state_snapshot())
        if not isinstance(payload, dict):
            self.status_label.config(text="未能读取这个类目的知识库目录")
            return

        self.ensure_library_browser_window()
        if not self.library_browser_window:
            return

        self.library_browser_payload = payload
        self.library_browser_top_id = str(payload.get("top_id", top_id) or top_id).strip()
        root_label = str(payload.get("root_label", "")).strip() or top_label or "Knowledge Library"
        self.library_browser_title_var.set(f"{root_label} · 知识库浏览")
        self.library_browser_path_var.set(str(payload.get("root_path", "")).strip())
        self.library_preview_meta_var.set("从左侧选择目录或文档，右侧会同步显示预览与路径。")
        self.library_browser_status_var.set("双击文件可用系统默认应用打开；单击可在右侧预览。")
        self.populate_library_browser_tree(payload)
        self.library_browser_window.deiconify()
        self.library_browser_window.lift()
        self.library_browser_window.focus_force()

    def populate_library_browser_tree(self, payload: dict | None = None) -> None:
        if not self.library_tree:
            return
        self.library_tree.delete(*self.library_tree.get_children())
        self.library_browser_item_map = {}

        data = payload if isinstance(payload, dict) else {}
        tree = data.get("tree")
        if not isinstance(tree, dict):
            self.library_preview_meta_var.set("当前类目还没有可浏览的结构化目录。")
            self.set_library_preview_text("当前类目还没有可浏览的目录。")
            return

        root_node = dict(tree)
        if str(data.get("root_label", "")).strip():
            root_node["label"] = str(data.get("root_label", "")).strip()
        root_item = self.insert_library_tree_node("", root_node, is_root=True)
        self.library_tree.item(root_item, open=True)
        children = self.library_tree.get_children(root_item)
        if children:
            self.library_tree.selection_set(children[0])
            self.library_tree.focus(children[0])
            self.update_library_preview(children[0])
        else:
            self.library_tree.selection_set(root_item)
            self.library_tree.focus(root_item)
            self.update_library_preview(root_item)

    def insert_library_tree_node(self, parent: str, node: dict, *, is_root: bool = False) -> str:
        if not self.library_tree:
            return ""
        label = str(node.get("label", "")).strip() or str(node.get("title", "")).strip() or "Untitled"
        kind = str(node.get("kind", "directory")).strip()
        if not is_root and kind == "directory":
            label = f"目录  {label}"
        if not is_root and kind == "file":
            label = f"文档  {str(node.get('title', label)).strip()}"
        item_id = self.library_tree.insert(parent, tk.END, text=label, open=is_root)
        self.library_browser_item_map[item_id] = dict(node)
        children = node.get("children", [])
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    self.insert_library_tree_node(item_id, child)
        return item_id

    def format_byte_size(self, size: int) -> str:
        value = float(max(size, 0))
        units = ("B", "KB", "MB", "GB")
        unit = units[0]
        for candidate in units:
            unit = candidate
            if value < 1024 or candidate == units[-1]:
                break
            value /= 1024
        if unit == "B":
            return f"{int(value)} {unit}"
        return f"{value:.1f} {unit}"

    def on_library_tree_select(self, _event=None) -> None:
        if not self.library_tree:
            return
        selection = self.library_tree.selection()
        if not selection:
            return
        self.update_library_preview(selection[0])

    def on_library_tree_open(self, _event=None) -> None:
        if not self.library_tree:
            return
        selection = self.library_tree.selection()
        if not selection:
            return
        item_id = selection[0]
        node = self.library_browser_item_map.get(item_id, {})
        if str(node.get("kind", "")).strip() == "file":
            self.open_selected_library_item()
            return
        current = bool(self.library_tree.item(item_id, "open"))
        self.library_tree.item(item_id, open=not current)

    def read_library_file_preview(self, path_text: str, limit: int = 8000) -> str:
        path = Path(path_text)
        if not path.exists():
            return f"路径不存在：{path}"
        if path.is_dir():
            children = sorted(list(path.iterdir()), key=lambda item: (0 if item.is_dir() else 1, item.name.lower()))
            dir_count = sum(1 for item in children if item.is_dir())
            file_count = sum(1 for item in children if item.is_file())
            lines = [
                f"目录：{path.name}",
                f"路径：{path}",
                "",
                f"包含 {dir_count} 个子目录，{file_count} 个文件。",
            ]
            if children:
                lines.append("")
                lines.append("下级条目：")
                for child in children[:40]:
                    kind = "目录" if child.is_dir() else "文件"
                    lines.append(f"- {kind} · {child.name}")
            return "\n".join(lines).strip()

        suffix = path.suffix.lower()
        if suffix not in {".md", ".txt", ".markdown", ".json", ".csv", ".py", ".html", ".htm", ".yaml", ".yml"}:
            return "\n".join(
                [
                    f"文件：{path.name}",
                    f"路径：{path}",
                    "",
                    "这个文件类型不适合内嵌预览，双击或点击“打开所选”可用系统默认应用打开。",
                ]
            ).strip()

        text = ""
        for encoding in ("utf-8", "utf-8-sig", "gb18030", "utf-16"):
            try:
                text = path.read_text(encoding=encoding)
                break
            except Exception:
                continue
        if not text:
            return f"文件：{path.name}\n路径：{path}\n\n预览失败，但仍可直接打开文件。"
        preview = text[:limit]
        if len(text) > limit:
            preview = preview.rstrip() + "\n\n...[preview truncated]"
        return f"文件：{path.name}\n路径：{path}\n\n{preview}".strip()

    def set_library_preview_text(self, text: str) -> None:
        if not self.library_preview_text:
            return
        self.library_preview_text.config(state="normal")
        self.library_preview_text.delete("1.0", tk.END)
        self.library_preview_text.insert(tk.END, str(text or "").strip())
        self.library_preview_text.config(state="disabled")

    def update_library_preview(self, item_id: str) -> None:
        node = self.library_browser_item_map.get(item_id, {})
        path_text = str(node.get("path", "")).strip()
        kind = str(node.get("kind", "")).strip()
        label = str(node.get("label", node.get("title", ""))).strip()
        if not path_text:
            self.library_preview_meta_var.set("当前条目没有可读取路径。")
            self.set_library_preview_text(label or "未找到条目路径。")
            return
        preview = self.read_library_file_preview(path_text)
        path_obj = Path(path_text)
        kind_text = "目录" if kind == "directory" else "文件"
        detail_parts = [kind_text]
        if path_obj.exists():
            if path_obj.is_file():
                suffix = path_obj.suffix.lower().lstrip(".")
                if suffix:
                    detail_parts.append(suffix.upper())
                try:
                    detail_parts.append(self.format_byte_size(path_obj.stat().st_size))
                except Exception:
                    pass
            elif path_obj.is_dir():
                try:
                    detail_parts.append(f"{len(list(path_obj.iterdir()))} 项")
                except Exception:
                    pass
        self.library_preview_meta_var.set(
            f"{label or path_obj.name} · {' · '.join(detail_parts)}\n{path_text}"
        )
        self.library_browser_status_var.set(
            f"当前选中：{label or path_obj.name} | {kind_text}"
        )
        self.set_library_preview_text(preview)

    def get_selected_library_node(self) -> dict | None:
        if not self.library_tree:
            return None
        selection = self.library_tree.selection()
        if not selection:
            return None
        return self.library_browser_item_map.get(selection[0])

    def open_path_with_default_app(self, path_text: str, status_callback=None) -> None:
        clean_path = str(path_text or "").strip()
        status_setter = status_callback or self.library_browser_status_var.set
        if not clean_path:
            status_setter("没有可打开的路径。")
            return
        try:
            if os.name == "nt" and hasattr(os, "startfile"):
                os.startfile(clean_path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", clean_path])
            else:
                subprocess.Popen(["xdg-open", clean_path])
            status_setter(f"已打开：{clean_path}")
        except Exception as error:
            status_setter(f"打开失败：{error}")

    def open_selected_library_item(self) -> None:
        node = self.get_selected_library_node()
        if not isinstance(node, dict):
            self.library_browser_status_var.set("请先在左侧选择一个文件或目录。")
            return
        self.open_path_with_default_app(str(node.get("path", "")))

    def open_library_root_path(self) -> None:
        self.open_path_with_default_app(self.library_browser_path_var.get())

    def _bili_bridge_root_candidates(self) -> list[Path]:
        candidates: list[Path] = []
        env_value = str(os.environ.get(BILI_BRIDGE_DIR_ENV, "")).strip()
        if env_value:
            candidates.append(Path(env_value))
        candidates.append(Path.home() / "Desktop" / "MIND" / "mind-agent-bili-bridge")
        candidates.append(Path(r"C:\Users\Fog\Desktop\MIND\mind-agent-bili-bridge"))

        unique: list[Path] = []
        seen: set[str] = set()
        for item in candidates:
            key = str(item).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    def _resolve_bili_bridge_root(self) -> Path | None:
        for candidate in self._bili_bridge_root_candidates():
            if (candidate / "package.json").exists() and (candidate / "server" / "index.js").exists():
                return candidate
        return None

    def _check_bili_bridge_health(self, timeout: float = 1.2) -> tuple[bool, str]:
        try:
            response = requests.get(BILI_BRIDGE_HEALTH_URL, timeout=timeout)
            if 200 <= int(response.status_code) < 400:
                return True, f"桥接服务已在线：{BILI_BRIDGE_HEALTH_URL}"
            return False, f"桥接服务响应异常：HTTP {response.status_code}"
        except Exception as error:
            return False, str(error)

    def _set_library_status_safe(self, text: str) -> None:
        message = str(text or "").strip()
        if not message:
            return
        try:
            self.root.after(0, lambda: self.library_browser_status_var.set(message))
        except Exception:
            pass

    def _library_supports_structure_upgrade(self) -> bool:
        return bool(loaded_skills_module and hasattr(loaded_skills_module, "upgrade_knowledge_library_structure"))

    def _set_library_upgrade_button_state(self, *, enabled: bool, text: str = "") -> None:
        def _apply() -> None:
            if not self.library_upgrade_button or not self.library_upgrade_button.winfo_exists():
                return
            self.library_upgrade_button.config(state="normal" if enabled else "disabled")
            if text:
                self.library_upgrade_button.config(text=text)

        try:
            self.root.after(0, _apply)
        except Exception:
            pass

    def _show_library_upgrade_report_preview(self, report_path: str, summary_text: str) -> None:
        clean_path = str(report_path or "").strip()
        if clean_path:
            preview_text = self.read_library_file_preview(clean_path, limit=12000)
            meta_text = f"Health Report | {clean_path}"
        else:
            preview_text = "No health report file generated."
            meta_text = "Health Report | (missing)"

        final_preview = summary_text.strip()
        if preview_text.strip():
            final_preview = f"{final_preview}\n\n{preview_text.strip()}".strip()

        def _apply() -> None:
            self.library_preview_meta_var.set(meta_text)
            self.set_library_preview_text(final_preview)

        try:
            self.root.after(0, _apply)
        except Exception:
            pass

    def upgrade_library_structure_from_browser(self) -> None:
        if not self._library_supports_structure_upgrade():
            self._set_library_status_safe("当前适配器未提供知识库结构升级能力。")
            return

        self._set_library_status_safe("正在执行知识库结构升级（元数据回填 + 索引重建 + 体检）...")
        self._set_library_upgrade_button_state(enabled=False, text="Upgrading...")

        def _worker() -> None:
            try:
                upgrade_fn = getattr(loaded_skills_module, "upgrade_knowledge_library_structure", None)
                if not callable(upgrade_fn):
                    raise RuntimeError("upgrade_knowledge_library_structure is unavailable")

                result = upgrade_fn(run_health_scan=True, adapter_dir=args.adapter_dir)
                if not isinstance(result, dict):
                    raise RuntimeError("upgrade returned invalid result")

                backfill = result.get("backfill", {}) if isinstance(result.get("backfill"), dict) else {}
                index = result.get("index", {}) if isinstance(result.get("index"), dict) else {}
                health = result.get("health", {}) if isinstance(result.get("health"), dict) else {}

                updated_files = int(backfill.get("updated_files", 0) or 0)
                entry_count = int(index.get("entry_count", 0) or 0)
                issues_total = int(health.get("issues_total", 0) or 0)
                report_path = str(health.get("report_path", "") or result.get("report_path", "")).strip()
                summary_text = (
                    f"知识库升级完成：回填 {updated_files}，索引 {entry_count}，健康问题 {issues_total}。"
                    + (f" 报告：{report_path}" if report_path else "")
                )

                self._set_library_status_safe(summary_text)
                self._show_library_upgrade_report_preview(report_path, summary_text)
                try:
                    self.root.after(0, self.refresh_library_browser)
                except Exception:
                    pass
            except Exception as error:
                self._set_library_status_safe(f"知识库升级失败：{error}")
            finally:
                self._set_library_upgrade_button_state(
                    enabled=self._library_supports_structure_upgrade(),
                    text="KB Structure Upgrade",
                )

        threading.Thread(target=_worker, daemon=True).start()

    def start_bili_bridge_from_library(self) -> None:
        self._set_library_status_safe("正在检查 B 站桥接服务状态...")

        def _worker() -> None:
            ready, detail = self._check_bili_bridge_health(timeout=1.0)
            if ready:
                self._set_library_status_safe(detail)
                return

            bridge_root = self._resolve_bili_bridge_root()
            if bridge_root is None:
                self._set_library_status_safe("未找到 mind-agent-bili-bridge 目录，请检查桌面路径。")
                return

            npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
            if not npm_cmd:
                fallback = Path(r"C:\Program Files\nodejs\npm.cmd")
                if fallback.exists():
                    npm_cmd = str(fallback)
            if not npm_cmd:
                self._set_library_status_safe("未找到 npm，请先安装 Node.js 或修复 PATH。")
                return

            popen_kwargs = {"cwd": str(bridge_root)}
            popen_kwargs.update(project_config.get_hidden_subprocess_kwargs())
            popen_kwargs["stdout"] = subprocess.DEVNULL
            popen_kwargs["stderr"] = subprocess.DEVNULL
            try:
                subprocess.Popen([str(npm_cmd), "run", "server"], **popen_kwargs)
            except Exception as error:
                self._set_library_status_safe(f"启动桥接失败：{error}")
                return

            for _ in range(24):
                ok, _detail = self._check_bili_bridge_health(timeout=1.0)
                if ok:
                    self._set_library_status_safe(f"桥接服务启动成功：{BILI_BRIDGE_HEALTH_URL}")
                    return
                time.sleep(0.5)
            self._set_library_status_safe("桥接进程已尝试启动，但健康检查超时。")

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_library_browser(self) -> None:
        self.show_library_browser_for_segment(self.library_browser_top_id)

    def ensure_debug_window(self) -> None:
        if self.debug_window and self.debug_window.winfo_exists():
            return

        self.debug_window = tk.Toplevel(self.root)
        self.debug_window.title("Nexus AI 调试窗")
        self.debug_window.geometry("520x360")
        self.debug_window.title("Nexus AI 调试窗")
        self.debug_window.configure(bg="#111111")
        self.debug_window.attributes("-topmost", True)
        self.debug_window.protocol("WM_DELETE_WINDOW", self.hide_debug_window)

        header = tk.Frame(self.debug_window, bg="#111111")
        header.pack(fill=tk.X, padx=10, pady=(8, 4))
        tk.Label(
            header,
            text="运行时调试信息",
            bg="#111111",
            fg="#E0E0E0",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        actions = tk.Frame(header, bg="#111111")
        actions.pack(side=tk.RIGHT)
        self.debug_visualize_button = tk.Button(
            actions,
            text="数据可视化",
            bg="#17304A",
            fg="#D6ECFF",
            activebackground="#214566",
            activeforeground="#FFFFFF",
            bd=0,
            cursor="hand2",
            padx=10,
            command=self.render_request_dashboard_from_debug_window,
        )
        self.debug_visualize_button.pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(
            actions,
            text="隐藏",
            bg="#1E1E1E",
            fg="#B0BEC5",
            bd=0,
            cursor="hand2",
            command=self.hide_debug_window,
        ).pack(side=tk.RIGHT)
        tk.Label(
            self.debug_window,
            textvariable=self.debug_status_var,
            bg="#111111",
            fg="#8FA3B8",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill=tk.X, padx=12, pady=(0, 6))

        self.debug_text_widget = tk.Text(
            self.debug_window,
            wrap=tk.WORD,
            state="disabled",
            bg="#111111",
            fg="#D8DEE9",
            insertbackground="#D8DEE9",
            font=("Consolas", 9),
            bd=0,
            padx=10,
            pady=8,
        )
        self.debug_text_widget.tag_configure("debug_heading", foreground="#E0E0E0", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_local_heading", foreground="#4FC3F7", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_ai_heading", foreground="#FFD54F", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_local_highlight", foreground="#81D4FA", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_ai_highlight", foreground="#FFE082", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_tool_highlight", foreground="#FFAB91", font=("Consolas", 9, "bold"))
        self.debug_text_widget.tag_configure("debug_muted", foreground="#90A4AE")
        self.debug_text_widget.tag_configure("debug_hint", foreground="#B0BEC5", font=("Consolas", 9, "italic"))
        self.debug_text_widget.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self._sanitize_widget_texts(self.debug_window)

    def set_debug_status(self, text: str) -> None:
        value = str(text or "").strip()
        replacements = {
            "姝ｅ湪鐢熸垚鏈€杩戣姹傜殑鏁版嵁鍙鍖?..": "正在生成最近请求的数据可视化...",
            "宸茬敓鎴愬苟鎵撳紑锛": "已生成并打开：",
            "鏁版嵁鍙鍖栫敓鎴愬け璐ワ細": "数据可视化生成失败：",
            "鎵撳紑澶辫触锛": "打开失败：",
            "宸叉墦寮€锛": "已打开：",
            "娌℃湁鍙墦寮€鐨勮矾寰勩€?": "没有可打开的路径。",
        }
        for bad, good in replacements.items():
            if bad in value:
                value = value.replace(bad, good)
        if self._looks_garbled(value):
            value = "调试状态已更新"
        self.debug_status_var.set(value)

    def render_request_dashboard_from_debug_window(self) -> None:
        self.ensure_debug_window()
        if self.debug_visualize_button and self.debug_visualize_button.winfo_exists():
            self.debug_visualize_button.config(state="disabled")
        self.set_debug_status("正在生成最近请求的数据可视化...")
        threading.Thread(target=self._render_request_dashboard_worker, daemon=True).start()

    def _render_request_dashboard_worker(self) -> None:
        script_path = project_config.project_path("scripts", "render_recent_request_dashboard.py")
        log_file = self.get_log_file_path()
        command = [
            str(sys.executable or "python"),
            script_path,
            "--log-file",
            log_file,
            "--tail",
            "12",
        ]
        run_kwargs = {
            "cwd": project_config.PROJECT_DIR,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 90,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW")

        try:
            completed = subprocess.run(command, **run_kwargs)
            if completed.returncode != 0:
                error_text = (
                    str(completed.stderr or "").strip()
                    or str(completed.stdout or "").strip()
                    or f"dashboard render failed with exit code {completed.returncode}"
                )
                raise RuntimeError(error_text)

            output_text = str(completed.stdout or "").strip()
            if not output_text:
                raise RuntimeError("dashboard render returned no output")
            summary = json.loads(output_text)
            output_png = str(summary.get("output_png", "") or "").strip()
            if not output_png:
                raise RuntimeError("dashboard output path missing")
            if not os.path.isabs(output_png):
                output_png = project_config.resolve_path(output_png)
            output_png = str(Path(output_png).resolve())
            self.debug_last_dashboard_path = output_png

            token_breakdown = summary.get("token_source_breakdown", {})
            used_estimates = False
            if isinstance(token_breakdown, dict):
                used_estimates = any(str(key).startswith("estimated") for key in token_breakdown)

            def _finish_success() -> None:
                self.set_debug_status(
                    f"已生成并打开：{Path(output_png).name}"
                    + ("（当前包含估算 token）" if used_estimates else "")
                )
                if self.debug_visualize_button and self.debug_visualize_button.winfo_exists():
                    self.debug_visualize_button.config(state="normal")
                self.open_path_with_default_app(output_png, status_callback=self.set_debug_status)

            self.root.after(0, _finish_success)
        except Exception as error:
            def _finish_error() -> None:
                self.set_debug_status(f"数据可视化生成失败：{error}")
                if self.debug_visualize_button and self.debug_visualize_button.winfo_exists():
                    self.debug_visualize_button.config(state="normal")

            self.root.after(0, _finish_error)

    def hide_debug_window(self) -> None:
        self.debug_window_visible = False
        if self.debug_window and self.debug_window.winfo_exists():
            self.debug_window.withdraw()

    def show_debug_window(self) -> None:
        self.ensure_debug_window()
        self.debug_window_visible = True
        if self.debug_window and self.debug_window.winfo_exists():
            self.debug_window.deiconify()
            self.debug_window.lift()

    def toggle_debug_window(self) -> None:
        if self.debug_window_visible and self.debug_window and self.debug_window.winfo_exists():
            self.hide_debug_window()
        else:
            self.show_debug_window()

    def update_debug_window(
        self,
        *,
        panel_payload: dict | None = None,
        runtime_metrics: dict | None = None,
        fast_path_meta: dict | None = None,
        selected_tool_names: list[str] | None = None,
        successful_tool_names: list[str] | None = None,
    ) -> None:
        debug_text = build_runtime_debug_text_v2(
            panel_payload=panel_payload,
            runtime_metrics=runtime_metrics,
            fast_path_meta=fast_path_meta,
            selected_tool_names=selected_tool_names,
            successful_tool_names=successful_tool_names,
        )

        def _apply() -> None:
            self.ensure_debug_window()
            if not self.debug_text_widget:
                return
            self.debug_text_widget.config(state="normal")
            self.debug_text_widget.delete("1.0", tk.END)
            debug_lines = debug_text.splitlines()
            for index, line in enumerate(debug_lines):
                tag = _classify_debug_line_tag(line)
                if tag:
                    self.debug_text_widget.insert(tk.END, line, tag)
                else:
                    self.debug_text_widget.insert(tk.END, line)
                if index < len(debug_lines) - 1:
                    self.debug_text_widget.insert(tk.END, "\n")
            self.debug_text_widget.config(state="disabled")
            if self.debug_window_visible and self.debug_window and self.debug_window.winfo_exists():
                self.debug_window.deiconify()
                self.debug_window.lift()

        self.root.after(0, _apply)

    def apply_runtime_panel_payload(self, payload: dict | None = None) -> None:
        data = payload if isinstance(payload, dict) else {}
        default_image = "未启用视觉" if not self.enable_vision else "等待本轮附图"
        self.runtime_panel_vars["image"].set(str(data.get("image_text", default_image)))
        self.runtime_panel_vars["scene"].set(str(data.get("scene_text", "等待当前场景判断")))
        self.runtime_panel_vars["evidence"].set(str(data.get("evidence_text", "等待本轮请求")))
        self.runtime_panel_vars["response_confidence"].set(
            str(data.get("response_confidence_text", data.get("confidence_text", "等待本轮请求")))
        )
        self.runtime_panel_vars["local_confidence"].set(str(data.get("local_confidence_text", "等待本轮请求")))

        def _level_color(level_name: str) -> str:
            return {
                "high": "#00E676",
                "medium": "#FFD54F",
                "low": "#FF8A80",
                "none": "#7F8C8D",
            }.get(str(level_name or "").strip().lower(), "#FFD54F")

        response_level = str(data.get("response_confidence_level", data.get("confidence_level", "medium"))).strip().lower()
        local_level = str(data.get("local_confidence_level", "none")).strip().lower()
        if self.runtime_response_confidence_value is not None:
            self.runtime_response_confidence_value.config(fg=_level_color(response_level))
        if self.runtime_local_confidence_value is not None:
            self.runtime_local_confidence_value.config(fg=_level_color(local_level))

    def refresh_runtime_panel(
        self,
        *,
        request_state: dict | None = None,
        runtime_metrics: dict | None = None,
        fast_path_meta: dict | None = None,
        selected_tool_names: list[str] | None = None,
        successful_tool_names: list[str] | None = None,
    ) -> None:
        payload = build_runtime_panel_payload(
            user_text=self.get_latest_user_text(),
            request_state=request_state,
            runtime_metrics=runtime_metrics,
            fast_path_meta=fast_path_meta,
            selected_tool_names=selected_tool_names,
            successful_tool_names=successful_tool_names,
            image_attached=bool(self.last_vision_attached),
            vision_enabled=bool(self.enable_vision),
            vision_error=str(self.last_vision_error or ""),
            enable_session_summary=bool(self.enable_session_summary),
        )
        self.latest_panel_payload = dict(payload)
        self.latest_runtime_metrics = dict(runtime_metrics or {})
        self.latest_fast_path_meta = dict(fast_path_meta or {})
        self.latest_selected_tool_names = list(selected_tool_names or [])
        self.latest_successful_tool_names = list(successful_tool_names or [])
        self.root.after(0, lambda payload=payload: self.apply_runtime_panel_payload(payload))
        self.update_debug_window(
            panel_payload=payload,
            runtime_metrics=runtime_metrics,
            fast_path_meta=fast_path_meta,
            selected_tool_names=selected_tool_names,
            successful_tool_names=successful_tool_names,
        )

    def _compact_message_text(self, text: str, tag: str = "") -> str:
        normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        compact_lines: list[str] = []
        previous_blank = False
        for raw_line in normalized.split("\n"):
            line = raw_line.rstrip()
            is_blank = not line.strip()
            if is_blank:
                if tag in {"assistant", "sys"}:
                    continue
                if previous_blank:
                    continue
                compact_lines.append("")
                previous_blank = True
                continue
            compact_lines.append(line)
            previous_blank = False
        return "\n".join(compact_lines).strip()

    def _is_runtime_mode_note(self, text: str) -> bool:
        content = str(text or "").strip()
        return content.count("=") >= 3 and content.count("|") >= 2 and "\n" not in content

    def _looks_garbled(self, text: str) -> bool:
        clean = str(text or "").strip()
        if not clean:
            return False
        markers = ("銆", "锛", "鏄", "鍦", "璇", "闄", "鍙", "璋", "绛", "鏈", "瀵", "瘽", "绐", "灏")
        return any(marker in clean for marker in markers)

    def _sanitize_widget_texts(self, root: tk.Widget) -> None:
        replacements = {
            "璋冭瘯": "调试",
            "鍚姩涓?..": "启动中...",
            "鍙戦€?": "发送",
            "褰撳墠寮曞闂": "当前引导问题",
            "Nexus AI 璋冭瘯绐?": "Nexus AI 调试窗",
            "杩愯鏃惰皟璇曚俊鎭?": "运行时调试信息",
            "鏁版嵁鍙鍖?": "数据可视化",
            "闅愯棌": "隐藏",
            "鎵撳紑鎵€": "打开所选",
            "鎵撳紑鐩綍": "打开目录",
            "鍒锋柊": "刷新",
            "鐩綍鏍": "目录树",
            "鍗曞嚮棰勮": "单击预览，双击打开",
        }

        def _walk(widget: tk.Widget) -> None:
            try:
                raw_text = str(widget.cget("text"))
            except Exception:
                raw_text = ""
            if raw_text:
                replaced = False
                for bad, good in replacements.items():
                    if bad in raw_text:
                        try:
                            widget.config(text=good)
                        except Exception:
                            pass
                        replaced = True
                        break
                if not replaced and self._looks_garbled(raw_text):
                    try:
                        widget.config(text="")
                    except Exception:
                        pass
            for child in widget.winfo_children():
                _walk(child)

        _walk(root)

    def append_message(self, text: str, tag: str) -> None:
        colors = GUI_XIANG_THEME["colors"]
        fonts = GUI_XIANG_THEME["fonts"]
        compact_text = self._compact_message_text(text, tag)
        if not compact_text:
            return
        if tag == "sys" and self._looks_garbled(compact_text):
            return

        self.chat_display.tag_configure(
            "user",
            justify="right",
            foreground="#FFF9FD",
            font=fonts["body"],
            lmargin1=72,
            lmargin2=72,
            rmargin=8,
            spacing1=4,
            spacing3=4,
        )
        self.chat_display.tag_configure(
            "assistant",
            justify="left",
            foreground="#FFDDEE",
            font=fonts["body"],
            lmargin1=8,
            lmargin2=8,
            rmargin=72,
            spacing1=4,
            spacing3=4,
        )
        self.chat_display.tag_configure(
            "sys",
            justify="center",
            foreground=colors["text_secondary"],
            font=fonts["small"],
            lmargin1=24,
            lmargin2=24,
            rmargin=24,
            spacing1=4,
            spacing3=4,
        )
        self.chat_display.tag_configure(
            "decision",
            justify="left",
            foreground="#9AD1FF",
            font=fonts["small"],
            lmargin1=24,
            lmargin2=24,
            rmargin=24,
            spacing1=2,
            spacing3=4,
        )

        self.chat_display.config(state="normal")
        if self.chat_display.index("end-1c") != "1.0":
            self.chat_display.insert(tk.END, "\n")
        self.chat_display.insert(tk.END, compact_text, tag)
        self.chat_display.see(tk.END)
        self.chat_display.config(state="disabled")

    def _build_visible_decision_summary_text(self) -> str:
        panel = self.latest_panel_payload if isinstance(self.latest_panel_payload, dict) else {}
        metrics = self.latest_runtime_metrics if isinstance(self.latest_runtime_metrics, dict) else {}
        fast_meta = self.latest_fast_path_meta if isinstance(self.latest_fast_path_meta, dict) else {}
        selected_tools = self.latest_selected_tool_names if isinstance(self.latest_selected_tool_names, list) else []
        successful_tools = self.latest_successful_tool_names if isinstance(self.latest_successful_tool_names, list) else []

        response_path = str(metrics.get("response_path", "")).strip() or "pending"
        tool_mode = str(metrics.get("tool_execution_mode", "")).strip() or "none"
        second_pass = "yes" if bool(metrics.get("used_second_pass")) else "no"
        selected_text = _format_runtime_name_list(selected_tools, limit=6) or "none"
        successful_text = _format_runtime_name_list(successful_tools, limit=6) or "none"

        lines = [
            "Decision Summary",
            f"Path: {response_path} | Mode: {tool_mode} | Second pass: {second_pass}",
            f"Selected tools: {selected_text}",
            f"Successful tools: {successful_text}",
        ]

        debug_summaries = _collect_runtime_debug_summaries(metrics, fast_meta)
        if debug_summaries:
            lines.append("Details:")
            for summary in debug_summaries[:2]:
                rendered = _render_runtime_debug_summary(summary)
                if not rendered:
                    continue
                lines.append("  " + rendered[0])
                for extra in rendered[1:3]:
                    lines.append("  " + extra.strip())
        else:
            reason_bits = []
            decision_type = str(fast_meta.get("decision_type", "")).strip()
            fast_reason = str(fast_meta.get("reason", "")).strip()
            if decision_type:
                reason_bits.append(f"type={decision_type}")
            if fast_reason:
                reason_bits.append(fast_reason)
            evidence_text = str(panel.get("evidence_text", "")).strip()
            if evidence_text:
                reason_bits.append(evidence_text)
            if reason_bits:
                lines.append("Reason: " + " | ".join(reason_bits[:3]))

        error_text = str(metrics.get("error", "")).strip()
        if error_text:
            lines.append("Error: " + _clip_runtime_text(error_text, 180))

        return "\n".join(line for line in lines if str(line).strip())

    def auto_resume_game_after_send(self) -> None:
        focus_title = get_runtime_focus_window_title()
        if not focus_title:
            return
        user32 = ctypes.windll.user32
        game_hwnd = user32.FindWindowW(None, focus_title)
        if game_hwnd:
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(game_hwnd)
            user32.keybd_event(0x12, 0, 2, 0)

    def toggle_focus(self) -> None:
        if self.root.winfo_viewable():
            self.root.withdraw()
            focus_title = get_runtime_focus_window_title()
            if focus_title:
                user32 = ctypes.windll.user32
                game_hwnd = user32.FindWindowW(None, focus_title)
                if game_hwnd:
                    user32.keybd_event(0x12, 0, 0, 0)
                    user32.SetForegroundWindow(game_hwnd)
                    user32.keybd_event(0x12, 0, 2, 0)
        else:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.focus_force()
            self.entry.focus_set()

    def setup_ui(self) -> None:
        self.configure_ui_styles()
        title_bar_bg = "#0B1220" if self.has_adapter_dashboard else "#111111"
        title_bar_fg = "#B4C4D4" if self.has_adapter_dashboard else "#888888"
        self.title_bar = tk.Frame(
            self.root,
            bg=title_bar_bg,
            relief="flat",
            bd=0,
            highlightthickness=1 if self.has_adapter_dashboard else 0,
            highlightbackground="#1E2E42",
        )
        self.title_bar.pack(side=tk.TOP, fill=tk.X)
        self.title_bar.bind("<Button-1>", lambda event: setattr(self, "_drag_x", event.x) or setattr(self, "_drag_y", event.y))
        self.title_bar.bind(
            "<B1-Motion>",
            lambda event: self.root.geometry(
                f"+{self.root.winfo_x() + event.x - getattr(self, '_drag_x', 0)}+{self.root.winfo_y() + event.y - getattr(self, '_drag_y', 0)}"
            ),
        )

        tk.Label(
            self.title_bar,
            text=self.window_title or "Nexus AI",
            bg=title_bar_bg,
            fg=title_bar_fg,
            font=("Segoe UI", 9, "bold" if self.has_adapter_dashboard else "normal"),
        ).pack(side=tk.LEFT, padx=10, pady=4)
        tk.Button(
            self.title_bar,
            text="X",
            bg=title_bar_bg,
            fg=title_bar_fg,
            bd=0,
            activebackground="#162131" if self.has_adapter_dashboard else "#222222",
            activeforeground="#F8FAFC",
            cursor="hand2",
            command=self.on_close,
        ).pack(side=tk.RIGHT, padx=5, pady=2)
        tk.Button(
            self.title_bar,
            text="调试",
            bg=title_bar_bg,
            fg=title_bar_fg,
            bd=0,
            activebackground="#162131" if self.has_adapter_dashboard else "#222222",
            activeforeground="#F8FAFC",
            cursor="hand2",
            command=self.toggle_debug_window,
        ).pack(side=tk.RIGHT, padx=(0, 4), pady=2)

        bottom_bg = "#0C111A" if self.has_adapter_dashboard else "#1A1A1A"
        self.bottom_frame = tk.Frame(self.root, bg=bottom_bg)
        self.bottom_frame.pack(side=tk.BOTTOM, fill=tk.X)

        self.status_label = tk.Label(
            self.bottom_frame,
            text="启动中...",
            bg=bottom_bg,
            fg="#8093A7" if self.has_adapter_dashboard else "#888888",
            font=("Segoe UI", 9 if self.has_adapter_dashboard else 8),
            anchor="w",
        )
        self.status_label.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(4, 3))

        composer_shell = tk.Frame(
            self.bottom_frame,
            bg="#131F2D" if self.has_adapter_dashboard else "#1A1A1A",
            highlightthickness=1 if self.has_adapter_dashboard else 0,
            highlightbackground="#24364A",
        )
        composer_shell.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 6))
        input_container = tk.Frame(
            composer_shell,
            bg="#131F2D" if self.has_adapter_dashboard else "#1A1A1A",
        )
        input_container.pack(side=tk.TOP, fill=tk.X, padx=6, pady=6)
        self.entry = tk.Entry(
            input_container,
            bg="#131F2D" if self.has_adapter_dashboard else "#2A2A2A",
            fg="#F8FAFC" if self.has_adapter_dashboard else "white",
            font=("Segoe UI", 11 if self.has_adapter_dashboard else 10),
            insertbackground="#F8FAFC" if self.has_adapter_dashboard else "white",
            bd=0,
            relief="flat",
        )
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)
        self.entry.bind("<Return>", self.send_message)

        self.send_button = tk.Button(
            input_container,
            text="发送",
            bg="#2563EB" if self.has_adapter_dashboard else "#00C853",
            fg="#F8FAFC" if self.has_adapter_dashboard else "#000000",
            font=("Segoe UI", 9, "bold"),
            bd=0,
            relief="flat",
            activebackground="#1D4ED8" if self.has_adapter_dashboard else "#00B44A",
            activeforeground="#F8FAFC" if self.has_adapter_dashboard else "#000000",
            cursor="hand2",
            command=lambda: self.send_message(None),
        )
        self.send_button.pack(side=tk.RIGHT, padx=(8, 0), ipadx=12, ipady=4)

        if self.enable_voice_out:
            voice_frame = tk.Frame(self.bottom_frame, bg=bottom_bg)
            voice_frame.pack(side=tk.TOP, anchor="w", padx=6, pady=(0, 6))
            self.voice_combo = ttk.Combobox(
                voice_frame,
                values=list(self.voice_mapping.keys()),
                state="readonly",
                width=26,
                style="Knowledge.TCombobox",
            )
            if self.voice_mapping:
                self.voice_combo.current(0)
            self.voice_combo.pack(side=tk.LEFT)

        if self.has_adapter_dashboard:
            self.dashboard_frame = tk.Frame(self.root, bg="#0F1722", highlightthickness=1, highlightbackground="#233247")
            self.dashboard_frame.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(6, 4))

            dashboard_header = tk.Frame(self.dashboard_frame, bg="#0F1722")
            dashboard_header.pack(fill=tk.X, padx=10, pady=(10, 6))
            title_row = tk.Frame(dashboard_header, bg="#0F1722")
            title_row.pack(fill=tk.X)
            tk.Label(
                title_row,
                textvariable=self.dashboard_title_var,
                bg="#0F1722",
                fg="#F8FAFC",
                font=("Segoe UI", 15, "bold"),
                anchor="w",
            ).pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.dashboard_focus_chip_label = tk.Label(
                title_row,
                textvariable=self.dashboard_focus_badge_var,
                bg="#17324C",
                fg="#A9D3FF",
                font=("Segoe UI", 8, "bold"),
                padx=10,
                pady=4,
            )
            self.dashboard_focus_chip_label.pack(side=tk.RIGHT, padx=(12, 0))
            self.dashboard_subtitle_label = tk.Label(
                dashboard_header,
                textvariable=self.dashboard_subtitle_var,
                bg="#0F1722",
                fg="#7F96AD",
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
            )
            self.dashboard_subtitle_label.pack(fill=tk.X, pady=(6, 0))

            self.dashboard_canvas = tk.Canvas(
                self.dashboard_frame,
                bg="#0F1722",
                bd=0,
                highlightthickness=0,
                height=340,
            )
            self.dashboard_canvas.pack(fill=tk.X, padx=8, pady=(2, 6))
            self.dashboard_canvas.bind(
                "<Configure>",
                lambda event: self.update_dashboard_detail_layout(event.width)
                or self.draw_adapter_dashboard(self.adapter_dashboard_payload),
            )

            dashboard_details = tk.Frame(self.dashboard_frame, bg="#0F1722")
            dashboard_details.pack(fill=tk.X, padx=10, pady=(0, 8))
            focus_card = tk.Frame(
                dashboard_details,
                bg="#111C2B",
                highlightthickness=1,
                highlightbackground="#20324A",
            )
            focus_card.pack(fill=tk.X, pady=(0, 6))
            tk.Label(
                focus_card,
                text="当前引导问题",
                bg="#111C2B",
                fg="#7F96AD",
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            ).pack(fill=tk.X, padx=10, pady=(8, 2))
            self.dashboard_focus_prompt_label = tk.Label(
                focus_card,
                textvariable=self.dashboard_focus_prompt_var,
                bg="#111C2B",
                fg="#F8FAFC",
                font=("Segoe UI", 10),
                justify="left",
                anchor="w",
            )
            self.dashboard_focus_prompt_label.pack(fill=tk.X, padx=10, pady=(0, 8))
            self.dashboard_summary_label = tk.Label(
                dashboard_details,
                textvariable=self.dashboard_summary_var,
                bg="#0F1722",
                fg="#A8B8C8",
                font=("Segoe UI", 9),
                justify="left",
                anchor="w",
            )
            self.dashboard_summary_label.pack(fill=tk.X)

        chat_shell = tk.Frame(
            self.root,
            bg="#0F1722" if self.has_adapter_dashboard else "#1A1A1A",
            highlightthickness=1 if self.has_adapter_dashboard else 0,
            highlightbackground="#1F2D3E",
        )
        chat_shell.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=(6, 0), pady=(4, 0))
        chat_header = tk.Frame(chat_shell, bg="#0F1722" if self.has_adapter_dashboard else "#1A1A1A")
        chat_header.pack(fill=tk.X, padx=10, pady=(10, 6))
        tk.Label(
            chat_header,
            text="对话沉淀",
            bg="#0F1722" if self.has_adapter_dashboard else "#1A1A1A",
            fg="#F8FAFC" if self.has_adapter_dashboard else "#E0E0E0",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        tk.Label(
            chat_header,
            text="每轮交流都可以继续充实知识库",
            bg="#0F1722" if self.has_adapter_dashboard else "#1A1A1A",
            fg="#6F859B" if self.has_adapter_dashboard else "#888888",
            font=("Segoe UI", 8),
            anchor="e",
        ).pack(side=tk.RIGHT)
        chat_header.pack_forget()

        chat_body = tk.Frame(chat_shell, bg="#0F1722" if self.has_adapter_dashboard else "#1A1A1A")
        chat_body.pack(fill=tk.BOTH, expand=True, padx=(6, 0), pady=(6, 6))
        chat_scroll = ttk.Scrollbar(chat_body, orient=tk.VERTICAL, style="Knowledge.Vertical.TScrollbar")
        chat_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat_display = tk.Text(
            chat_body,
            wrap=tk.WORD,
            state="disabled",
            bg="#0B1220" if self.has_adapter_dashboard else "#1A1A1A",
            fg="#E6EEF7" if self.has_adapter_dashboard else "#E0E0E0",
            font=("Segoe UI", 10),
            bd=0,
            padx=8,
            pady=6,
            yscrollcommand=chat_scroll.set,
        )
        self.chat_display.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        chat_scroll.config(command=self.chat_display.yview)
        self.chat_display.tag_configure(
            "user",
            justify="right",
            foreground="#FFF9FD",
            lmargin1=72,
            lmargin2=72,
            rmargin=8,
            spacing1=4,
            spacing3=4,
        )
        self.chat_display.tag_configure(
            "assistant",
            justify="left",
            foreground="#FFDDEE",
            lmargin1=8,
            lmargin2=8,
            rmargin=72,
            spacing1=4,
            spacing3=4,
        )
        self.chat_display.tag_configure(
            "sys",
            justify="center",
            foreground="#7F96AD" if self.has_adapter_dashboard else "#888888",
            font=("Segoe UI", 8),
            lmargin1=24,
            lmargin2=24,
            rmargin=24,
            spacing1=4,
            spacing3=4,
        )
        self._sanitize_widget_texts(self.root)
        self.update_dashboard_detail_layout()

    def init_system(self) -> None:
        recent_history = []
        if not self.enable_session_summary or not load_session_summary():
            recent_history = load_recent_memory()
        for message in recent_history:
            self.chat_history.append(message)
            content = extract_text_content(message)
            if message.get("role") == "system" and self._is_runtime_mode_note(str(content)):
                continue
            self.append_message(str(content), "user" if message.get("role") == "user" else "assistant")

        if not self.client:
            self.startup_notes.append(f"缺少 AI API Key，请编辑 {project_config.SETTINGS_FILE}。")
        if self.enable_session_summary:
            self.startup_notes.append("会话总结已启用。")
        self.startup_notes.append(
            "交互模式="
            f"{MODE_LABELS.get(args.interaction_mode, args.interaction_mode)} | "
            "剧透等级="
            f"{SPOILER_LABELS.get(args.spoiler_level, args.spoiler_level)} | "
            "操作权限="
            f"{ACTION_LABELS.get(args.action_permission, args.action_permission)}"
        )

        self.startup_notes = [
            note
            for note in self.startup_notes
            if not self._is_runtime_mode_note(str(note)) and not self._looks_garbled(str(note))
        ]

        if self.startup_notes:
            self.append_message("\n".join(self.startup_notes), "sys")
        initial_request_state = get_request_state_snapshot()
        self.refresh_adapter_dashboard(initial_request_state)

        self.apply_runtime_panel_payload(
            {
                "image_text": "未启用视觉" if not self.enable_vision else "等待本轮附图",
                "scene_text": "等待当前场景判断",
                "evidence_text": "等待本轮请求",
                "response_confidence_text": "等待本轮请求",
                "response_confidence_level": "medium",
                "local_confidence_text": "等待本轮请求",
                "local_confidence_level": "none",
            }
        )
        self.update_debug_window(
            panel_payload={
                "image_text": "未启用视觉" if not self.enable_vision else "等待本轮附图",
                "scene_text": "等待当前场景判断",
                "evidence_text": "等待本轮请求",
                "response_confidence_text": "等待本轮请求",
                "response_confidence_level": "medium",
                "local_confidence_text": "等待本轮请求",
                "local_confidence_level": "none",
            },
            selected_tool_names=[],
            successful_tool_names=[],
        )
        clean_panel_payload = {
            "image_text": "未启用视觉" if not self.enable_vision else "等待本轮附图",
            "scene_text": "等待当前场景判断",
            "evidence_text": "等待本轮请求",
            "response_confidence_text": "等待本轮请求",
            "response_confidence_level": "medium",
            "local_confidence_text": "等待本轮请求",
            "local_confidence_level": "none",
        }
        self.apply_runtime_panel_payload(clean_panel_payload)
        self.update_debug_window(
            panel_payload=clean_panel_payload,
            selected_tool_names=[],
            successful_tool_names=[],
        )
        self.show_reply("Ready.", False)
        self.show_reply("对话窗已就绪。", False)

    def get_idle_status_text(self) -> str:
        status_text = "Online (` to toggle)"
        if self.enable_voice_in:
            status_text = "Online (hold Alt to talk, ` to toggle)"
        return status_text

    def get_request_status_text(self) -> str:
        if self.enable_vision:
            return "Preparing request and capturing current frame..."
        return "Preparing request..."

    def get_analysis_status_text(self) -> str:
        if not self.enable_vision:
            return "Analyzing current state..."
        if self.last_vision_attached:
            return "Image attached. Analyzing current frame..."
        reason = (self.last_vision_error or "screenshot not available").replace("\n", " ").strip()
        if len(reason) > 60:
            reason = reason[:57].rstrip() + "..."
        return f"No image attached: {reason}. Continue with text only..."


def main() -> None:
    app = CompanionGUI(tk.Tk())
    app.root.mainloop()


if __name__ == "__main__":
    if project_config.relaunch_with_gui_python_if_needed(__file__):
        raise SystemExit(0)
    main()
