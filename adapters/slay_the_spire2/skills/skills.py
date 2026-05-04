"""STS2 adapter runtime entry.

Layer guide:
- `api_layer.py`: reads live game state and executes legal actions.
- `decision_layer.py`: local knowledge, build logic, scope constraints.
- `execution_layer.py`: tool schema + runtime export bridge.

This file is the runtime assembly entry loaded by `ow_companion_llm.py`.
Keep it focused on shared helpers plus runtime wiring.
"""

from __future__ import annotations

import os
import re
import sys


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADAPTER_DIR = os.path.dirname(CURRENT_DIR)
PROJECT_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))

for path in (CURRENT_DIR, ADAPTER_DIR, PROJECT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import api_layer
import runtime_scope
from combat_public_state_hash import hash_public_combat_state as build_public_state_hash
from combat_rl import build_combat_rl_exports
from combat_runtime import build_combat_runtime_exports
from combat_decision import build_combat_decision_exports
from combat_teacher_solver import solve_combat_turn as build_combat_teacher_solution
from consistency_case_skill import build_consistency_case_exports
from config import WINDOW_TITLE
from decision_layer import (
    analyze_card_pick,
    analyze_card_remove,
    analyze_card_upgrade,
    expert_card_pick,
    expert_card_remove,
    expert_event_decision,
    expert_monster_guide,
    expert_route_planning,
    expert_run_postmortem,
    expert_shop_analysis,
    get_event_priority,
    get_route_strategy,
    recommend_route,
)
from execution_layer import TOOLS, build_runtime_exports
from fast_response_format import build_fast_response_format_exports
from map_decision import build_map_decision_exports
from scene_context import build_scene_context_exports
from selection_event_decision import build_selection_event_decision_exports


def _summarize_action_result(command: str, result) -> str:
    if not isinstance(result, dict):
        return f"动作 `{command}` 已完成。"

    state = result.get("state", {}) if isinstance(result.get("state"), dict) else {}
    status = str(result.get("status", "unknown"))
    screen = str(state.get("screen", "UNKNOWN"))
    available_actions = state.get("available_actions", [])

    parts = [f"动作 `{command}` 状态：{status}。", f"场景：{screen}。"]

    if screen == "COMBAT":
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        if "energy" in player:
            parts.append(f"能量：{player.get('energy')}。")
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
        if enemies:
            enemy_chunks = []
            for enemy in enemies[:2]:
                if not isinstance(enemy, dict):
                    continue
                name = str(enemy.get("name", "Enemy"))
                hp_now = enemy.get("current_hp", "?")
                hp_max = enemy.get("max_hp", "?")
                enemy_chunks.append(f"{name} {hp_now}/{hp_max}")
            if enemy_chunks:
                parts.append("敌人：" + "，".join(enemy_chunks) + "。")

    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    selection_prompt = str(selection.get("prompt", "")).strip()
    if selection_prompt:
        parts.append(f"选择：{selection_prompt}")

    if available_actions:
        preview = ", ".join(str(item) for item in available_actions[:4])
        suffix = "..." if len(available_actions) > 4 else ""
        parts.append(f"后续可用动作：{preview}{suffix}。")

    return " ".join(parts)


def execute_action(command: str, card_index: int = None, target_index: int = None, option_index: int = None, **_kwargs):
    safe_args = {}
    if card_index is not None:
        safe_args["card_index"] = card_index
    if target_index is not None:
        safe_args["target_index"] = target_index
    if option_index is not None:
        safe_args["option_index"] = option_index

    try:
        result = api_layer.execute_action(action_name=command, args=safe_args)
        return _summarize_action_result(command, result)
    except Exception as error:
        return f"动作执行失败：{error}"


def _get_game_state_safe():
    try:
        state = api_layer.get_game_state()
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def collect_adapter_diagnostics(save_dir="", adapter_dir="", settings=None, **_kwargs):
    del save_dir, adapter_dir, settings, _kwargs
    client = api_layer.Sts2Client()
    backend_info = client.describe_backend() if hasattr(client, "describe_backend") else {}
    backend_label = str(backend_info.get("backend_label", "http_api:mod_http") or "http_api:mod_http")
    health_url = f"{client.base_url}/health"
    ok_statuses = {"ready", "ok", "healthy", "running", "available", "connected"}
    transitional_statuses = {"starting", "loading", "initializing", "booting", "warming_up", "warmup", "idle"}

    def _health_failure_hint(error: Exception) -> str:
        base_url = str(client.base_url or "").strip()
        lower_backend = backend_label.lower()
        lower_url = base_url.lower()
        hint_parts = [
            f"STS2 adapter health check failed: {health_url}",
            f"backend={backend_label}",
            f"{type(error).__name__}: {error}",
        ]
        if lower_backend == "http_api:mod_http" or lower_url.endswith(":8080"):
            hint_parts.append(
                "This is the legacy mod_http backend on port 8080. "
                "If the game was updated recently, the mod may be out of sync with the current version."
            )
            hint_parts.append(
                "Try switching the launcher profile to godot_proxy (127.0.0.1:18080) "
                "or godot_direct (127.0.0.1:15526) if those backends are available."
            )
        return " ".join(hint_parts)

    try:
        payload = client.get_health()
    except Exception as error:
        return [("error", _health_failure_hint(error))]

    if not isinstance(payload, dict):
        return [("warn", f"STS2 adapter health returned a non-dict payload: {health_url} | backend={backend_label}")]

    status = str(payload.get("status", "")).strip()
    normalized_status = status.lower()
    if normalized_status in ok_statuses:
        return [("ok", f"STS2 adapter health ready: {health_url} (status={status or 'unknown'}) | backend={backend_label}")]
    if normalized_status in transitional_statuses:
        return [("warn", f"STS2 adapter health is still initializing: {health_url} (status={status}) | backend={backend_label}")]
    if status:
        return [("warn", f"STS2 adapter health returned status={status}: {health_url} | backend={backend_label}")]
    return [("warn", f"STS2 adapter health did not provide a clear status: {health_url} | backend={backend_label}")]


def _extract_card_names(cards) -> list[str]:
    names = []
    if not isinstance(cards, list):
        return names

    for item in cards:
        if isinstance(item, dict):
            name = str(item.get("name", "")).strip()
        else:
            name = str(item).strip()
        if name:
            names.append(name)
    return names


def _get_player_rule_state(state: dict) -> dict:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    floor = run.get("floor", state.get("floor", 1))
    return {
        "hp": run.get("current_hp", state.get("current_hp", 70)),
        "max_hp": run.get("max_hp", state.get("max_hp", 80)),
        "gold": run.get("gold", state.get("gold", 99)),
        "floor": floor if isinstance(floor, int) else 1,
        "relics": run.get("relics", []),
        "deck": _extract_card_names(run.get("deck", [])),
    }


def _get_rule_remove_budget(state: dict) -> int:
    player_state = _get_player_rule_state(state)
    gold = player_state.get("gold", 99)
    return gold if isinstance(gold, int) and gold >= 75 else 75


def _get_deck_names(state: dict) -> list[str]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    return _extract_card_names(run.get("deck", []))


def _summarize_expert_text(text: str, max_lines: int = 3, max_chars: int = 220) -> str:
    cleaned_lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not cleaned_lines:
        return ""

    summary = " ".join(cleaned_lines[:max_lines])
    return _clip_text(summary, max_chars)


def _normalize_text(value) -> str:
    text = str(value or "").lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        "：",
        ":",
        "，",
        ",",
        "。",
        ".",
        "！",
        "!",
        "？",
        "?",
        "（",
        "）",
        "(",
        ")",
        "[",
        "]",
        "`",
        "*",
        "-",
        "_",
        "/",
        "\\",
        "\"",
        "'",
    ):
        text = text.replace(token, "")
    return text


def _user_explicitly_requests_action_args(user_text: str) -> bool:
    raw_text = str(user_text or "")
    lowered = raw_text.lower()
    normalized = _normalize_text(raw_text)
    if not normalized and not lowered.strip():
        return False

    raw_markers = (
        "参数",
        "指令",
        "命令",
        "代码",
        "索引",
        "编号",
    )
    if any(marker in raw_text for marker in raw_markers):
        return True

    explicit_markers = (
        "index",
        "optionindex",
        "cardindex",
        "targetindex",
        "actionname",
        "command",
        "commands",
        "arg",
        "args",
        "parameter",
        "parameters",
    )
    return any(marker in lowered or marker in normalized for marker in explicit_markers)


def _strip_suggest_only_action_args(reply: str) -> str:
    text = str(reply or "").strip()
    if not text:
        return text

    filtered_lines = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        normalized = _normalize_text(line)
        if not line.strip():
            filtered_lines.append("")
            continue

        if any(
            token in normalized
            for token in (
                "actionname",
                "optionindex",
                "cardindex",
                "targetindex",
                "legalactions",
            )
        ):
            continue

        # Drop direct command examples such as choose_reward_card(0) or play_card(2, 0).
        if re.search(r"\b[a-z_]+\s*\([^()\n]*\)", line):
            continue

        filtered_lines.append(line)

    cleaned = "\n".join(filtered_lines)
    cleaned = re.sub(r"(?im)^.*(?:精确参数|确切参数|exact commands?|exact command arguments?).*$", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned or text


def _polish_player_facing_reply(reply: str) -> str:
    cleaned = str(reply or "").strip()
    if not cleaned:
        return cleaned

    replacements = {
        "**参数评估与理由**：": "**理由**：",
        "**参数评估与理由**": "**理由**",
        "参数评估与理由：": "理由：",
        "参数评估与理由": "理由",
    }
    for source, target in replacements.items():
        cleaned = cleaned.replace(source, target)

    cleaned = re.sub(r"推进终局体系进度至\d+%", "", cleaned)
    cleaned = re.sub(r"终局体系进度推进至\d+%", "", cleaned)
    cleaned = re.sub(r"draw\s*/\s*consistency", "过牌和稳定性", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"consistency（稳定性）", "稳定性", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"vulnerable（易伤）", "易伤", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\(\s*(?:draw|consistency|vulnerable)\s*\)", "", cleaned, flags=re.IGNORECASE)
    raw_role_replacements = {
        "draw": "过牌",
        "consistency": "过牌和稳定性",
        "vulnerable": "易伤覆盖",
        "premium_block": "高质量防御",
        "block_scaling": "长线防御",
        "exhaust_core": "消耗核心",
        "exhaust_payoff": "消耗回报",
        "finisher": "终结手段",
        "burst": "爆发",
        "power": "能力牌成长",
        "combo": "连段联动",
    }
    for source, target in raw_role_replacements.items():
        cleaned = re.sub(rf"\b{re.escape(source)}\b", target, cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def postprocess_assistant_reply(
    user_text: str = "",
    assistant_reply: str = "",
    action_permission: str = "analysis_only",
    **_kwargs,
):
    reply = str(assistant_reply or "").strip()
    if not reply:
        return reply

    if action_permission == "suggest_only" and not _user_explicitly_requests_action_args(user_text):
        reply = _strip_suggest_only_action_args(reply)

    return _polish_player_facing_reply(reply)


def _is_low_info_reason(reason: str) -> bool:
    normalized = _normalize_text(reason)
    if not normalized:
        return True

    low_info_markers = (
        "暂无数据",
        "根据截图",
        "截图判断",
        "效果判断",
        "未收录",
        "unknown",
        "unverified",
    )
    return any(_normalize_text(marker) in normalized for marker in low_info_markers)


def _is_low_info_card_pick(result, available_card_names) -> bool:
    if not isinstance(result, dict):
        return True

    recommended = str(result.get("recommended", "")).strip()
    if not recommended:
        return True

    normalized_names = {
        _normalize_text(name)
        for name in available_card_names
        if str(name).strip()
    }
    normalized_recommended = _normalize_text(recommended)
    if (
        normalized_names
        and normalized_recommended not in normalized_names
        and normalized_recommended not in {_normalize_text("跳过"), "skip"}
    ):
        return True

    if _is_low_info_reason(str(result.get("reason", ""))):
        return True

    return False


def _live_event_matches_request(requested_event_name: str, state: dict) -> bool:
    if not isinstance(state, dict) or str(state.get("screen", "")).upper() != "EVENT":
        return False

    requested = str(requested_event_name or "").strip()
    if not requested or requested.upper() == "DEFAULT":
        return True

    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    normalized_requested = _normalize_text(requested)
    if not normalized_requested:
        return True

    candidates = (
        event.get("title", ""),
        event.get("event_id", ""),
        event.get("label", ""),
    )
    return any(_normalize_text(candidate) == normalized_requested for candidate in candidates if str(candidate).strip())


def _summarize_live_event_decision(decision: dict) -> str:
    label = _clip_text(decision.get("label", "unknown"), 48)
    option_index = decision.get("option_index")
    reasons = [str(item).strip() for item in list(decision.get("reasons", []) or []) if str(item).strip()]
    reason_text = _clip_text(" ".join(reasons), 140) if reasons else "Reason unavailable."

    try:
        confidence_text = f"{float(decision.get('confidence', 0.0) or 0.0):.2f}"
    except Exception:
        confidence_text = "?"

    if isinstance(option_index, int):
        return (
            f"最佳事件选项：{label} "
            f"（序号 {option_index}，置信度 {confidence_text}）。理由：{reason_text}"
        )

    return f"最佳事件选项：{label}。理由：{reason_text}"


def query_event_decision(event_name="DEFAULT", **_kwargs):
    state = _kwargs.get("request_state")
    if not isinstance(state, dict):
        state = _get_game_state_safe()

    player_state = _kwargs.get("player_state")
    if not isinstance(player_state, dict):
        player_state = _get_player_rule_state(state)

    if _live_event_matches_request(event_name, state):
        live_builder = globals().get("_build_event_fast_decision")
        if callable(live_builder):
            live_decision = live_builder(state)
            if isinstance(live_decision, dict):
                return _summarize_live_event_decision(live_decision)

    result = get_event_priority(event_name, player_state)
    best = result.get("recommended") if isinstance(result, dict) else None
    if not best or best.get("text") == "未知选项":
        fallback = expert_event_decision(event_name, player_state)
        return _summarize_expert_text(fallback.get("sys_msg", "事件分析已完成。"))

    reason = _clip_text(best.get("reason", ""), 120)
    return (
        f"最佳事件选项：{best.get('text', 'unknown')} "
        f"（优先级 {best.get('priority', '?')}/10）。理由：{reason}"
    )


def _clip_text(value, limit=120):
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _format_action_signature(action_detail):
    if not isinstance(action_detail, dict):
        return ""

    name = str(action_detail.get("name", "")).strip()
    if not name:
        return ""

    args = []
    if action_detail.get("requires_index"):
        args.append("card_index/option_index")
    if action_detail.get("requires_target"):
        args.append("target_index")
    if not args:
        return name
    return f"{name}({', '.join(args)})"


def _get_action_signatures(state):
    try:
        details = api_layer.get_available_actions_details()
    except Exception:
        details = []

    signatures = [_format_action_signature(item) for item in details]
    signatures = [item for item in signatures if item]
    if signatures:
        return signatures[:6]

    fallback = state.get("available_actions", []) if isinstance(state, dict) else []
    return [str(item) for item in fallback[:6]]


def _describe_enemy_intent(enemy):
    intents = enemy.get("intents", []) if isinstance(enemy, dict) else []
    if intents and isinstance(intents[0], dict):
        intent_type = str(intents[0].get("intent_type", "Intent"))
        label = intents[0].get("label")
        if label not in (None, ""):
            return f"{intent_type} {label}"
        return intent_type
    intent = str(enemy.get("intent", "")).strip() if isinstance(enemy, dict) else ""
    return intent or "Unknown"


def _format_choice_items(items, label_key="name", description_key="", limit=6, include_index=True):
    chunks = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        label = _clip_text(item.get(label_key, "Unknown"), 40)
        extra = ""
        if description_key:
            description = _clip_text(item.get(description_key, ""), 60)
            if description:
                extra = f" - {description}"
        prefix = f"{item.get('index', '?')}:" if include_index else ""
        chunks.append(f"{prefix}{label}{extra}")
    if len(items) > limit:
        chunks.append("...")
    return " ; ".join(chunks)


def _get_available_action_names(state: dict) -> list[str]:
    fallback = state.get("available_actions", []) if isinstance(state, dict) else []
    fallback_names = [str(item).strip() for item in fallback if str(item).strip()]
    if fallback_names:
        return fallback_names

    if isinstance(state, dict) and str(state.get("screen", "UNKNOWN")).upper() == "COMBAT":
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
        inferred_names = []
        if any(isinstance(card, dict) and bool(card.get("playable", False)) for card in hand):
            inferred_names.append("play_card")
        if any(isinstance(enemy, dict) and bool(enemy.get("is_alive", True)) for enemy in enemies):
            inferred_names.append("end_turn")
        if inferred_names:
            return inferred_names

    try:
        details = api_layer.get_available_actions_details()
    except Exception:
        details = []

    names = []
    for item in details:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if name:
            names.append(name)

    if names:
        return names

    return fallback_names


def _install_export_group(builder):
    exports = builder(globals())
    if not isinstance(exports, dict):
        return {}
    globals().update(exports)
    return exports


# Install scene-specific helpers first so the final runtime bridge can reuse them.
_SELECTION_EVENT_DECISION_EXPORTS = _install_export_group(build_selection_event_decision_exports)
_MAP_DECISION_EXPORTS = _install_export_group(build_map_decision_exports)
_COMBAT_RUNTIME_EXPORTS = _install_export_group(build_combat_runtime_exports)
_COMBAT_RL_EXPORTS = _install_export_group(build_combat_rl_exports)
_COMBAT_DECISION_EXPORTS = _install_export_group(build_combat_decision_exports)
_SCENE_CONTEXT_EXPORTS = _install_export_group(build_scene_context_exports)
_CONSISTENCY_CASE_EXPORTS = _install_export_group(build_consistency_case_exports)
_FAST_RESPONSE_FORMAT_EXPORTS = _install_export_group(build_fast_response_format_exports)

# Runtime exports are the final public adapter surface exposed to ow_companion_llm.py.
_RUNTIME_EXPORTS = build_runtime_exports(globals())

# Request/runtime wiring.
get_dynamic_context = _RUNTIME_EXPORTS["get_dynamic_context"]
get_tool_profile = _RUNTIME_EXPORTS["get_tool_profile"]
get_request_settings = _RUNTIME_EXPORTS["get_request_settings"]
get_forced_tool_plan = _RUNTIME_EXPORTS["get_forced_tool_plan"]
get_active_tools = _RUNTIME_EXPORTS["get_active_tools"]
get_shared_scene_snapshot = _RUNTIME_EXPORTS["get_shared_scene_snapshot"]
get_local_scene_prior = _RUNTIME_EXPORTS["get_local_scene_prior"]
get_local_prompt_hints = _RUNTIME_EXPORTS["get_local_prompt_hints"]
get_planner_context = _RUNTIME_EXPORTS["get_planner_context"]
create_planner_handoff = _RUNTIME_EXPORTS["create_planner_handoff"]
get_combat_context = _RUNTIME_EXPORTS["get_combat_context"]
create_combat_handoff = _RUNTIME_EXPORTS["create_combat_handoff"]
complete_combat_handoff = _RUNTIME_EXPORTS["complete_combat_handoff"]
append_combat_knowledge = _RUNTIME_EXPORTS["append_combat_knowledge"]
append_event_knowledge = _RUNTIME_EXPORTS["append_event_knowledge"]
complete_event_handoff = _RUNTIME_EXPORTS["complete_event_handoff"]

# Structured state/debugging helpers.
get_phase_snapshot = _RUNTIME_EXPORTS["get_phase_snapshot"]
get_structured_scene_state = _RUNTIME_EXPORTS["get_structured_scene_state"]
get_pending_choice = _RUNTIME_EXPORTS["get_pending_choice"]
get_structured_deck = _RUNTIME_EXPORTS["get_structured_deck"]
get_structured_run_state = _RUNTIME_EXPORTS["get_structured_run_state"]
get_card_catalog_entry = _RUNTIME_EXPORTS["get_card_catalog_entry"]
query_card_catalog_entries = _RUNTIME_EXPORTS["query_card_catalog_entries"]

# Combat-only structured previews.
get_combat_action_preview = _RUNTIME_EXPORTS["get_combat_action_preview"]
get_combat_turn_plan = _RUNTIME_EXPORTS["get_combat_turn_plan"]
query_combat_rl_state = _RUNTIME_EXPORTS["query_combat_rl_state"]
query_combat_rl_candidates = _RUNTIME_EXPORTS["query_combat_rl_candidates"]
query_combat_rl_decision = _RUNTIME_EXPORTS["query_combat_rl_decision"]
query_true_rl_combat_bundle = _RUNTIME_EXPORTS["query_true_rl_combat_bundle"]
query_true_rl_combat_readiness = _RUNTIME_EXPORTS["query_true_rl_combat_readiness"]
query_public_combat_state = _RUNTIME_EXPORTS["query_public_combat_state"]
query_combat_teacher_solution = _RUNTIME_EXPORTS["query_combat_teacher_solution"]

# Player-facing decision helpers.
query_card_pick = _RUNTIME_EXPORTS["query_card_pick"]
query_card_remove = _RUNTIME_EXPORTS["query_card_remove"]
query_route_planning = _RUNTIME_EXPORTS["query_route_planning"]
query_shop_analysis = _RUNTIME_EXPORTS["query_shop_analysis"]
query_run_postmortem = _RUNTIME_EXPORTS["query_run_postmortem"]
record_case_memory = _RUNTIME_EXPORTS["record_case_memory"]
query_monster_guide = _RUNTIME_EXPORTS["query_monster_guide"]
query_combat_action_preview = _RUNTIME_EXPORTS["query_combat_action_preview"]
query_combat_turn_plan = _RUNTIME_EXPORTS["query_combat_turn_plan"]
try_fast_response = _RUNTIME_EXPORTS["try_fast_response"]
maybe_record_consistency_case = _CONSISTENCY_CASE_EXPORTS["maybe_record_consistency_case"]


SKILL_GROUPS = [
    {
        "id": "sts_runtime_state",
        "label": "STS Runtime State",
        "scope": "shared",
        "description": "Shared runtime state snapshots for scene, phase, and pending choices.",
        "tools": [
            "get_shared_scene_snapshot",
            "get_phase_snapshot",
            "get_structured_scene_state",
            "get_pending_choice",
        ],
    },
    {
        "id": "sts_runtime_handoffs",
        "label": "STS Runtime Handoffs",
        "scope": "adapter",
        "description": "State-first planner/combat handoffs, revision guards, and knowledge append helpers.",
        "tools": [
            "get_planner_context",
            "create_planner_handoff",
            "get_combat_context",
            "create_combat_handoff",
            "append_combat_knowledge",
            "append_event_knowledge",
            "complete_combat_handoff",
            "complete_event_handoff",
        ],
    },
    {
        "id": "sts_strategy_guidance",
        "label": "STS Strategy Guidance",
        "scope": "adapter",
        "description": "Run-level guidance for picks, routes, shops, removals, postmortems, and monster knowledge.",
        "tools": [
            "query_card_pick",
            "query_event_decision",
            "query_route_planning",
            "query_shop_analysis",
            "query_card_remove",
            "query_run_postmortem",
            "query_monster_guide",
        ],
    },
    {
        "id": "sts_combat_runtime",
        "label": "STS Combat Runtime",
        "scope": "adapter",
        "description": "Live combat planning, previews, action execution, and case capture for Slay the Spire 2.",
        "tools": [
            "record_case_memory",
            "execute_action",
            "query_combat_action_preview",
            "query_combat_turn_plan",
        ],
    },
]


__all__ = [
    "WINDOW_TITLE",
    "TOOLS",
    "SKILL_GROUPS",
    "get_active_tools",
    "get_dynamic_context",
    "get_tool_profile",
    "get_request_settings",
    "get_forced_tool_plan",
    "get_shared_scene_snapshot",
    "get_local_scene_prior",
    "get_local_prompt_hints",
    "get_planner_context",
    "create_planner_handoff",
    "get_combat_context",
    "create_combat_handoff",
    "complete_combat_handoff",
    "append_combat_knowledge",
    "append_event_knowledge",
    "complete_event_handoff",
    "collect_adapter_diagnostics",
    "get_phase_snapshot",
    "get_structured_scene_state",
    "get_combat_action_preview",
    "get_combat_turn_plan",
    "query_combat_rl_state",
    "query_combat_rl_candidates",
    "query_combat_rl_decision",
    "query_true_rl_combat_bundle",
    "query_true_rl_combat_readiness",
    "get_pending_choice",
    "get_structured_deck",
    "get_structured_run_state",
    "get_card_catalog_entry",
    "query_card_catalog_entries",
    "try_fast_response",
    "execute_action",
    "query_card_pick",
    "query_card_remove",
    "query_route_planning",
    "query_shop_analysis",
    "query_run_postmortem",
    "record_case_memory",
    "query_event_decision",
    "query_monster_guide",
    "query_combat_action_preview",
    "query_combat_turn_plan",
    "maybe_record_consistency_case",
]
