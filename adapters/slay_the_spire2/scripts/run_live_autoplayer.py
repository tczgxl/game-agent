from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from openai import OpenAI

PROJECT_DIR = Path(__file__).resolve().parents[3]
ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

for path in (PROJECT_DIR, SKILLS_DIR, ADAPTER_DIR):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import project_config
import api_layer  # noqa: E402
import skills  # noqa: E402
from combat_runtime_bridge import (  # noqa: E402
    build_runtime_combat_bridge_decision,
    default_combat_policy_path as resolve_default_combat_policy_path,
)
from map_support import build_visible_map_nodes, map_node_label  # noqa: E402
from scene_objects import build_event_scene_state, build_shop_analysis_input  # noqa: E402
from knowledge.card_rating_core import recommend_card_remove, recommend_card_upgrade  # noqa: E402
from knowledge.knowledge_engine import (  # noqa: E402
    _evaluate_shop_cards,
    _evaluate_shop_potions,
    _evaluate_shop_relics,
)
from knowledge.relic_guide import get_relic_route_bias  # noqa: E402


DECISION_BUILDERS: dict[str, str] = {
    "COMBAT": "_build_combat_fast_decision",
    "MAP": "_build_map_fast_decision",
    "EVENT": "_build_event_fast_decision",
    "REWARD": "_build_reward_fast_decision",
    "CARD_SELECTION": "_build_selection_fast_decision",
}
CUSTOM_SCENE_BUILDERS = {"SHOP", "REST", "CHEST", "TREASURE"}

OPTION_ACTIONS = {
    "choose_map_node",
    "choose_event_option",
    "choose_reward_card",
    "select_deck_card",
    "claim_reward",
    "choose_treasure_relic",
    "choose_rest_option",
    "buy_card",
    "buy_relic",
    "buy_potion",
    "select_character",
    "set_ascension",
    "choose_timeline_epoch",
    "use_potion",
    "discard_potion",
    "overlay_press",
}

NO_ARG_ACTIONS = {
    "end_turn",
    "continue_run",
    "collect_rewards_and_proceed",
    "skip_reward_cards",
    "confirm_selection",
    "confirm_modal",
    "dismiss_modal",
    "open_chest",
    "proceed",
    "embark",
    "open_character_select",
    "open_timeline",
    "close_main_menu_submenu",
    "confirm_timeline_overlay",
    "remove_card_at_shop",
    "return_to_main_menu",
    "open_shop_inventory",
    "close_shop_inventory",
    "start_run",
}

PASSIVE_WAIT_SCREENS = {"COMBAT_REWARD"}
RUN_COMPLETION_SCREENS = {"GAME_OVER", "VICTORY", "DEFEAT"}
PRE_RUN_ACTIONS = {
    "open_character_select",
    "select_character",
    "set_ascension",
    "open_timeline",
    "choose_timeline_epoch",
    "confirm_timeline_overlay",
    "embark",
    "start_run",
    "close_main_menu_submenu",
}
ACTIVE_RUN_SCREENS = set(DECISION_BUILDERS) | set(CUSTOM_SCENE_BUILDERS) | {
    "CHEST",
    "TREASURE",
    "MAP",
    "COMBAT_REWARD",
}
LLM_FALLBACK_SCENES = {
    "MAP",
    "SHOP",
    "REST",
    "TREASURE",
    "CHEST",
    "EVENT",
    "REWARD",
    "CARD_SELECTION",
}

AUTOPLAY_RUNTIME_CONFIG: dict[str, Any] = {
    "planner_mode": "local_first",
    "combat_mode": "local",
    "tool_profile": "layered",
    "decision_trace": "detailed",
    "combat_policy_path": "",
    "combat_policy_min_confidence": 0.65,
    "combat_teacher_max_candidates": 6,
    "combat_teacher_min_preview_confidence": 0.72,
    "combat_teacher_max_uncertainty": 0.4,
    "llm_fallback_enabled": False,
    "llm_fallback_requested": False,
    "llm_fallback_disabled_reason": "",
    "llm_model": "",
    "llm_base_url": "",
    "llm_timeout_seconds": 45.0,
    "llm_low_confidence_threshold": 0.90,
    "llm_repeat_cooldown_seconds": 2.0,
}
AUTOPLAY_RUNTIME_STATE: dict[str, Any] = {
    "shop_exit_pending_key": "",
    "shop_exit_pending_until": 0.0,
    "llm_client": None,
    "llm_client_cache_key": None,
    "llm_last_request_key": "",
    "llm_last_request_at": 0.0,
}


def default_combat_policy_path() -> str:
    return resolve_default_combat_policy_path(adapter_dir=ADAPTER_DIR)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a conservative STS2 autoplay trigger that repeatedly calls the local single-step planner."
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=0.6,
        help="Polling interval while waiting for actionable state changes.",
    )
    parser.add_argument(
        "--post-action-timeout",
        type=float,
        default=2.0,
        help="How long to wait for scene state to change after executing one action.",
    )
    parser.add_argument(
        "--repeat-guard-seconds",
        type=float,
        default=1.2,
        help="Do not repeat the exact same action on the exact same state inside this window.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=0,
        help="Optional hard limit on executed actions. Use 0 for unlimited.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without executing them.",
    )
    parser.add_argument(
        "--ignore-unsupported",
        action="store_true",
        help="Keep polling when an unsupported or low-confidence scene is encountered instead of stopping.",
    )
    parser.add_argument(
        "--planner-mode",
        choices=("local_first", "llm_first"),
        default="local_first",
        help="Whether each trigger should prefer the local single-step planner first or ask the LLM first.",
    )
    parser.add_argument(
        "--combat-mode",
        choices=("local", "rl", "teacher", "hybrid", "llm"),
        default="local",
        help="Combat stack for the single-step planner: local rules only, RL first, teacher first, hybrid teacher->RL->local, or llm-driven with local fallback.",
    )
    parser.add_argument(
        "--tool-profile",
        choices=("guided", "layered", "full"),
        default="layered",
        help="Expose a guided, layered, or full decision surface in autoplay traces and runtime state handoffs.",
    )
    parser.add_argument(
        "--decision-trace",
        choices=("compact", "detailed", "json"),
        default="detailed",
        help="How much visible decision trace autoplay prints for each executed step.",
    )
    parser.add_argument(
        "--combat-policy",
        type=str,
        default="",
        help="Optional RL combat policy path. Defaults to the adapter runtime promoted_policy combat policy when present.",
    )
    parser.add_argument(
        "--combat-policy-min-confidence",
        type=float,
        default=0.65,
        help="Minimum confidence required before the RL combat step is accepted.",
    )
    parser.add_argument(
        "--combat-teacher-max-candidates",
        type=int,
        default=6,
        help="How many root combat candidates the teacher rollout may expand.",
    )
    parser.add_argument(
        "--combat-teacher-min-preview-confidence",
        type=float,
        default=0.72,
        help="Teacher rollout actions below this preview confidence are rejected back to RL/local fallback.",
    )
    parser.add_argument(
        "--combat-teacher-max-uncertainty",
        type=float,
        default=0.4,
        help="Teacher rollout actions above this uncertainty are rejected back to RL/local fallback.",
    )
    parser.add_argument(
        "--enable-llm-fallback",
        action="store_true",
        help="When non-combat local planning is unsupported or below threshold, ask the configured LLM for one legal next action.",
    )
    parser.add_argument(
        "--llm-low-confidence-threshold",
        type=float,
        default=0.90,
        help="Minimum local confidence before non-combat autoplay will skip the LLM fallback.",
    )
    parser.add_argument("--model", type=str, default="", help="Optional model override for LLM fallback.")
    parser.add_argument("--save_dir", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--adapter_dir", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--role_card", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--interaction_mode", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--spoiler_level", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--action_permission", type=str, default="", help="Launcher compatibility flag. Unused here.")
    parser.add_argument("--enable_ai_action", action="store_true", help="Launcher compatibility flag. Unused here.")
    return parser.parse_args()


def now_label() -> str:
    return time.strftime("%H:%M:%S")


def _append_autoplay_log_line(message: str) -> None:
    path = str(os.environ.get("STS2_AUTOPLAY_LOG_FILE", "") or "").strip()
    text = str(message or "").rstrip()
    if not path or not text:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except Exception:
        return


def screen_name(state: dict[str, Any]) -> str:
    return str(state.get("screen", "UNKNOWN") or "UNKNOWN").upper()


def available_action_names(state: dict[str, Any]) -> list[str]:
    names: list[str] = []
    try:
        details = api_layer.get_available_actions_details()
    except Exception:
        details = []
    for item in details:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "") or "").strip()
        if name and name not in names:
            names.append(name)
    if names:
        return names

    fallback = state.get("available_actions", []) if isinstance(state.get("available_actions"), list) else []
    for item in fallback:
        name = str(item or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def state_fingerprint(state: dict[str, Any]) -> str:
    payload = json.dumps(state, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def reward_has_pending_card_choice(state: dict[str, Any]) -> bool:
    reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
    if bool(reward.get("pending_card_choice")):
        return True
    card_options = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
    return bool(card_options)


def selection_has_visible_cards(state: dict[str, Any]) -> bool:
    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    visible_cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
    return bool(visible_cards)


def selection_action_pending(state: dict[str, Any], actions: list[str]) -> bool:
    action_set = set(actions)
    if "select_deck_card" in action_set and selection_has_visible_cards(state):
        return True
    if "confirm_selection" in action_set:
        return True
    return False


def compact_reasons(decision: dict[str, Any], limit: int = 2) -> str:
    reasons = [str(item).strip() for item in list(decision.get("reasons", []) or []) if str(item).strip()]
    return " | ".join(reasons[:limit])


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        text = str(value or "").strip()
        return int(text) if text else None
    except (TypeError, ValueError):
        return None


def _first_int(*values: Any) -> int | None:
    for value in values:
        parsed = _int_or_none(value)
        if isinstance(parsed, int):
            return parsed
    return None


def _normalized_text(value: Any) -> str:
    return "".join(ch for ch in str(value or "").strip().lower() if ch.isalnum())


def _float_or(value: Any, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return float(default)
    if parsed != parsed:
        return float(default)
    return parsed


def _clamp_confidence(value: Any, default: float = 0.0) -> float:
    return max(0.0, min(1.0, _float_or(value, default)))


def _short_text(value: Any, limit: int = 220) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _entity_name(value: Any, *, fallback: str = "") -> str:
    if isinstance(value, dict):
        for key in ("name", "label", "title", "id"):
            text = str(value.get(key, "") or "").strip()
            if text:
                return text
    text = str(value or "").strip()
    return text or fallback


def _card_name(card: Any) -> str:
    if not isinstance(card, dict):
        return _entity_name(card)
    name = _entity_name(card, fallback="Card")
    if bool(card.get("upgraded")) and "+" not in name:
        return f"{name}+"
    return name


def _available_action_details(state: dict[str, Any]) -> list[dict[str, Any]]:
    inline = state.get("available_action_details")
    if isinstance(inline, list) and inline:
        return [item for item in inline if isinstance(item, dict)]
    try:
        details = api_layer.get_available_actions_details()
    except Exception:
        details = []
    return [item for item in details if isinstance(item, dict)]


def _summarize_available_actions(state: dict[str, Any], actions: list[str]) -> list[dict[str, Any]]:
    action_details = _available_action_details(state)
    by_name = {
        str(item.get("name", "") or "").strip(): item
        for item in action_details
        if str(item.get("name", "") or "").strip()
    }
    summarized: list[dict[str, Any]] = []
    for name in actions:
        detail = by_name.get(name, {})
        entry: dict[str, Any] = {"name": name}
        if bool(detail.get("requires_index")):
            entry["requires_index"] = True
        if bool(detail.get("requires_target")):
            entry["requires_target"] = True
        option_indices = [
            int(item)
            for item in list(detail.get("option_indices", []) or [])
            if isinstance(item, int)
        ]
        if option_indices:
            entry["option_indices"] = option_indices
        summarized.append(entry)
    return summarized


def _is_ironclad_marker(*values: Any) -> bool:
    normalized = " ".join(_normalized_text(value) for value in values if str(value or "").strip())
    return any(token in normalized for token in ("ironclad", "warrior", "战士", "铁甲战士"))


def _timeline_options(state: dict[str, Any]) -> list[dict[str, Any]]:
    timeline = state.get("timeline", {}) if isinstance(state.get("timeline"), dict) else {}
    selected_index = _first_int(
        timeline.get("selected_epoch_index"),
        timeline.get("selected_option_index"),
        timeline.get("selected_index"),
    )
    selected_label = str(
        timeline.get("selected_epoch_name", timeline.get("selected_label", timeline.get("selected_name", ""))) or ""
    ).strip()
    raw_options: list[Any] = []
    for key in ("options", "epochs", "epoch_options", "items"):
        value = timeline.get(key)
        if isinstance(value, list) and value:
            raw_options = value
            break

    normalized: list[dict[str, Any]] = []
    for fallback_index, option in enumerate(raw_options):
        if not isinstance(option, dict):
            continue
        option_index = _first_int(option.get("index"), option.get("option_index"), fallback_index)
        label = str(
            option.get("label", option.get("title", option.get("name", option.get("epoch_name", f"Epoch {fallback_index}"))))
            or f"Epoch {fallback_index}"
        ).strip()
        normalized.append(
            {
                "index": option_index,
                "label": label,
                "enabled": bool(option.get("is_enabled", option.get("enabled", not option.get("is_locked", False)))),
                "selected": bool(option.get("is_selected", False))
                or (isinstance(selected_index, int) and option_index == selected_index)
                or (selected_label and label == selected_label),
            }
        )
    return normalized


def _character_options(state: dict[str, Any]) -> list[dict[str, Any]]:
    character_select = state.get("character_select", {}) if isinstance(state.get("character_select"), dict) else {}
    if not character_select:
        character_select = state.get("menu", {}) if isinstance(state.get("menu"), dict) else {}
    selected_index = _first_int(
        character_select.get("selected_index"),
        character_select.get("selected_character_index"),
    )
    selected_id = str(character_select.get("selected_character_id", "") or "").strip()
    selected_name = str(character_select.get("selected_character_name", "") or "").strip()
    raw_options: list[Any] = []
    for key in ("characters", "options", "available_characters", "items"):
        value = character_select.get(key)
        if isinstance(value, list) and value:
            raw_options = value
            break

    normalized: list[dict[str, Any]] = []
    for fallback_index, option in enumerate(raw_options):
        if not isinstance(option, dict):
            continue
        option_index = _first_int(option.get("index"), option.get("option_index"), fallback_index)
        character_id = str(option.get("character_id", option.get("id", "")) or "").strip()
        label = str(
            option.get("label", option.get("title", option.get("name", character_id or f"Character {fallback_index}")))
            or (character_id or f"Character {fallback_index}")
        ).strip()
        normalized.append(
            {
                "index": option_index,
                "label": label,
                "character_id": character_id,
                "enabled": bool(option.get("is_enabled", option.get("enabled", not option.get("is_locked", False)))),
                "selected": bool(option.get("is_selected", False))
                or (isinstance(selected_index, int) and option_index == selected_index)
                or _is_ironclad_marker(character_id, label) and _is_ironclad_marker(selected_id, selected_name),
            }
        )
    return normalized


def _looks_like_pre_run_state(screen: str, actions: list[str]) -> bool:
    action_set = set(actions)
    return bool(action_set & PRE_RUN_ACTIONS) and screen not in ACTIVE_RUN_SCREENS and screen not in RUN_COMPLETION_SCREENS


def _looks_like_active_run_state(state: dict[str, Any], screen: str, actions: list[str]) -> bool:
    if screen in ACTIVE_RUN_SCREENS or bool(state.get("in_combat")):
        return True
    if _looks_like_pre_run_state(screen, actions):
        return False
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    if any(run.get(key) is not None for key in ("floor", "deck", "current_hp", "character_id", "character_name")):
        return True
    return False


def _looks_like_run_over_state(state: dict[str, Any], screen: str, actions: list[str]) -> bool:
    if screen in RUN_COMPLETION_SCREENS:
        return True
    if "return_to_main_menu" in set(actions):
        return True
    return isinstance(state.get("game_over"), dict)


def _inferred_scene_from_actions(screen: str, actions: list[str]) -> str:
    if screen in DECISION_BUILDERS or screen in CUSTOM_SCENE_BUILDERS or screen in {"CHEST", "TREASURE"}:
        return screen
    action_set = set(actions)
    if "choose_map_node" in action_set:
        return "MAP"
    if "choose_event_option" in action_set:
        return "EVENT"
    if "choose_rest_option" in action_set:
        return "REST"
    if {"open_shop_inventory", "close_shop_inventory", "buy_card", "buy_relic", "buy_potion", "remove_card_at_shop"} & action_set:
        return "SHOP"
    if {"choose_treasure_relic", "open_chest"} & action_set:
        return "TREASURE"
    if _has_actionable_combat_action(actions):
        return "COMBAT"
    return screen


def _player_rule_state(state: dict[str, Any]) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    floor = run.get("floor", state.get("floor", 1))
    return {
        "hp": run.get("current_hp", state.get("current_hp", 70)),
        "max_hp": run.get("max_hp", state.get("max_hp", 80)),
        "gold": run.get("gold", state.get("gold", 99)),
        "floor": floor if isinstance(floor, int) else 1,
        "relics": list(run.get("relics", []) or []),
        "deck": list(run.get("deck", []) or []),
        "potions": list(run.get("potions", []) or []),
    }


def _summarize_run_context(state: dict[str, Any]) -> dict[str, Any]:
    player = _player_rule_state(state)
    relics = list(player.get("relics", []) or [])
    deck = list(player.get("deck", []) or [])
    potions = list(player.get("potions", []) or [])
    potion_names = []
    for potion in potions[:10]:
        name = _entity_name(potion)
        if name:
            potion_names.append(name)
    return {
        "floor": _int_or_none(player.get("floor")),
        "hp": _int_or_none(player.get("hp")),
        "max_hp": _int_or_none(player.get("max_hp")),
        "gold": _int_or_none(player.get("gold")),
        "deck_size": len(deck),
        "deck_cards": [_card_name(card) for card in deck[:40]],
        "relics": [_entity_name(relic) for relic in relics[:20]],
        "potions": potion_names,
    }


def _shop_session_key(state: dict[str, Any]) -> str:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    floor = _first_int(run.get("floor"), state.get("floor"))
    gold = _first_int(run.get("gold"), state.get("gold"))
    run_id = str(state.get("run_id", "") or "").strip()
    return f"{run_id}|{floor if isinstance(floor, int) else '-'}|{gold if isinstance(gold, int) else '-'}"


def _mark_shop_exit_pending(state: dict[str, Any], *, seconds: float = 3.0) -> None:
    AUTOPLAY_RUNTIME_STATE["shop_exit_pending_key"] = _shop_session_key(state)
    AUTOPLAY_RUNTIME_STATE["shop_exit_pending_until"] = time.monotonic() + max(0.5, float(seconds))


def _shop_exit_pending(state: dict[str, Any], actions: list[str]) -> bool:
    shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
    if bool(shop.get("is_open")):
        return False
    if "open_shop_inventory" not in set(actions):
        return False
    pending_key = str(AUTOPLAY_RUNTIME_STATE.get("shop_exit_pending_key", "") or "").strip()
    if not pending_key or pending_key != _shop_session_key(state):
        return False
    deadline = float(AUTOPLAY_RUNTIME_STATE.get("shop_exit_pending_until", 0.0) or 0.0)
    return time.monotonic() < deadline


def _enemy_intent_damage(enemy: dict[str, Any]) -> int:
    intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
    total = 0
    for intent in intents:
        if not isinstance(intent, dict):
            continue
        damage = _int_or_none(intent.get("total_damage"))
        if isinstance(damage, int) and damage > 0:
            total += damage
    return total


def _combat_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []

    player_snapshot = {
        "current_hp": _first_int(player.get("current_hp"), run.get("current_hp"), state.get("current_hp")),
        "max_hp": _first_int(player.get("max_hp"), run.get("max_hp"), state.get("max_hp")),
        "block": _first_int(player.get("block"), combat.get("block"), state.get("block")),
        "energy": _first_int(player.get("energy"), combat.get("energy"), state.get("energy")),
        "incoming_damage": _first_int(combat.get("incoming_damage"), state.get("incoming_damage")),
    }

    enemy_snapshot = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        enemy_snapshot.append(
            {
                "index": _int_or_none(enemy.get("index")),
                "name": str(enemy.get("name", "") or "").strip(),
                "current_hp": _int_or_none(enemy.get("current_hp")),
                "max_hp": _int_or_none(enemy.get("max_hp")),
                "intent_damage": _enemy_intent_damage(enemy),
            }
        )
    computed_incoming_damage = sum(
        int(enemy.get("intent_damage", 0) or 0)
        for enemy in enemy_snapshot
        if isinstance(enemy, dict)
    )
    if not isinstance(player_snapshot.get("incoming_damage"), int):
        player_snapshot["incoming_damage"] = computed_incoming_damage

    return {
        "player": player_snapshot,
        "enemies": enemy_snapshot,
    }


def _combat_preview_summary(preview: dict[str, Any]) -> dict[str, Any]:
    return {
        "projected_damage": _int_or_none(preview.get("projected_damage")),
        "projected_block_delta": _int_or_none(preview.get("projected_block_delta")),
        "projected_unblocked_after": _int_or_none(preview.get("projected_unblocked_after")),
        "projected_incoming_after": _int_or_none(preview.get("projected_incoming_after")),
        "projected_block_after": _int_or_none(preview.get("projected_block_after")),
        "remaining_energy": _int_or_none(preview.get("remaining_energy")),
        "projected_kill_count": _int_or_none(preview.get("projected_kill_count")),
        "target_name": str(preview.get("target_name", "") or "").strip(),
    }


def _has_actionable_combat_action(actions: list[str]) -> bool:
    action_set = set(actions)
    return "play_card" in action_set or "end_turn" in action_set


def _discardable_potions(state: dict[str, Any]) -> list[dict[str, Any]]:
    potions = list(_player_rule_state(state).get("potions", []) or [])
    results: list[dict[str, Any]] = []
    for potion in potions:
        if not isinstance(potion, dict):
            continue
        option_index = _int_or_none(potion.get("index", potion.get("slot")))
        if not isinstance(option_index, int):
            continue
        if potion.get("occupied") is False:
            continue
        if not bool(potion.get("can_discard", False)):
            continue
        results.append(dict(potion))
    return results


def _potion_keep_score(potion: dict[str, Any]) -> float:
    rarity = str(potion.get("rarity", "") or "").strip().lower()
    usage = str(potion.get("usage", "") or "").strip().lower()
    potion_id = _normalized_text(potion.get("potion_id"))
    name = _normalized_text(potion.get("name"))
    score = {
        "rare": 4.0,
        "uncommon": 2.5,
        "common": 1.0,
    }.get(rarity, 1.2)
    if bool(potion.get("can_use", False)):
        score += 0.7
    if usage == "combatonly":
        score += 0.2
    elif usage:
        score += 0.5
    if bool(potion.get("requires_target", False)):
        score -= 0.1
    for token in ("fairy", "ghost", "ambrosia", "duplication", "smokes", "essenceofsteel", "liquidbronze"):
        if token in potion_id or token in name:
            score += 2.2
    for token in ("weak", "vulnerable", "swift", "fire", "explosive", "poison", "powdereddemise"):
        if token in potion_id or token in name:
            score -= 0.35
    return score


def build_potion_overlay_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    if "discard_potion" not in action_set:
        return None
    if _has_actionable_combat_action(actions) or "use_potion" in action_set:
        return None

    candidates = _discardable_potions(state)
    if not candidates:
        return None

    candidates.sort(
        key=lambda potion: (
            _potion_keep_score(potion),
            _int_or_none(potion.get("index", potion.get("slot"))) if isinstance(_int_or_none(potion.get("index", potion.get("slot"))), int) else 99,
        )
    )
    chosen = candidates[0]
    option_index = _int_or_none(chosen.get("index", chosen.get("slot")))
    if not isinstance(option_index, int):
        return None
    potion_name = str(chosen.get("name", chosen.get("potion_id", "Potion")) or "Potion").strip()
    rarity = str(chosen.get("rarity", "") or "").strip()
    reason = f"Only a potion-discard overlay is actionable, so autoplay drops the lowest-priority held potion `{potion_name}`."
    if rarity:
        reason += f" Current rarity={rarity}."
    return _plan(
        "discard_potion",
        label=f"Discard {potion_name}".strip(),
        confidence=0.76,
        source="autoplay_potion_overlay",
        reasons=[reason],
        option_index=option_index,
    )


def build_generic_overlay_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    if "overlay_press" not in action_set:
        return None

    overlay = state.get("overlay", {}) if isinstance(state.get("overlay"), dict) else {}
    buttons = [button for button in list(overlay.get("buttons", []) or []) if isinstance(button, dict)]
    available_indexes: set[int] = set()
    for detail in list(state.get("available_action_details", []) or []):
        if not isinstance(detail, dict):
            continue
        if str(detail.get("name", "") or "").strip() != "overlay_press":
            continue
        available_indexes = {
            int(item)
            for item in list(detail.get("option_indices", []) or [])
            if isinstance(item, int)
        }
        break

    def _button_is_enabled(button: dict[str, Any]) -> bool:
        option_index = _int_or_none(button.get("index"))
        if not isinstance(option_index, int):
            return False
        if available_indexes and option_index not in available_indexes:
            return False
        return bool(button.get("is_enabled", True))

    enabled_buttons = [button for button in buttons if _button_is_enabled(button)]
    if not enabled_buttons and available_indexes:
        enabled_buttons = [{"index": index, "text": f"Overlay Option {index}"} for index in sorted(available_indexes)]

    confirm_button = next((button for button in enabled_buttons if bool(button.get("is_confirm", False))), None)
    if confirm_button is not None:
        option_index = _int_or_none(confirm_button.get("index"))
        if isinstance(option_index, int):
            label = str(confirm_button.get("text", confirm_button.get("name", "Confirm Overlay")) or "Confirm Overlay").strip()
            return _plan(
                "overlay_press",
                label=label,
                confidence=0.98,
                source="autoplay_overlay_confirm",
                reasons=["The overlay exposes a confirm-like button, so autoplay advances through it."],
                option_index=option_index,
            )

    non_cancel_buttons = [button for button in enabled_buttons if not bool(button.get("is_cancel", False))]
    screen_type = str(overlay.get("screen_type", "") or "").strip()
    if screen_type == "NChooseABundleSelectionScreen":
        chosen = non_cancel_buttons[0] if non_cancel_buttons else (enabled_buttons[0] if enabled_buttons else None)
        option_index = _int_or_none((chosen or {}).get("index"))
        if isinstance(option_index, int):
            return _plan(
                "overlay_press",
                label="Choose Bundle 1",
                confidence=0.56,
                source="autoplay_bundle_overlay_fallback",
                reasons=[
                    "Scroll Boxes opened a bundle-selection overlay, but the current spectator payload does not expose bundle contents yet.",
                    "Autoplay picks the first enabled bundle slot deterministically to keep the run moving.",
                ],
                option_index=option_index,
            )

    if len(non_cancel_buttons) == 1:
        chosen = non_cancel_buttons[0]
        option_index = _int_or_none(chosen.get("index"))
        if isinstance(option_index, int):
            label = str(chosen.get("text", chosen.get("name", f"Overlay Option {option_index}")) or f"Overlay Option {option_index}").strip()
            return _plan(
                "overlay_press",
                label=label,
                confidence=0.9,
                source="autoplay_single_overlay_option",
                reasons=["Only one non-cancel overlay button is actionable, so autoplay presses it."],
                option_index=option_index,
            )

    if non_cancel_buttons:
        chosen = non_cancel_buttons[0]
        option_index = _int_or_none(chosen.get("index"))
        if isinstance(option_index, int):
            label = str(chosen.get("text", chosen.get("name", f"Overlay Option {option_index}")) or f"Overlay Option {option_index}").strip()
            return _plan(
                "overlay_press",
                label=label,
                confidence=0.52,
                source="autoplay_generic_overlay_fallback",
                reasons=[
                    f"Unhandled overlay type `{screen_type or 'generic_overlay'}` is active.",
                    "Autoplay falls back to the first enabled non-cancel overlay button to avoid blocking.",
                ],
                option_index=option_index,
            )

    return None


def _plan(
    action_name: str,
    *,
    label: str,
    confidence: float,
    source: str,
    reasons: list[str],
    option_index: int | None = None,
    target_index: int | None = None,
    **extras: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action_name": action_name,
        "label": label,
        "confidence": round(float(confidence), 2),
        "source": source,
        "reasons": reasons,
    }
    if isinstance(option_index, int):
        payload["option_index"] = option_index
    if isinstance(target_index, int):
        payload["target_index"] = target_index
    for key, value in extras.items():
        if value is None:
            continue
        payload[key] = value
    return payload


def _selection_prompt_text(state: dict[str, Any]) -> str:
    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    parts = [
        str(selection.get("prompt", "") or "").strip(),
        str(event.get("title", "") or "").strip(),
        str(event.get("description", "") or "").strip(),
    ]
    return " ".join(part for part in parts if part)


def _compact_card_catalog_entry(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "card_id": str(card.get("card_id", "") or "").strip(),
        "name": str(card.get("name", "") or "").strip(),
        "cost": _int_or_none(card.get("cost")),
        "has_x_cost": bool(card.get("has_x_cost", False)),
        "card_type": str(card.get("card_type", "") or "").strip(),
        "target_type": str(card.get("target_type", "") or "").strip(),
        "rarity": str(card.get("rarity", "") or "").strip(),
        "base_damage": _int_or_none(card.get("base_damage")),
        "base_block": _int_or_none(card.get("base_block")),
        "keywords": [str(item).strip() for item in list(card.get("keywords", []) or []) if str(item).strip()][:6],
        "effect_text": _short_text(card.get("effect_text", ""), 180),
    }


def _lookup_runtime_card_info(card: dict[str, Any]) -> dict[str, Any] | None:
    getter = getattr(skills, "get_card_catalog_entry", None)
    if not callable(getter):
        return None

    lookup_key = (
        str(card.get("card_id", "") or "").strip()
        or str(card.get("name", "") or "").strip()
    )
    if not lookup_key:
        return None

    try:
        payload = getter(
            lookup_key,
            upgraded=bool(card.get("upgraded", False)),
            pool=card.get("pool"),
        )
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return _compact_card_catalog_entry(payload)


def _combat_enemy_intents(enemy: dict[str, Any]) -> list[dict[str, Any]]:
    intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
    summarized: list[dict[str, Any]] = []
    for intent in intents[:3]:
        if not isinstance(intent, dict):
            continue
        summarized.append(
            {
                "intent_type": str(intent.get("intent_type", "") or "").strip(),
                "label": str(intent.get("label", "") or "").strip(),
                "damage": _int_or_none(intent.get("damage")),
                "hits": _int_or_none(intent.get("hits")),
                "total_damage": _int_or_none(intent.get("total_damage")),
            }
        )
    return summarized


def _combat_scene_summary(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []

    hand_cards = []
    for card in hand[:10]:
        if not isinstance(card, dict):
            continue
        live_card = {
            "card_index": _int_or_none(card.get("index")),
            "name": _card_name(card),
            "energy_cost": _int_or_none(card.get("energy_cost", card.get("cost"))),
            "star_cost": _int_or_none(card.get("star_cost")),
            "playable": bool(card.get("playable", False)),
            "requires_target": bool(card.get("requires_target", False)),
            "card_type": str(card.get("card_type", "") or "").strip(),
            "upgraded": bool(card.get("upgraded", False)),
            "exhausts": bool(card.get("exhausts", False)),
            "ethereal": bool(card.get("ethereal", False)),
            "unplayable_reason": str(card.get("unplayable_reason", "") or "").strip(),
        }
        runtime_card = _lookup_runtime_card_info(card)
        if runtime_card:
            live_card["catalog"] = runtime_card
        hand_cards.append(live_card)

    enemy_rows = []
    for enemy in enemies[:5]:
        if not isinstance(enemy, dict):
            continue
        row = {
            "target_index": _int_or_none(enemy.get("index")),
            "name": str(enemy.get("name", "") or "").strip(),
            "current_hp": _int_or_none(enemy.get("current_hp")),
            "max_hp": _int_or_none(enemy.get("max_hp")),
            "block": _int_or_none(enemy.get("block")),
            "is_alive": bool(enemy.get("is_alive", True)),
            "intent_damage": _enemy_intent_damage(enemy),
            "intents": _combat_enemy_intents(enemy),
        }
        enemy_rows.append(row)

    monster_guide_text = ""
    monster_guide = getattr(skills, "query_monster_guide", None)
    if callable(monster_guide):
        try:
            monster_guide_text = _short_text(monster_guide(request_state=state), 360)
        except Exception:
            monster_guide_text = ""

    potion_rows = []
    for potion in list(_player_rule_state(state).get("potions", []) or [])[:5]:
        if not isinstance(potion, dict):
            continue
        potion_rows.append(
            {
                "option_index": _int_or_none(potion.get("index", potion.get("slot"))),
                "name": _entity_name(potion),
                "can_use": bool(potion.get("can_use", False)),
                "can_discard": bool(potion.get("can_discard", False)),
                "requires_target": bool(potion.get("requires_target", False)),
            }
        )

    return {
        "player": {
            "current_hp": _first_int(player.get("current_hp"), state.get("current_hp")),
            "max_hp": _first_int(player.get("max_hp"), state.get("max_hp")),
            "block": _int_or_none(player.get("block")),
            "energy": _int_or_none(player.get("energy", combat.get("energy"))),
            "incoming_damage": _first_int(combat.get("incoming_damage"), state.get("incoming_damage")),
        },
        "hand": hand_cards,
        "enemies": enemy_rows,
        "potions": potion_rows,
        "monster_guide": monster_guide_text,
    }


def _summarize_scene_for_llm(state: dict[str, Any], screen: str) -> dict[str, Any]:
    if screen == "COMBAT":
        return _combat_scene_summary(state)

    if screen == "MAP":
        raw_nodes = state.get("map", {}).get("available_nodes", []) if isinstance(state.get("map"), dict) else []
        nodes = []
        for node in raw_nodes:
            if not isinstance(node, dict):
                continue
            option_index = _int_or_none(node.get("index"))
            if not isinstance(option_index, int):
                continue
            node_type = node.get("node_type", node.get("type"))
            nodes.append(
                {
                    "option_index": option_index,
                    "label": str(node.get("label", "") or "").strip() or map_node_label(node_type),
                    "node_type": str(node_type or "").strip(),
                    "row": _int_or_none(node.get("row")),
                    "col": _int_or_none(node.get("col")),
                }
            )
        return {"available_nodes": nodes}

    if screen == "SHOP":
        shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
        return {
            "is_open": bool(shop.get("is_open")),
            "cards": [
                {
                    "option_index": _int_or_none(item.get("index")),
                    "name": _entity_name(item),
                    "price": _int_or_none(item.get("price")),
                    "available": bool(item.get("available", True)),
                }
                for item in list(shop.get("cards", []) or [])
                if isinstance(item, dict)
            ],
            "relics": [
                {
                    "option_index": _int_or_none(item.get("index")),
                    "name": _entity_name(item),
                    "price": _int_or_none(item.get("price")),
                    "available": bool(item.get("available", True)),
                }
                for item in list(shop.get("relics", []) or [])
                if isinstance(item, dict)
            ],
            "potions": [
                {
                    "option_index": _int_or_none(item.get("index")),
                    "name": _entity_name(item),
                    "price": _int_or_none(item.get("price")),
                    "available": bool(item.get("available", True)),
                }
                for item in list(shop.get("potions", []) or [])
                if isinstance(item, dict)
            ],
            "card_removal": dict(shop.get("card_removal", {}) or {}) if isinstance(shop.get("card_removal"), dict) else {},
        }

    if screen == "REST":
        rest = state.get("rest", {}) if isinstance(state.get("rest"), dict) else {}
        return {
            "options": [
                {
                    "option_index": _int_or_none(option.get("index")),
                    "title": str(option.get("title", option.get("option_id", "")) or "").strip(),
                    "description": _short_text(option.get("description", ""), 120),
                    "enabled": bool(option.get("is_enabled", True)),
                }
                for option in list(rest.get("options", []) or [])
                if isinstance(option, dict)
            ]
        }

    if screen in {"TREASURE", "CHEST"}:
        chest = state.get("chest", {}) if isinstance(state.get("chest"), dict) else {}
        return {
            "is_opened": bool(chest.get("is_opened")),
            "relic_options": [
                {
                    "option_index": _int_or_none(relic.get("index")),
                    "name": _entity_name(relic, fallback="Relic"),
                    "rarity": str(relic.get("rarity", "") or "").strip(),
                }
                for relic in list(chest.get("relic_options", []) or [])
                if isinstance(relic, dict)
            ],
        }

    if screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        return {
            "title": str(event.get("title", "") or "").strip(),
            "description": _short_text(event.get("description", ""), 360),
            "options": [
                {
                    "option_index": _int_or_none(option.get("index")),
                    "title": str(option.get("title", option.get("label", "")) or "").strip(),
                    "description": _short_text(option.get("description", ""), 140),
                    "is_locked": bool(option.get("is_locked", False)),
                }
                for option in list(event.get("options", []) or [])
                if isinstance(option, dict)
            ],
        }

    if screen == "REWARD":
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        return {
            "pending_card_choice": bool(reward.get("pending_card_choice")),
            "card_options": [
                {
                    "option_index": _int_or_none(card.get("index")),
                    "name": _card_name(card),
                }
                for card in list(reward.get("card_options", []) or [])
                if isinstance(card, dict)
            ],
            "rewards": [
                {
                    "option_index": _int_or_none(item.get("index")),
                    "reward_type": str(item.get("reward_type", "") or "").strip(),
                    "description": _short_text(item.get("description", ""), 120),
                    "claimable": bool(item.get("claimable", True)),
                }
                for item in list(reward.get("rewards", []) or [])
                if isinstance(item, dict)
            ],
        }

    if screen == "CARD_SELECTION":
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        return {
            "prompt": _selection_prompt_text(state),
            "cards": [
                {
                    "option_index": _int_or_none(card.get("index")),
                    "name": _card_name(card),
                    "card_type": str(card.get("card_type", "") or "").strip(),
                }
                for card in list(selection.get("cards", []) or [])
                if isinstance(card, dict)
            ],
        }

    overlay = state.get("overlay", {}) if isinstance(state.get("overlay"), dict) else {}
    if overlay:
        return {
            "screen_type": str(overlay.get("screen_type", "") or "").strip(),
            "buttons": [
                {
                    "option_index": _int_or_none(button.get("index")),
                    "text": str(button.get("text", button.get("name", "")) or "").strip(),
                    "is_confirm": bool(button.get("is_confirm", False)),
                    "is_cancel": bool(button.get("is_cancel", False)),
                    "enabled": bool(button.get("is_enabled", True)),
                }
                for button in list(overlay.get("buttons", []) or [])
                if isinstance(button, dict)
            ],
        }
    return {}


def _llm_prompt_payload(
    state: dict[str, Any],
    *,
    screen: str,
    actions: list[str],
    local_plan: dict[str, Any] | None,
    fallback_reason: str,
    tool_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "screen": screen,
        "planner_mode": str(AUTOPLAY_RUNTIME_CONFIG.get("planner_mode", "local_first") or "local_first"),
        "combat_mode": str(AUTOPLAY_RUNTIME_CONFIG.get("combat_mode", "local") or "local"),
        "run_context": _summarize_run_context(state),
        "scene": _summarize_scene_for_llm(state, screen),
        "legal_actions": _summarize_available_actions(state, actions),
    }
    if local_plan is not None:
        payload["local_candidate"] = {
            "action_name": str(local_plan.get("action_name", "") or "").strip(),
            "label": str(local_plan.get("label", "") or "").strip(),
            "confidence": round(_clamp_confidence(local_plan.get("confidence", 0.0)), 2),
            "source": str(local_plan.get("source", "") or "").strip(),
            "reasons": [str(item).strip() for item in list(local_plan.get("reasons", []) or []) if str(item).strip()],
            "option_index": _int_or_none(local_plan.get("option_index")),
            "card_index": _int_or_none(local_plan.get("card_index")),
            "target_index": _int_or_none(local_plan.get("target_index")),
        }
    if fallback_reason:
        payload["fallback_reason"] = fallback_reason
    if isinstance(tool_context, dict) and list(tool_context.get("used_tools", []) or []):
        payload["tool_context"] = tool_context
    return payload


def _summarize_tool_result(value: Any, *, depth: int = 0) -> Any:
    if depth >= 2:
        if isinstance(value, str):
            return _short_text(value, 180)
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return _short_text(json.dumps(value, ensure_ascii=False, default=str), 180)

    if isinstance(value, str):
        return _short_text(value, 280)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_summarize_tool_result(item, depth=depth + 1) for item in list(value)[:4]]
    if not isinstance(value, dict):
        return _short_text(str(value), 220)

    preferred_keys = (
        "profile",
        "screen",
        "state_revision",
        "scene_summary",
        "instruction",
        "stale_guard",
        "summary",
        "sys_msg",
        "direct_reply",
        "confidence",
        "recommended_next_tools",
        "reply_lock",
        "local_result",
        "scene_state",
        "turn_plan_preview",
        "chosen_action",
        "chosen_option",
        "recorded",
        "promoted_to_rule",
        "record_id",
        "rule_id",
        "steps",
    )
    summary: dict[str, Any] = {}
    for key in preferred_keys:
        if key not in value:
            continue
        item = value.get(key)
        if item in (None, "", [], {}):
            continue
        if key == "steps" and isinstance(item, list):
            summary[key] = [_summarize_tool_result(step, depth=depth + 1) for step in item[:2]]
            continue
        summary[key] = _summarize_tool_result(item, depth=depth + 1)

    if not summary:
        for key, item in list(value.items())[:6]:
            if item in (None, "", [], {}):
                continue
            summary[str(key)] = _summarize_tool_result(item, depth=depth + 1)
    return summary


def _emit_live_trace_line(prefix: str, message: str) -> None:
    text = str(message or "").strip()
    if not text:
        return
    line = f"[{now_label()}] {prefix} {text}"
    print(line)
    _append_autoplay_log_line(line)


def _emit_live_tool_call(tool_name: str, **kwargs: Any) -> None:
    if kwargs:
        rendered = ", ".join(f"{key}={_short_text(value, 80)}" for key, value in kwargs.items() if value not in (None, "", [], {}))
        if rendered:
            _emit_live_trace_line("[tool-call]", f"{tool_name}({rendered})")
            return
    _emit_live_trace_line("[tool-call]", tool_name)


def _emit_live_tool_result(tool_name: str, result: Any) -> None:
    rendered = _short_text(json.dumps(_summarize_tool_result(result), ensure_ascii=False, default=str), 420)
    _emit_live_trace_line("[tool-result]", f"{tool_name} => {rendered}")


def _safe_runtime_tool_call(tool_name: str, state: dict[str, Any], **kwargs: Any) -> tuple[bool, Any]:
    tool = getattr(skills, tool_name, None)
    if not callable(tool):
        return False, {"error": f"missing_tool:{tool_name}"}
    try:
        return True, tool(request_state=state, **kwargs)
    except Exception as error:
        return False, {"error": f"{type(error).__name__}: {error}"}


def _build_llm_tool_context(
    state: dict[str, Any],
    *,
    screen: str,
    local_plan: dict[str, Any] | None,
) -> dict[str, Any]:
    profile = str(AUTOPLAY_RUNTIME_CONFIG.get("tool_profile", "layered") or "layered").strip().lower()
    used_tools: list[str] = []
    tool_results: dict[str, Any] = {}

    def add_tool(tool_name: str, **kwargs: Any) -> None:
        _emit_live_tool_call(tool_name, **kwargs)
        ok, result = _safe_runtime_tool_call(tool_name, state, **kwargs)
        used_tools.append(tool_name)
        tool_results[tool_name] = _summarize_tool_result(result)
        if not ok:
            tool_results[tool_name] = {"error": tool_results[tool_name].get("error")} if isinstance(tool_results[tool_name], dict) else tool_results[tool_name]
        _emit_live_tool_result(tool_name, tool_results[tool_name])

    add_tool("get_planner_context", user_text="Autoplay planner context", tool_profile=profile)
    if profile in {"layered", "full"}:
        add_tool("create_planner_handoff", user_text="Autoplay planner handoff", tool_profile=profile)

    if screen == "COMBAT":
        add_tool("get_combat_context", user_text="Autoplay combat context", tool_profile=profile, max_steps=3)
        add_tool("create_combat_handoff", user_text="Autoplay combat handoff", tool_profile=profile)
        add_tool("query_monster_guide")
        add_tool("query_combat_turn_plan", max_steps=3)
        preview_card_index = _int_or_none((local_plan or {}).get("card_index"))
        preview_target_index = _int_or_none((local_plan or {}).get("target_index"))
        if (local_plan or {}).get("action_name") == "play_card" and isinstance(preview_card_index, int):
            add_tool(
                "query_combat_action_preview",
                action_name="play_card",
                card_index=preview_card_index,
                target_index=preview_target_index,
            )
    elif screen == "MAP":
        add_tool("query_route_planning")
    elif screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        add_tool("query_event_decision", event_name=str(event.get("title", "DEFAULT") or "DEFAULT").strip() or "DEFAULT")
    elif screen == "REWARD":
        add_tool("query_card_pick")
    elif screen == "CARD_SELECTION":
        prompt_text = _selection_prompt_text(state).lower()
        if "remove" in prompt_text or "删" in prompt_text:
            add_tool("query_card_remove")
        else:
            add_tool("query_card_pick")
    elif screen == "SHOP":
        add_tool("query_shop_analysis")
    elif screen in {"GAME_OVER", "VICTORY", "DEFEAT"}:
        add_tool("query_run_postmortem")

    return {
        "profile": profile,
        "used_tools": used_tools,
        "results": tool_results,
    }


def _autoplay_tool_surface(profile: str, screen: str) -> list[str]:
    base = ["get_game_state", "get_available_actions"]
    if profile in {"layered", "full"}:
        base.extend(["get_shared_scene_snapshot", "get_planner_context"])
    if profile == "full":
        base.extend(["get_phase_snapshot", "get_structured_scene_state"])

    if screen == "COMBAT":
        base.append("query_combat_turn_plan")
        if profile in {"layered", "full"}:
            base.extend(["query_monster_guide", "query_combat_action_preview", "create_combat_handoff"])
        if profile == "full":
            base.extend(["query_combat_rl_state", "query_combat_teacher_solution"])
    elif screen == "MAP":
        base.append("query_route_planning")
    elif screen == "EVENT":
        base.append("query_event_decision")
        if profile in {"layered", "full"}:
            base.append("complete_event_handoff")
    elif screen == "REWARD":
        base.append("query_card_pick")
    elif screen == "CARD_SELECTION":
        base.extend(["query_card_pick", "query_card_remove"])
    elif screen == "SHOP":
        base.append("query_shop_analysis")
    elif screen in {"GAME_OVER", "VICTORY", "DEFEAT"}:
        base.append("query_run_postmortem")

    base.append("execute_action")
    return list(dict.fromkeys(base))


def _state_trace_summary(state: dict[str, Any], *, screen: str, actions: list[str]) -> str:
    run = _summarize_run_context(state)
    parts: list[str] = []
    floor = _int_or_none(run.get("floor"))
    hp = _int_or_none(run.get("hp"))
    max_hp = _int_or_none(run.get("max_hp"))
    gold = _int_or_none(run.get("gold"))
    if isinstance(floor, int):
        parts.append(f"floor={floor}")
    if isinstance(hp, int):
        parts.append(f"hp={hp}/{max_hp}" if isinstance(max_hp, int) else f"hp={hp}")
    if isinstance(gold, int):
        parts.append(f"gold={gold}")

    if screen == "COMBAT":
        snapshot = _combat_snapshot(state)
        enemies = snapshot.get("enemies", []) if isinstance(snapshot.get("enemies"), list) else []
        alive = [enemy for enemy in enemies if isinstance(enemy, dict) and (enemy.get("current_hp") or 0) != 0]
        if alive:
            enemy_names = [str(enemy.get("name", "") or "Enemy").strip() for enemy in alive[:3]]
            parts.append("encounter=" + ", ".join(name for name in enemy_names if name))
        player = snapshot.get("player", {}) if isinstance(snapshot.get("player"), dict) else {}
        energy = _int_or_none(player.get("energy"))
        incoming = _int_or_none(player.get("incoming_damage"))
        if isinstance(energy, int):
            parts.append(f"energy={energy}")
        if isinstance(incoming, int):
            parts.append(f"incoming={incoming}")
    elif screen == "MAP":
        visible_nodes = build_visible_map_nodes(state)
        if visible_nodes:
            labels = [str(item.get("display_label", "") or item.get("label", "") or "").strip() for item in visible_nodes[:3]]
            labels = [item for item in labels if item]
            if labels:
                parts.append("branches=" + ", ".join(labels))
    elif screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        title = str(event.get("title", "") or "").strip()
        if title:
            parts.append(f"event={title}")
    elif screen == "SHOP":
        shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
        card_count = len(list(shop.get("cards", []) or []))
        relic_count = len(list(shop.get("relics", []) or []))
        parts.append(f"shop_cards={card_count}")
        parts.append(f"shop_relics={relic_count}")
    elif screen in {"REWARD", "CARD_SELECTION"}:
        pending = state.get("reward", {}) if screen == "REWARD" and isinstance(state.get("reward"), dict) else {}
        if screen == "CARD_SELECTION":
            pending = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        card_count = len(list(pending.get("card_options", pending.get("cards", [])) or []))
        if card_count:
            parts.append(f"visible_cards={card_count}")

    if actions:
        parts.append("actions=" + ", ".join(actions[:5]))
    return " | ".join(parts)


def _compact_plan_candidate(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(plan, dict):
        return None
    payload = {
        "action_name": str(plan.get("action_name", "") or "").strip(),
        "label": str(plan.get("label", "") or "").strip(),
        "confidence": round(_clamp_confidence(plan.get("confidence", 0.0)), 2),
        "source": str(plan.get("source", "") or "").strip(),
        "reasons": [str(item).strip() for item in list(plan.get("reasons", []) or []) if str(item).strip()][:2],
    }
    for key in ("option_index", "card_index", "target_index", "target_name"):
        value = plan.get(key)
        if value not in (None, "", [], {}):
            payload[key] = value
    return payload


def _attach_decision_trace(
    selected_plan: dict[str, Any],
    *,
    state: dict[str, Any],
    screen: str,
    actions: list[str],
    selection_path: str,
    local_plan: dict[str, Any] | None,
    local_reason: str,
    fallback_reason: str,
    llm_plan: dict[str, Any] | None,
    llm_reason: str,
    llm_tool_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile = str(AUTOPLAY_RUNTIME_CONFIG.get("tool_profile", "layered") or "layered").strip().lower()
    trace = {
        "profile": profile,
        "trace_mode": str(AUTOPLAY_RUNTIME_CONFIG.get("decision_trace", "detailed") or "detailed").strip().lower(),
        "screen": screen,
        "state_revision": state_fingerprint(state),
        "state_summary": _state_trace_summary(state, screen=screen, actions=actions),
        "tool_surface": _autoplay_tool_surface(profile, screen),
        "selection_path": selection_path,
        "local_reason": str(local_reason or "").strip(),
        "fallback_reason": str(fallback_reason or "").strip(),
        "llm_reason": str(llm_reason or "").strip(),
        "selected_action": _compact_plan_candidate(selected_plan),
        "local_candidate": _compact_plan_candidate(local_plan),
        "llm_candidate": _compact_plan_candidate(llm_plan),
    }
    if isinstance(llm_tool_context, dict):
        trace["llm_used_tools"] = list(llm_tool_context.get("used_tools", []) or [])
        trace["llm_tool_results"] = dict(llm_tool_context.get("results", {}) or {})
    selected_plan["decision_trace"] = trace
    return selected_plan


def _emit_decision_trace(plan: dict[str, Any]) -> None:
    trace = plan.get("decision_trace")
    if not isinstance(trace, dict):
        return

    mode = str(AUTOPLAY_RUNTIME_CONFIG.get("decision_trace", "detailed") or "detailed").strip().lower()
    if mode == "json":
        print(json.dumps({"decision_trace": trace}, ensure_ascii=False))
        return

    tool_surface = list(trace.get("tool_surface", []) or [])
    selected = trace.get("selected_action") if isinstance(trace.get("selected_action"), dict) else {}
    local_candidate = trace.get("local_candidate") if isinstance(trace.get("local_candidate"), dict) else {}
    llm_candidate = trace.get("llm_candidate") if isinstance(trace.get("llm_candidate"), dict) else {}
    llm_used_tools = list(trace.get("llm_used_tools", []) or [])
    selection_path = str(trace.get("selection_path", "") or "").strip()

    if mode == "compact":
        surface_text = " -> ".join(tool_surface[:5])
        print(
            "  trace: "
            f"profile={trace.get('profile', '')} | path={selection_path or 'local_only'} | "
            f"surface={surface_text}"
        )
        return

    print(
        "  trace: "
        f"profile={trace.get('profile', '')} | path={selection_path or 'local_only'} | "
        f"revision={trace.get('state_revision', '')}"
    )
    state_summary = str(trace.get("state_summary", "") or "").strip()
    if state_summary:
        print(f"  state: {state_summary}")
    if tool_surface:
        print("  surface: " + " -> ".join(tool_surface))
    if llm_used_tools:
        print("  llm_tools: " + ", ".join(llm_used_tools))
    if selected:
        print(
            "  selected: "
            f"{selected.get('action_name', '')} | conf={float(selected.get('confidence', 0.0) or 0.0):.2f} | "
            f"source={selected.get('source', '')}"
        )
    if local_candidate:
        print(
            "  local_candidate: "
            f"{local_candidate.get('action_name', '')} | conf={float(local_candidate.get('confidence', 0.0) or 0.0):.2f} | "
            f"source={local_candidate.get('source', '')}"
        )
    local_reason = str(trace.get("local_reason", "") or "").strip()
    if local_reason:
        print(f"  local_path_note: {local_reason}")
    fallback_reason = str(trace.get("fallback_reason", "") or "").strip()
    if fallback_reason:
        print(f"  fallback_trigger: {fallback_reason}")
    if llm_candidate:
        print(
            "  llm_candidate: "
            f"{llm_candidate.get('action_name', '')} | conf={float(llm_candidate.get('confidence', 0.0) or 0.0):.2f} | "
            f"source={llm_candidate.get('source', '')}"
        )
    llm_reason = str(trace.get("llm_reason", "") or "").strip()
    if llm_reason:
        print(f"  llm_note: {llm_reason}")


def _event_visible_options(state: dict[str, Any]) -> list[dict[str, Any]]:
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    raw_options = event.get("options", []) if isinstance(event.get("options"), list) else []
    normalized: list[dict[str, Any]] = []

    for option in raw_options:
        if not isinstance(option, dict):
            continue
        option_index = _int_or_none(option.get("index"))
        normalized.append(
            {
                "index": option_index,
                "title": str(option.get("title", option.get("label", option.get("name", ""))) or "").strip(),
                "description": str(option.get("description", "") or "").strip(),
                "label": str(option.get("label", option.get("title", option.get("description", ""))) or "").strip(),
                "is_locked": bool(option.get("is_locked", False)),
            }
        )

    if normalized:
        return normalized

    try:
        event_scene = build_event_scene_state(state).to_dict()
    except Exception:
        event_scene = {}
    pending_options = event_scene.get("options", []) if isinstance(event_scene.get("options"), list) else []
    for option in pending_options:
        if not isinstance(option, dict):
            continue
        metadata = option.get("metadata", {}) if isinstance(option.get("metadata"), dict) else {}
        option_index = _int_or_none(option.get("index"))
        normalized.append(
            {
                "index": option_index,
                "title": str(option.get("label", option.get("option_id", "")) or "").strip(),
                "description": str(metadata.get("description", "") or "").strip(),
                "label": str(option.get("label", option.get("option_id", "")) or "").strip(),
                "is_locked": not bool(option.get("enabled", True)),
            }
        )
    return normalized


def build_generic_event_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    if "choose_event_option" not in set(actions):
        return None

    options = [option for option in _event_visible_options(state) if isinstance(option, dict)]
    enabled_options = [
        option
        for option in options
        if not bool(option.get("is_locked", False)) and isinstance(_int_or_none(option.get("index")), int)
    ]
    if not enabled_options:
        return None

    if len(enabled_options) == 1:
        only_option = enabled_options[0]
        option_index = _int_or_none(only_option.get("index"))
        if isinstance(option_index, int):
            label = str(only_option.get("title", only_option.get("label", f"Event Option {option_index}")) or f"Event Option {option_index}").strip()
            return _plan(
                "choose_event_option",
                label=label,
                confidence=1.0,
                source="autoplay_event_fallback",
                reasons=["Only one event option is currently available."],
                option_index=option_index,
            )

    player_state = _player_rule_state(state)
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    event_name = str(event.get("title", "") or "").strip()
    priority_getter = getattr(skills, "get_event_priority", None)
    matcher = getattr(skills, "_match_event_option_from_rule", None)
    if event_name and callable(priority_getter) and callable(matcher):
        try:
            priority_result = priority_getter(event_name, player_state)
        except Exception:
            priority_result = {}
        best = priority_result.get("recommended") if isinstance(priority_result, dict) else None
        best_text = str((best or {}).get("text", "") or "").strip()
        if best_text and best_text != "未知选项":
            matched = matcher(enabled_options, best_text)
            option_index = _int_or_none((matched or {}).get("index"))
            if isinstance(option_index, int):
                label = str((matched or {}).get("title", (matched or {}).get("label", f"Event Option {option_index}")) or f"Event Option {option_index}").strip()
                reason = str((best or {}).get("reason", "") or "").strip()
                reasons = [reason] if reason else ["This visible event option matches the local event-priority rule table."]
                return _plan(
                    "choose_event_option",
                    label=label,
                    confidence=0.92,
                    source="autoplay_event_priority_fallback",
                    reasons=reasons[:2],
                    option_index=option_index,
                )

    strategy_builder = getattr(skills, "get_route_strategy", None)
    strategy_info = strategy_builder(player_state) if callable(strategy_builder) else None
    scorer = getattr(skills, "_score_event_option", None)

    ranked: list[tuple[dict[str, Any], float, list[str]]] = []
    for option in enabled_options:
        score = 0.0
        reasons: list[str] = []
        if callable(scorer):
            try:
                scored = scorer(option, player_state, strategy_info)
            except Exception:
                scored = {}
            if isinstance(scored, dict):
                score = float(scored.get("score", 0.0) or 0.0)
                reasons = [str(item).strip() for item in list(scored.get("reasons", []) or []) if str(item).strip()]
        ranked.append((option, score, reasons))

    if not ranked:
        return None

    ranked.sort(key=lambda item: item[1], reverse=True)
    best_option, best_score, best_reasons = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else best_score - 2.0
    option_index = _int_or_none(best_option.get("index"))
    if not isinstance(option_index, int):
        return None
    label = str(best_option.get("title", best_option.get("label", f"Event Option {option_index}")) or f"Event Option {option_index}").strip()
    margin = float(best_score - second_score)
    confidence = 0.9 if margin >= 2.0 else 0.8 if margin >= 1.0 else 0.68
    reasons = best_reasons[:2] if best_reasons else ["Fallback event scoring preferred this visible option."]
    return _plan(
        "choose_event_option",
        label=label,
        confidence=confidence,
        source="autoplay_event_fallback",
        reasons=reasons,
        option_index=option_index,
    )


def _find_selection_option_index(cards: list[dict[str, Any]], recommended_name: str) -> int | None:
    if not recommended_name:
        return None
    recommended_norm = _normalized_text(recommended_name)
    for card in cards:
        if not isinstance(card, dict):
            continue
        card_name = str(card.get("name", card.get("label", "")) or "").strip()
        if card_name == recommended_name or _normalized_text(card_name) == recommended_norm:
            return _int_or_none(card.get("index"))
    return None


def _selection_prompt_kind(state: dict[str, Any]) -> str:
    prompt = _selection_prompt_text(state)
    prompt_norm = _normalized_text(prompt)
    if any(token in prompt_norm for token in ("remove", "purge", "删", "移除")):
        return "remove"
    if any(token in prompt_norm for token in ("transform", "变换", "转换", "蜕变")):
        return "transform"
    if any(token in prompt_norm for token in ("upgrade", "smith", "升级", "强化", "锻造")):
        return "upgrade"
    if any(token in prompt_norm for token in ("discard", "弃牌", "丢牌", "chooseadiscard", "selectacardtodiscard")):
        return "discard"
    return "unknown"


def _best_visible_remove_card(
    visible_cards: list[dict[str, Any]],
    deck: list[dict[str, Any]],
    *,
    current_floor: int,
) -> tuple[str, int | None, str]:
    result = recommend_card_remove(deck or visible_cards, gold=75, current_floor=current_floor)
    candidates = [item for item in list(result.get("all_candidates", []) or []) if isinstance(item, dict)]
    visible_by_name: dict[str, dict[str, Any]] = {}
    for card in visible_cards:
        if not isinstance(card, dict):
            continue
        normalized_name = _normalized_text(card.get("name", card.get("label", "")))
        if normalized_name and normalized_name not in visible_by_name:
            visible_by_name[normalized_name] = card

    for candidate in candidates:
        candidate_name = str(candidate.get("card", "") or "").strip()
        match = visible_by_name.get(_normalized_text(candidate_name))
        option_index = _int_or_none((match or {}).get("index"))
        if isinstance(option_index, int):
            return candidate_name, option_index, str(candidate.get("reason", "") or "").strip()

    visible_only_result = recommend_card_remove(visible_cards, gold=75, current_floor=current_floor)
    visible_only_recommended = str(visible_only_result.get("recommended", "") or "").strip()
    option_index = _find_selection_option_index(visible_cards, visible_only_recommended)
    if isinstance(option_index, int):
        top_candidate = next(
            (item for item in list(visible_only_result.get("all_candidates", []) or []) if isinstance(item, dict)),
            None,
        )
        return visible_only_recommended, option_index, str((top_candidate or {}).get("reason", "") or "").strip()

    fallback_card = next((card for card in visible_cards if isinstance(_int_or_none(card.get("index")), int)), None)
    if fallback_card is None:
        return "", None, ""
    return (
        str(fallback_card.get("name", fallback_card.get("label", "Visible Card")) or "Visible Card").strip(),
        _int_or_none(fallback_card.get("index")),
        "The original remove target was no longer visible, so autoplay fell back to the first remaining legal card.",
    )


def _selection_card_cost(card: dict[str, Any]) -> int | None:
    return _int_or_none(card.get("cost", card.get("energy_cost")))


def _score_visible_discard_card(state: dict[str, Any], card: dict[str, Any]) -> tuple[float, str]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    incoming = max(0, _int_or_none(combat.get("incoming_damage", state.get("incoming_damage", 0))) or 0)
    energy = max(0, _int_or_none(player.get("energy", combat.get("energy", 0))) or 0)
    name = str(card.get("name", card.get("label", "")) or "").strip()
    text = _normalized_text(
        " ".join(
            [
                name,
                str(card.get("description", "") or "").strip(),
                str(card.get("card_type", "") or "").strip(),
            ]
        )
    )
    card_type = _normalized_text(card.get("card_type", ""))
    playable = bool(card.get("playable", True))
    cost = _selection_card_cost(card)
    score = 0.0
    reason = "This card has the lowest current turn value among the visible discard options."

    if any(token in text for token in ("curse", "status", "诅咒", "状态")):
        return 12.0, "This is effectively dead weight in combat, so discarding it is the cleanest line."
    if not playable:
        score += 5.0
        reason = "This card is not playable right now, so discarding it costs the least."
    if isinstance(cost, int) and cost > energy and cost >= 2:
        score += 3.0
        reason = "This card is too expensive for the current energy, so it is a natural discard."
    if "power" in card_type and incoming > 0:
        score += 2.0
        reason = "There is immediate damage pressure, so slow setup cards are safer discard targets."
    if any(token in text for token in ("strike", "打击")):
        score += 2.0
        reason = "A basic Strike is usually an acceptable combat discard."
    if any(token in text for token in ("defend", "防御")):
        if incoming <= 0:
            score += 2.0
            reason = "There is no immediate incoming damage, so a basic Defend can be discarded first."
        elif playable:
            score -= 4.0
    if any(token in text for token in ("block", "格挡")) and incoming > 0 and playable:
        score -= 3.0
    if any(token in text for token in ("draw", "抽牌", "energy", "能量")) and playable:
        score -= 2.0
    if isinstance(cost, int) and cost == 0 and playable:
        score -= 1.0
    return score, reason


def _best_visible_discard_card(state: dict[str, Any], visible_cards: list[dict[str, Any]]) -> tuple[str, int | None, str]:
    ranked: list[tuple[dict[str, Any], int, float, str]] = []
    for card in visible_cards:
        if not isinstance(card, dict):
            continue
        option_index = _int_or_none(card.get("index"))
        if not isinstance(option_index, int):
            continue
        score, reason = _score_visible_discard_card(state, card)
        ranked.append((card, option_index, float(score), reason))

    if not ranked:
        return "", None, ""

    ranked.sort(
        key=lambda item: (
            item[2],
            0 if not bool(item[0].get("playable", True)) else 1,
            _selection_card_cost(item[0]) if isinstance(_selection_card_cost(item[0]), int) else -1,
        ),
        reverse=True,
    )
    chosen_card, option_index, _score, reason = ranked[0]
    label = str(chosen_card.get("name", chosen_card.get("label", "Discard")) or "Discard").strip()
    return label, option_index, reason


def build_generic_selection_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    if "select_deck_card" not in set(actions) or not selection_has_visible_cards(state):
        return None

    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    visible_cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
    if not visible_cards:
        return None

    player_state = _player_rule_state(state)
    deck = list(player_state.get("deck", []) or [])
    floor = _int_or_none(player_state.get("floor")) or 1
    prompt_kind = _selection_prompt_kind(state)

    if prompt_kind in {"remove", "transform"}:
        recommended, option_index, top_reason = _best_visible_remove_card(
            visible_cards,
            deck,
            current_floor=floor,
        )
        if isinstance(option_index, int):
            label_prefix = "Transform" if prompt_kind == "transform" else "Remove"
            reasons = []
            if top_reason:
                reasons.append(top_reason)
            reasons.append("This follow-up selection should remove the lowest-value visible card first.")
            return _plan(
                "select_deck_card",
                label=f"{label_prefix} {recommended}".strip(),
                confidence=0.9,
                source="autoplay_selection_overlay",
                reasons=[reason for reason in reasons if reason],
                option_index=option_index,
            )

    if prompt_kind == "upgrade":
        result = recommend_card_upgrade(deck, visible_cards, current_floor=floor)
        recommended = str(result.get("recommended", "") or "").strip()
        option_index = _find_selection_option_index(visible_cards, recommended)
        if isinstance(option_index, int):
            top_candidate = next((item for item in list(result.get("all_candidates", []) or []) if isinstance(item, dict)), None)
            reasons = [str((top_candidate or {}).get("reason", "") or "").strip(), "This follow-up selection should spend the upgrade on the highest-value visible card."]
            return _plan(
                "select_deck_card",
                label=f"Upgrade {recommended}".strip(),
                confidence=0.88,
                source="autoplay_selection_overlay",
                reasons=[reason for reason in reasons if reason],
                option_index=option_index,
            )

    if prompt_kind == "discard":
        recommended, option_index, reason = _best_visible_discard_card(state, visible_cards)
        if isinstance(option_index, int):
            return _plan(
                "select_deck_card",
                label=f"Discard {recommended}".strip(),
                confidence=0.8,
                source="autoplay_selection_overlay",
                reasons=[
                    reason or "This combat discard keeps the higher-value visible cards available for the rest of the turn.",
                    "This is a combat discard choice, so autoplay drops the lowest-value visible card.",
                ],
                option_index=option_index,
            )

    if len(visible_cards) == 1:
        only_card = visible_cards[0] if isinstance(visible_cards[0], dict) else {}
        option_index = _int_or_none(only_card.get("index"))
        if isinstance(option_index, int):
            label = str(only_card.get("name", only_card.get("label", "Select Card")) or "Select Card").strip()
            return _plan(
                "select_deck_card",
                label=label,
                confidence=1.0,
                source="autoplay_selection_overlay",
                reasons=["Only one selectable card is visible in this follow-up selection."],
                option_index=option_index,
            )

    return None


def build_start_flow_plan(state: dict[str, Any], *, screen: str, actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    if not (action_set & PRE_RUN_ACTIONS):
        return None

    enabled_character_options = [
        option
        for option in _character_options(state)
        if bool(option.get("enabled", True)) and isinstance(_int_or_none(option.get("index")), int)
    ]
    enabled_character_options.sort(
        key=lambda option: (
            0 if _is_ironclad_marker(option.get("character_id"), option.get("label")) else 1,
            0 if bool(option.get("selected", False)) else 1,
            _int_or_none(option.get("index")) if isinstance(_int_or_none(option.get("index")), int) else 99,
        )
    )
    preferred_character = enabled_character_options[0] if enabled_character_options else None
    selected_character = next((option for option in enabled_character_options if bool(option.get("selected", False))), None)

    if "confirm_timeline_overlay" in action_set:
        return _plan(
            "confirm_timeline_overlay",
            label="Confirm Timeline",
            confidence=1.0,
            source="autoplay_start_flow",
            reasons=["The timeline overlay is already configured, so autoplay confirms it and continues."],
        )

    if "choose_timeline_epoch" in action_set:
        enabled_options = [
            option
            for option in _timeline_options(state)
            if bool(option.get("enabled", True)) and isinstance(_int_or_none(option.get("index")), int)
        ]
        chosen = next((option for option in enabled_options if bool(option.get("selected", False))), None)
        if chosen is None and enabled_options:
            chosen = enabled_options[0]
        option_index = _int_or_none((chosen or {}).get("index"))
        if isinstance(option_index, int):
            label = str((chosen or {}).get("label", f"Timeline {option_index}") or f"Timeline {option_index}").strip()
            return _plan(
                "choose_timeline_epoch",
                label=label,
                confidence=0.88 if chosen and chosen.get("selected") else 0.74,
                source="autoplay_start_flow",
                reasons=["The run-start flow exposes timeline selection, so autoplay picks the current or first enabled epoch."],
                option_index=option_index,
            )
        return _plan(
            "choose_timeline_epoch",
            label="Choose Timeline Epoch",
            confidence=0.55,
            source="autoplay_start_flow",
            reasons=["Timeline metadata was incomplete, so autoplay fell back to the first epoch slot."],
            option_index=0,
        )

    if "embark" in action_set:
        return _plan(
            "embark",
            label="Embark",
            confidence=1.0,
            source="autoplay_start_flow",
            reasons=["Character and pre-run settings are ready, so autoplay starts the run."],
        )

    if (
        "select_character" in action_set
        and isinstance(_int_or_none((preferred_character or {}).get("index")), int)
        and (
            selected_character is None
            or _int_or_none(selected_character.get("index")) != _int_or_none(preferred_character.get("index"))
        )
    ):
        chosen = preferred_character
        option_index = _int_or_none((chosen or {}).get("index"))
        if isinstance(option_index, int):
            label = str((chosen or {}).get("label", f"Character {option_index}") or f"Character {option_index}").strip()
            reasons = ["Autoplay prefers the Ironclad demo path when character selection is exposed."]
            if not _is_ironclad_marker((chosen or {}).get("character_id"), label):
                reasons = ["Character metadata did not expose Ironclad clearly, so autoplay picked the first enabled character."]
            return _plan(
                "select_character",
                label=label,
                confidence=0.9 if _is_ironclad_marker((chosen or {}).get("character_id"), label) else 0.62,
                source="autoplay_start_flow",
                reasons=reasons,
                option_index=option_index,
            )
        return _plan(
            "select_character",
            label="Select Character",
            confidence=0.55,
                source="autoplay_start_flow",
                reasons=["Character metadata was incomplete, so autoplay fell back to the first visible slot."],
                option_index=0,
            )

    if "start_run" in action_set:
        chosen = selected_character or preferred_character
        chosen_label = str((chosen or {}).get("label", "Start Run") or "Start Run").strip()
        chosen_character = str((chosen or {}).get("character_id", "") or "").strip()
        reasons = ["Character and menu settings are ready, so autoplay starts the run directly from the upstream menu flow."]
        if chosen_character:
            reasons.append(f"Current selected character is {chosen_label}.")
        return _plan(
            "start_run",
            label=f"Start Run ({chosen_label})" if chosen_label and chosen_label != "Start Run" else "Start Run",
            confidence=1.0,
            source="autoplay_start_flow",
            reasons=reasons,
        )

    if "select_character" in action_set:
        chosen = preferred_character
        option_index = _int_or_none((chosen or {}).get("index"))
        if isinstance(option_index, int):
            label = str((chosen or {}).get("label", f"Character {option_index}") or f"Character {option_index}").strip()
            reasons = ["Autoplay prefers the Ironclad demo path when character selection is exposed."]
            if not _is_ironclad_marker((chosen or {}).get("character_id"), label):
                reasons = ["Character metadata did not expose Ironclad clearly, so autoplay picked the first enabled character."]
            return _plan(
                "select_character",
                label=label,
                confidence=0.9 if _is_ironclad_marker((chosen or {}).get("character_id"), label) else 0.62,
                source="autoplay_start_flow",
                reasons=reasons,
                option_index=option_index,
            )
        return _plan(
            "select_character",
            label="Select Character",
            confidence=0.55,
            source="autoplay_start_flow",
            reasons=["Character metadata was incomplete, so autoplay fell back to the first visible slot."],
            option_index=0,
        )

    if "open_character_select" in action_set:
        return _plan(
            "open_character_select",
            label="Open Character Select",
            confidence=1.0,
            source="autoplay_start_flow",
            reasons=["The run is still at the main menu, so autoplay opens character selection first."],
        )

    if "open_timeline" in action_set:
        return _plan(
            "open_timeline",
            label="Open Timeline",
            confidence=0.8,
            source="autoplay_start_flow",
            reasons=["Timeline selection is available before embark, so autoplay opens that submenu when no direct character step is exposed."],
        )

    if "close_main_menu_submenu" in action_set:
        return _plan(
            "close_main_menu_submenu",
            label="Close Menu Submenu",
            confidence=0.72,
            source="autoplay_start_flow",
            reasons=["Autoplay closes the stray main-menu submenu so the normal run-start actions can reappear."],
        )
    return None


def build_run_over_plan(state: dict[str, Any], *, screen: str, actions: list[str]) -> dict[str, Any] | None:
    if not _looks_like_run_over_state(state, screen, actions):
        return None
    action_set = set(actions)

    if screen in {"VICTORY", "DEFEAT"} and "proceed" in action_set:
        return _plan(
            "proceed",
            label="Proceed",
            confidence=1.0,
            source="autoplay_run_over",
            reasons=["This result screen still needs a proceed click before the run can fully resolve."],
        )

    if "return_to_main_menu" in action_set:
        return _plan(
            "return_to_main_menu",
            label="Return To Main Menu",
            confidence=1.0,
            source="autoplay_run_over",
            reasons=["The run is finished, so autoplay returns to the main menu and hands control back to the outer loop."],
        )

    if "proceed" in action_set:
        return _plan(
            "proceed",
            label="Proceed",
            confidence=0.96,
            source="autoplay_run_over",
            reasons=["This run-over screen still exposes a safe proceed action before the main-menu return is available."],
        )

    if "confirm_modal" in action_set:
        return _plan(
            "confirm_modal",
            label="Confirm",
            confidence=0.9,
            source="autoplay_run_over",
            reasons=["A run-over confirmation modal is blocking the return flow, so autoplay confirms it."],
        )

    if "dismiss_modal" in action_set and len(action_set) == 1:
        return _plan(
            "dismiss_modal",
            label="Dismiss",
            confidence=0.84,
            source="autoplay_run_over",
            reasons=["Only a run-over acknowledgement modal remains, so autoplay dismisses it."],
        )
    return None


def configure_autoplay_runtime(args: argparse.Namespace) -> None:
    planner_mode = str(args.planner_mode or "local_first").strip().lower() or "local_first"
    mode = str(args.combat_mode or "hybrid").strip().lower() or "hybrid"
    configured_path = str(args.combat_policy or "").strip()
    resolved_policy_path = configured_path or default_combat_policy_path()
    settings = project_config.load_settings()
    ai_settings = settings.get("ai", {}) if isinstance(settings.get("ai"), dict) else {}
    llm_model = str(args.model or ai_settings.get("model", "")).strip()
    llm_api_key = str(ai_settings.get("api_key", "")).strip()
    llm_base_url = str(ai_settings.get("base_url", "")).strip()
    llm_timeout_seconds = _float_or(ai_settings.get("request_timeout_seconds"), 45.0)
    llm_enabled = bool(args.enable_llm_fallback and llm_api_key and llm_model)
    llm_disabled_reason = ""
    if args.enable_llm_fallback and not llm_api_key:
        llm_disabled_reason = "missing_api_key"
    elif args.enable_llm_fallback and not llm_model:
        llm_disabled_reason = "missing_model"

    AUTOPLAY_RUNTIME_CONFIG.update(
        {
            "planner_mode": planner_mode,
            "combat_mode": mode,
            "tool_profile": str(args.tool_profile or "layered").strip().lower(),
            "decision_trace": str(args.decision_trace or "detailed").strip().lower(),
            "combat_policy_path": resolved_policy_path,
            "combat_policy_min_confidence": float(args.combat_policy_min_confidence),
            "combat_teacher_max_candidates": max(1, int(args.combat_teacher_max_candidates)),
            "combat_teacher_min_preview_confidence": float(args.combat_teacher_min_preview_confidence),
            "combat_teacher_max_uncertainty": float(args.combat_teacher_max_uncertainty),
            "llm_fallback_enabled": llm_enabled,
            "llm_fallback_requested": bool(args.enable_llm_fallback),
            "llm_fallback_disabled_reason": llm_disabled_reason,
            "llm_api_key": llm_api_key,
            "llm_model": llm_model,
            "llm_base_url": llm_base_url,
            "llm_timeout_seconds": max(5.0, llm_timeout_seconds),
            "llm_low_confidence_threshold": _clamp_confidence(args.llm_low_confidence_threshold, 0.90),
        }
    )

    AUTOPLAY_RUNTIME_STATE.update(
        {
            "llm_client": None,
            "llm_client_cache_key": None,
            "llm_last_request_key": "",
            "llm_last_request_at": 0.0,
        }
    )

    if mode in {"local", "llm"}:
        os.environ.pop("STS2_RL_POLICY_PATH", None)
        os.environ.pop("STS2_RL_MIN_CONFIDENCE", None)
    elif resolved_policy_path:
        os.environ["STS2_RL_POLICY_PATH"] = resolved_policy_path
        os.environ["STS2_RL_MIN_CONFIDENCE"] = str(float(args.combat_policy_min_confidence))
    else:
        os.environ.pop("STS2_RL_POLICY_PATH", None)
        os.environ.pop("STS2_RL_MIN_CONFIDENCE", None)
    os.environ["STS2_TOOL_PROFILE"] = str(AUTOPLAY_RUNTIME_CONFIG.get("tool_profile", "layered") or "layered")
    os.environ["STS2_DECISION_TRACE"] = str(AUTOPLAY_RUNTIME_CONFIG.get("decision_trace", "detailed") or "detailed")


def build_combat_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    requested_mode = str(AUTOPLAY_RUNTIME_CONFIG.get("combat_mode", "hybrid") or "hybrid").strip().lower()
    bridge_mode = "local" if requested_mode == "llm" else requested_mode
    decision = build_runtime_combat_bridge_decision(
        state,
        actions=actions,
        config={
            "mode": bridge_mode,
            "policy_path": AUTOPLAY_RUNTIME_CONFIG.get("combat_policy_path", ""),
            "rl_min_confidence": AUTOPLAY_RUNTIME_CONFIG.get("combat_policy_min_confidence", 0.65),
            "teacher_max_candidates": AUTOPLAY_RUNTIME_CONFIG.get("combat_teacher_max_candidates", 6),
            "teacher_min_preview_confidence": AUTOPLAY_RUNTIME_CONFIG.get(
                "combat_teacher_min_preview_confidence",
                0.72,
            ),
            "teacher_max_uncertainty": AUTOPLAY_RUNTIME_CONFIG.get("combat_teacher_max_uncertainty", 0.4),
        },
        local_builder=getattr(skills, "_build_combat_fast_decision", None),
        teacher_query=getattr(skills, "query_combat_teacher_solution", None),
        rl_query=getattr(skills, "query_combat_rl_decision", None),
        adapter_dir=ADAPTER_DIR,
    )
    return decision if isinstance(decision, dict) else None


def build_map_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    if "choose_map_node" not in set(actions):
        return None

    builder = getattr(skills, "_build_map_fast_decision", None)
    if callable(builder):
        decision = builder(state)
        if isinstance(decision, dict):
            return decision

    analysis_nodes = build_visible_map_nodes(state)
    route_recommender = getattr(skills, "recommend_route", None)
    if callable(route_recommender) and analysis_nodes:
        route_result = route_recommender(analysis_nodes, _player_rule_state(state))
        if isinstance(route_result, dict):
            recommended = route_result.get("recommended")
            if isinstance(recommended, dict):
                option_index = _int_or_none(recommended.get("option_index"))
                if isinstance(option_index, int):
                    label = str(recommended.get("display_label", "") or "").strip()
                    if not label:
                        node_type = recommended.get("type", recommended.get("node_type"))
                        label = map_node_label(node_type)
                    reasons = []
                    primary_reason = str(recommended.get("reason", "") or "").strip()
                    continuation = str(
                        recommended.get("continuation_summary", "")
                        or recommended.get("future_summary", "")
                        or ""
                    ).strip()
                    reasons.append("Map fast path was indecisive, so autoplay used the broader route scorer fallback.")
                    if primary_reason:
                        reasons.append(primary_reason)
                    elif continuation:
                        reasons.append(continuation)
                    return _plan(
                        "choose_map_node",
                        label=label or "Choose Map Node",
                        confidence=max(float(route_result.get("confidence", 0.0) or 0.0), 0.68),
                        source="route_priority_fallback",
                        reasons=reasons[:2],
                        option_index=option_index,
                    )

    raw_nodes = state.get("map", {}).get("available_nodes", []) if isinstance(state.get("map"), dict) else []
    for node in raw_nodes:
        if not isinstance(node, dict):
            continue
        option_index = _int_or_none(node.get("index"))
        if not isinstance(option_index, int):
            continue
        node_type = node.get("node_type", node.get("type"))
        label = str(node.get("label", "") or "").strip() or map_node_label(node_type)
        return _plan(
            "choose_map_node",
            label=label or "Choose Map Node",
            confidence=0.55,
            source="map_first_visible_fallback",
            reasons=[
                "Map fast path returned none, so autoplay picked the first visible legal branch as a conservative fallback.",
            ],
            option_index=option_index,
        )
    return None


def _first_shop_item_by_label(
    items: list[dict[str, Any]],
    label: str,
    *,
    item_kind: str,
    used_keys: set[tuple[str, int]],
) -> dict[str, Any] | None:
    for item in items:
        index = _int_or_none(item.get("index"))
        key = (item_kind, index) if isinstance(index, int) else None
        if index is None or key is None or key in used_keys:
            continue
        item_label = str(item.get("name", item.get("label", "")) or "").strip()
        if item_label == label:
            used_keys.add(key)
            return item
    return None


def _available_potion_slots(player_state: dict[str, Any]) -> int | None:
    potions = player_state.get("potions", [])
    if not isinstance(potions, list) or not potions:
        return None
    free_slots = 0
    for potion in potions:
        if not isinstance(potion, dict):
            continue
        if potion.get("occupied") is False:
            free_slots += 1
    return free_slots


def _build_shop_candidates(state: dict[str, Any], actions: list[str]) -> list[dict[str, Any]]:
    action_set = set(actions)
    player_state = _player_rule_state(state)
    current_deck = list(player_state.get("deck", []) or [])
    gold = _int_or_none(player_state.get("gold")) or 0
    current_floor = _int_or_none(player_state.get("floor")) or 1
    shop_input = build_shop_analysis_input(state)
    removal = shop_input.get("card_removal", {}) if isinstance(shop_input.get("card_removal"), dict) else {}
    removal_price = _int_or_none(removal.get("price"))
    removal_available = bool(removal.get("available"))

    candidates: list[dict[str, Any]] = []
    if removal_available and isinstance(removal_price, int) and "remove_card_at_shop" in action_set:
        remove_result = recommend_card_remove(
            current_deck,
            gold=max(gold, removal_price),
            current_floor=current_floor,
        )
        ranked_remove = list(remove_result.get("all_candidates", []) or [])
        best_remove = ranked_remove[0] if ranked_remove and isinstance(ranked_remove[0], dict) else None
        if best_remove is not None and removal_price <= gold:
            remove_score = 8.5 + float(best_remove.get("priority", 0.0) or 0.0) * 0.45
            if len(current_deck) <= 18:
                remove_score += 0.8
            candidates.append(
                {
                    "kind": "remove",
                    "action_name": "remove_card_at_shop",
                    "label": "Card Removal",
                    "priority": round(remove_score, 2),
                    "confidence": 0.92,
                    "reason": str(best_remove.get("reason", "") or "Current deck still benefits from a clean remove.").strip(),
                }
            )

    used_keys: set[tuple[str, int]] = set()
    ranked_cards = _evaluate_shop_cards(
        list(shop_input.get("cards", []) or []),
        current_deck,
        current_floor,
        gold,
        removal_price if removal_available else None,
    )
    for ranked_item in ranked_cards[:2]:
        if not isinstance(ranked_item, dict) or "buy_card" not in action_set:
            continue
        raw_item = _first_shop_item_by_label(
            list(shop_input.get("cards", []) or []),
            str(ranked_item.get("label", "") or "").strip(),
            item_kind="card",
            used_keys=used_keys,
        )
        option_index = _int_or_none((raw_item or {}).get("index"))
        if option_index is None or not bool(ranked_item.get("can_afford")):
            continue
        candidates.append(
            {
                "kind": "card",
                "action_name": "buy_card",
                "option_index": option_index,
                "label": str(ranked_item.get("label", "Shop Card") or "Shop Card"),
                "priority": float(ranked_item.get("priority", 0.0) or 0.0),
                "confidence": 0.78 if float(ranked_item.get("priority", 0.0) or 0.0) >= 6.4 else 0.69,
                "reason": str(ranked_item.get("reason", "") or "This card best fits the current deck needs.").strip(),
            }
        )

    ranked_relics = _evaluate_shop_relics(list(shop_input.get("relics", []) or []), gold)
    for ranked_item in ranked_relics[:2]:
        if not isinstance(ranked_item, dict) or "buy_relic" not in action_set:
            continue
        raw_item = _first_shop_item_by_label(
            list(shop_input.get("relics", []) or []),
            str(ranked_item.get("label", "") or "").strip(),
            item_kind="relic",
            used_keys=used_keys,
        )
        option_index = _int_or_none((raw_item or {}).get("index"))
        if option_index is None or not bool(ranked_item.get("can_afford")):
            continue
        candidates.append(
            {
                "kind": "relic",
                "action_name": "buy_relic",
                "option_index": option_index,
                "label": str(ranked_item.get("label", "Shop Relic") or "Shop Relic"),
                "priority": float(ranked_item.get("priority", 0.0) or 0.0),
                "confidence": 0.74 if float(ranked_item.get("priority", 0.0) or 0.0) >= 6.1 else 0.65,
                "reason": str(ranked_item.get("reason", "") or "This relic has the best immediate value.").strip(),
            }
        )

    free_potion_slots = _available_potion_slots(player_state)
    if free_potion_slots is None or free_potion_slots > 0:
        ranked_potions = _evaluate_shop_potions(
            list(shop_input.get("potions", []) or []),
            gold,
            removal_price if removal_available else None,
        )
        for ranked_item in ranked_potions[:1]:
            if not isinstance(ranked_item, dict) or "buy_potion" not in action_set:
                continue
            raw_item = _first_shop_item_by_label(
                list(shop_input.get("potions", []) or []),
                str(ranked_item.get("label", "") or "").strip(),
                item_kind="potion",
                used_keys=used_keys,
            )
            option_index = _int_or_none((raw_item or {}).get("index"))
            if option_index is None or not bool(ranked_item.get("can_afford")):
                continue
            candidates.append(
                {
                    "kind": "potion",
                    "action_name": "buy_potion",
                    "option_index": option_index,
                    "label": str(ranked_item.get("label", "Shop Potion") or "Shop Potion"),
                    "priority": float(ranked_item.get("priority", 0.0) or 0.0),
                    "confidence": 0.62,
                    "reason": str(ranked_item.get("reason", "") or "This potion is the least risky short-term buy.").strip(),
                }
            )

    candidates.sort(key=lambda item: float(item.get("priority", 0.0) or 0.0), reverse=True)
    return candidates


def _shop_threshold(candidate: dict[str, Any], player_state: dict[str, Any]) -> float:
    kind = str(candidate.get("kind", "") or "")
    gold = _int_or_none(player_state.get("gold")) or 0
    if kind == "remove":
        return 9.0
    if kind == "card":
        return 5.8 if gold >= 110 else 6.1
    if kind == "relic":
        return 5.6 if gold >= 150 else 5.9
    if kind == "potion":
        return 4.5 if gold >= 160 else 4.9
    return 99.0


def build_shop_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
    if not shop.get("is_open"):
        if _shop_exit_pending(state, actions):
            if "proceed" in action_set:
                return _plan(
                    "proceed",
                    label="Proceed",
                    confidence=0.99,
                    source="autoplay_shop",
                    reasons=["This shop was already inspected and no further purchase cleared the threshold, so autoplay leaves instead of reopening the inventory."],
                )
            return None
        if "open_shop_inventory" in action_set:
            return _plan(
                "open_shop_inventory",
                label="Open Shop Inventory",
                confidence=1.0,
                source="autoplay_shop",
                reasons=["Open the shop first so the decision layer can inspect prices and inventory."],
            )
        if "proceed" in action_set:
            return _plan(
                "proceed",
                label="Proceed",
                confidence=1.0,
                source="autoplay_shop",
                reasons=["No inventory click is available, so the only safe option is to leave the shop."],
            )
        return None

    player_state = _player_rule_state(state)
    for candidate in _build_shop_candidates(state, actions):
        threshold = _shop_threshold(candidate, player_state)
        priority = float(candidate.get("priority", 0.0) or 0.0)
        if priority < threshold:
            continue
        action_name = str(candidate.get("action_name", "") or "").strip()
        option_index = _int_or_none(candidate.get("option_index"))
        extra_reason = f"Shop priority {priority:.2f} cleared the autoplay threshold {threshold:.2f}."
        return _plan(
            action_name,
            label=str(candidate.get("label", action_name) or action_name),
            confidence=float(candidate.get("confidence", 0.72) or 0.72),
            source="autoplay_shop",
            reasons=[str(candidate.get("reason", "") or "").strip(), extra_reason],
            option_index=option_index,
        )

    if "close_shop_inventory" in action_set:
        _mark_shop_exit_pending(state)
        return _plan(
            "close_shop_inventory",
            label="Close Shop Inventory",
            confidence=0.98,
            source="autoplay_shop",
            reasons=["No affordable shop action cleared the conservative autoplay threshold."],
        )
    if "proceed" in action_set:
        return _plan(
            "proceed",
            label="Proceed",
            confidence=0.98,
            source="autoplay_shop",
            reasons=["Shopping is complete and no further structured purchase stands out."],
        )
    return None


def _rest_option_kind(option: dict[str, Any]) -> str:
    raw_text = " ".join(
        [
            str(option.get("option_id", "") or ""),
            str(option.get("title", "") or ""),
            str(option.get("description", "") or ""),
        ]
    )
    text = _normalized_text(raw_text)
    if any(token in text for token in ("rest", "heal", "sleep", "休息", "回复", "恢复")):
        return "rest"
    if any(token in text for token in ("smith", "upgrade", "锻造", "升级")):
        return "smith"
    if any(token in text for token in ("toke", "remove", "purge", "删牌", "移除")):
        return "toke"
    if any(token in text for token in ("dig", "挖掘")):
        return "dig"
    if any(token in text for token in ("lift", "train", "锻炼", "训练")):
        return "lift"
    if any(token in text for token in ("recall", "回忆", "钥匙")):
        return "recall"
    return "unknown"


def build_rest_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    if "choose_rest_option" not in action_set:
        if "proceed" in action_set:
            return _plan(
                "proceed",
                label="Proceed",
                confidence=1.0,
                source="autoplay_rest",
                reasons=["The campfire choice is already resolved, so autoplay continues the run."],
            )
        return None

    rest = state.get("rest", {}) if isinstance(state.get("rest"), dict) else {}
    raw_options = rest.get("options", []) if isinstance(rest.get("options"), list) else []
    enabled_options = [
        option
        for option in raw_options
        if isinstance(option, dict) and bool(option.get("is_enabled", True)) and isinstance(_int_or_none(option.get("index")), int)
    ]
    if not enabled_options:
        if "proceed" in action_set:
            return _plan(
                "proceed",
                label="Proceed",
                confidence=1.0,
                source="autoplay_rest",
                reasons=["No enabled campfire option remains, so autoplay takes the available continue action."],
            )
        return None

    player_state = _player_rule_state(state)
    hp = _int_or_none(player_state.get("hp")) or 0
    max_hp = max(1, _int_or_none(player_state.get("max_hp")) or 1)
    hp_ratio = hp / max_hp
    deck = list(player_state.get("deck", []) or [])
    floor = _int_or_none(player_state.get("floor")) or 1
    remove_result = recommend_card_remove(deck, gold=75, current_floor=floor)
    best_remove = next((item for item in list(remove_result.get("all_candidates", []) or []) if isinstance(item, dict)), None)
    upgrade_result = recommend_card_upgrade(deck, deck, current_floor=floor)
    best_upgrade = next((item for item in list(upgrade_result.get("all_candidates", []) or []) if isinstance(item, dict)), None)

    ranked_options: list[dict[str, Any]] = []
    for option in enabled_options:
        kind = _rest_option_kind(option)
        title = str(option.get("title", option.get("option_id", "Rest Option")) or "Rest Option").strip()
        option_index = _int_or_none(option.get("index"))
        if option_index is None:
            continue

        score = 0.0
        reason = ""
        confidence = 0.65

        if kind == "rest":
            if hp_ratio <= 0.35 or hp <= 18:
                score = 9.6
            elif hp_ratio <= 0.5 or hp <= 30:
                score = 8.4
            elif hp_ratio <= 0.65:
                score = 6.7
            else:
                score = 2.8
            reason = f"Current HP is {hp}/{max_hp}, so preserving the run remains the main campfire priority."
            confidence = 0.9 if score >= 8.0 else 0.72
        elif kind == "smith":
            upgrade_priority = float((best_upgrade or {}).get("priority", 0.0) or 0.0)
            score = 6.9 + min(upgrade_priority * 0.18, 2.0)
            if hp_ratio >= 0.72:
                score += 1.1
            elif hp_ratio >= 0.58:
                score += 0.4
            else:
                score -= 2.0
            target_card = str((best_upgrade or {}).get("card", "") or "").strip()
            reason = (
                f"HP is stable enough to spend the fire on upgrading {target_card}."
                if target_card
                else "HP is stable enough to prefer a high-value upgrade over resting."
            )
            confidence = 0.8 if target_card else 0.68
        elif kind == "toke":
            remove_priority = float((best_remove or {}).get("priority", 0.0) or 0.0)
            score = 7.4 + min(remove_priority * 0.22, 2.0)
            if hp_ratio >= 0.72:
                score += 1.0
            elif hp_ratio >= 0.58:
                score += 0.3
            else:
                score -= 2.4
            target_card = str((best_remove or {}).get("card", "") or "").strip()
            reason = (
                f"HP is safe and the deck still wants to remove {target_card}."
                if target_card
                else "HP is safe enough to use the fire for permanent deck cleanup."
            )
            confidence = 0.84 if target_card else 0.7
        elif kind == "dig":
            score = 7.5 if hp_ratio >= 0.72 else 4.9 if hp_ratio >= 0.58 else 2.2
            reason = "HP buffer is large enough to convert this fire into extra relic value."
            confidence = 0.72
        elif kind == "lift":
            score = 6.9 if hp_ratio >= 0.72 else 4.6 if hp_ratio >= 0.58 else 2.0
            reason = "HP buffer is large enough to trade this fire for a permanent stat gain."
            confidence = 0.69
        elif kind == "recall":
            score = 1.5
            reason = "Recall is progression-relevant but not something autoplay should force without a stronger signal."
            confidence = 0.45
        else:
            continue

        ranked_options.append(
            {
                "kind": kind,
                "label": title,
                "option_index": option_index,
                "priority": round(score, 2),
                "reason": reason,
                "confidence": confidence,
            }
        )

    ranked_options.sort(key=lambda item: float(item.get("priority", 0.0) or 0.0), reverse=True)
    best_option = ranked_options[0] if ranked_options else None
    if best_option is None:
        return None

    threshold = 6.3 if str(best_option.get("kind", "")) != "rest" else 6.4
    if len(ranked_options) == 1 and str(best_option.get("kind", "")) in {"rest", "smith", "toke", "dig", "lift"}:
        threshold -= 0.4
    if float(best_option.get("priority", 0.0) or 0.0) < threshold:
        return None

    return _plan(
        "choose_rest_option",
        label=str(best_option.get("label", "Choose Rest Option") or "Choose Rest Option"),
        confidence=float(best_option.get("confidence", 0.72) or 0.72),
        source="autoplay_rest",
        reasons=[
            str(best_option.get("reason", "") or "").strip(),
            f"Rest priority {float(best_option.get('priority', 0.0) or 0.0):.2f} cleared the autoplay threshold {threshold:.2f}.",
        ],
        option_index=_int_or_none(best_option.get("option_index")),
    )


def build_treasure_plan(state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    action_set = set(actions)
    chest = state.get("chest", {}) if isinstance(state.get("chest"), dict) else {}
    if not chest.get("is_opened"):
        if "open_chest" in action_set:
            return _plan(
                "open_chest",
                label="Open Chest",
                confidence=1.0,
                source="autoplay_treasure",
                reasons=["Opening the chest is the normal next step before any relic choice."],
            )
        return None

    if "choose_treasure_relic" not in action_set:
        if "proceed" in action_set:
            return _plan(
                "proceed",
                label="Proceed",
                confidence=1.0,
                source="autoplay_treasure",
                reasons=["No treasure choice is pending anymore, so the run can continue."],
            )
        return None

    relic_options = chest.get("relic_options", []) if isinstance(chest.get("relic_options"), list) else []
    ranked_options: list[dict[str, Any]] = []
    for relic in relic_options:
        if not isinstance(relic, dict):
            continue
        option_index = _int_or_none(relic.get("index"))
        if option_index is None:
            continue
        relic_name = str(relic.get("name", "Treasure Relic") or "Treasure Relic").strip()
        rarity = str(relic.get("rarity", "") or "").strip().lower()
        route_info = get_relic_route_bias([relic])
        node_bias = dict(route_info.get("node_bias", {}) or {})
        notes = [str(item).strip() for item in list(route_info.get("notes", []) or []) if str(item).strip()]
        rarity_bonus = {
            "common": 0.2,
            "uncommon": 0.6,
            "rare": 1.0,
            "boss": 0.8,
            "shop": 0.4,
        }.get(rarity, 0.0)
        score = rarity_bonus + sum(float(value or 0.0) for value in node_bias.values()) + (0.3 if notes else 0.0)
        ranked_options.append(
            {
                "option_index": option_index,
                "label": relic_name,
                "priority": round(score, 2),
                "reason": notes[0] if notes else f"No local relic note found, so autoplay falls back to rarity and route bias.",
                "confidence": 0.82 if notes else 0.61,
            }
        )

    if not ranked_options:
        return None
    ranked_options.sort(key=lambda item: float(item.get("priority", 0.0) or 0.0), reverse=True)
    best_option = ranked_options[0]
    return _plan(
        "choose_treasure_relic",
        label=str(best_option.get("label", "Choose Treasure Relic") or "Choose Treasure Relic"),
        confidence=float(best_option.get("confidence", 0.7) or 0.7),
        source="autoplay_treasure",
        reasons=[str(best_option.get("reason", "") or "").strip()],
        option_index=_int_or_none(best_option.get("option_index")),
    )


def build_housekeeping_plan(
    state: dict[str, Any],
    *,
    screen: str,
    actions: list[str],
) -> dict[str, Any] | None:
    action_set = set(actions)

    if "continue_run" in action_set:
        return {
            "action_name": "continue_run",
            "label": "Continue Run",
            "confidence": 1.0,
            "source": "autoplay_housekeeping",
            "reasons": ["The game is waiting on the continue-run prompt."],
        }

    if "open_chest" in action_set and screen in {"CHEST", "TREASURE"}:
        return {
            "action_name": "open_chest",
            "label": "Open Chest",
            "confidence": 1.0,
            "source": "autoplay_housekeeping",
            "reasons": ["Opening the chest is the only safe next step before treasure selection."],
        }

    if (
        "collect_rewards_and_proceed" in action_set
        and screen == "REWARD"
        and not reward_has_pending_card_choice(state)
    ):
        return {
            "action_name": "collect_rewards_and_proceed",
            "label": "Collect Rewards And Proceed",
            "confidence": 1.0,
            "source": "autoplay_housekeeping",
            "reasons": ["No unresolved card reward choice remains on the reward screen."],
        }

    if (
        "confirm_selection" in action_set
        and not selection_has_visible_cards(state)
    ):
        return {
            "action_name": "confirm_selection",
            "label": "Confirm Selection",
            "confidence": 1.0,
            "source": "autoplay_housekeeping",
            "reasons": ["The selection screen is waiting on a confirmation click after the card choice."],
        }

    if "proceed" in action_set and screen not in DECISION_BUILDERS and screen not in CUSTOM_SCENE_BUILDERS:
        return {
            "action_name": "proceed",
            "label": "Proceed",
            "confidence": 1.0,
            "source": "autoplay_housekeeping",
            "reasons": ["This screen exposes a safe proceed action and no scene-specific policy is configured."],
        }

    for action_name in ("confirm_modal", "dismiss_modal"):
        if action_name in action_set and len(action_set) == 1:
            return {
                "action_name": action_name,
                "label": action_name.replace("_", " ").title(),
                "confidence": 1.0,
                "source": "autoplay_housekeeping",
                "reasons": ["Only one modal acknowledgement action is available."],
            }
    return None


def call_decision_builder(screen: str, state: dict[str, Any]) -> dict[str, Any] | None:
    builder_name = DECISION_BUILDERS.get(screen)
    if not builder_name:
        return None
    builder = getattr(skills, builder_name, None)
    if not callable(builder):
        return None
    payload = builder(state)
    return payload if isinstance(payload, dict) else None


def call_scene_policy(screen: str, state: dict[str, Any], actions: list[str]) -> dict[str, Any] | None:
    if screen == "COMBAT":
        return build_combat_plan(state, actions)
    if screen == "MAP":
        return build_map_plan(state, actions)
    if screen == "SHOP":
        return build_shop_plan(state, actions)
    if screen == "REST":
        return build_rest_plan(state, actions)
    if screen in {"CHEST", "TREASURE"}:
        return build_treasure_plan(state, actions)
    return call_decision_builder(screen, state)


def normalize_execution_plan(
    decision: dict[str, Any] | None,
    *,
    screen: str,
    actions: list[str],
) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(decision, dict):
        return None, "decision_builder_returned_none"

    action_name = str(decision.get("action_name", "") or "").strip()
    if not action_name:
        return None, "decision_missing_action_name"
    if actions and action_name not in set(actions):
        return None, f"action_not_currently_available:{action_name}"

    plan = {
        "screen": screen,
        "action_name": action_name,
        "label": str(decision.get("label", action_name) or action_name).strip(),
        "confidence": float(decision.get("confidence", 0.0) or 0.0),
        "source": str(decision.get("source", "unknown") or "unknown").strip(),
        "reasons": [str(item).strip() for item in list(decision.get("reasons", []) or []) if str(item).strip()],
    }
    for key in ("target_name", "encounter_name", "policy_name"):
        value = str(decision.get(key, "") or "").strip()
        if value:
            plan[key] = value
    for key in ("combat_snapshot", "preview_summary"):
        value = decision.get(key)
        if isinstance(value, dict) and value:
            plan[key] = value

    if action_name == "play_card":
        card_index = decision.get("card_index")
        if not isinstance(card_index, int):
            return None, "play_card_missing_card_index"
        plan["card_index"] = card_index
        target_index = decision.get("target_index")
        if isinstance(target_index, int):
            plan["target_index"] = target_index
        return plan, ""

    if action_name in OPTION_ACTIONS:
        option_index = decision.get("option_index")
        if not isinstance(option_index, int):
            return None, f"{action_name}_missing_option_index"
        plan["option_index"] = option_index
        target_index = decision.get("target_index")
        if isinstance(target_index, int):
            plan["target_index"] = target_index
        return plan, ""

    if action_name in NO_ARG_ACTIONS:
        return plan, ""

    return None, f"unsupported_action:{action_name}"


def choose_execution_plan(state: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    screen = screen_name(state)
    actions = available_action_names(state)
    if not actions:
        if screen == "COMBAT":
            return None, "combat_waiting_for_actions"
        if _looks_like_run_over_state(state, screen, actions):
            return None, "run_over_waiting_for_actions"
        return None, "no_available_actions"
    if screen == "SHOP" and _shop_exit_pending(state, actions) and "proceed" not in set(actions):
        return None, "shop_exit_pending"

    housekeeping = build_housekeeping_plan(state, screen=screen, actions=actions)
    if housekeeping is not None:
        return housekeeping, ""

    potion_overlay_plan, potion_overlay_reason = normalize_execution_plan(
        build_potion_overlay_plan(state, actions),
        screen=screen,
        actions=actions,
    )
    if potion_overlay_plan is not None:
        return potion_overlay_plan, ""

    generic_overlay_plan, generic_overlay_reason = normalize_execution_plan(
        build_generic_overlay_plan(state, actions),
        screen=screen,
        actions=actions,
    )
    if generic_overlay_plan is not None:
        return generic_overlay_plan, ""

    if selection_action_pending(state, actions):
        selection_plan, selection_reason = normalize_execution_plan(
            call_scene_policy("CARD_SELECTION", state, actions),
            screen=screen,
            actions=actions,
        )
        if selection_plan is not None:
            return selection_plan, ""
        fallback_selection_plan, fallback_selection_reason = normalize_execution_plan(
            build_generic_selection_plan(state, actions),
            screen=screen,
            actions=actions,
        )
        if fallback_selection_plan is not None:
            return fallback_selection_plan, ""
        if "confirm_selection" in set(actions) and not selection_has_visible_cards(state):
            fallback_plan, fallback_reason = normalize_execution_plan(
                {
                    "action_name": "confirm_selection",
                    "label": "Confirm Selection",
                    "confidence": 1.0,
                    "source": "autoplay_selection_overlay",
                    "reasons": ["A secondary selection flow is waiting on confirmation."],
                },
                screen=screen,
                actions=actions,
            )
            if fallback_plan is not None:
                return fallback_plan, ""
        return None, selection_reason or fallback_selection_reason or "selection_overlay_pending"

    run_over_plan, run_over_reason = normalize_execution_plan(
        build_run_over_plan(state, screen=screen, actions=actions),
        screen=screen,
        actions=actions,
    )
    if run_over_plan is not None:
        return run_over_plan, ""

    start_flow_plan, start_flow_reason = normalize_execution_plan(
        build_start_flow_plan(state, screen=screen, actions=actions),
        screen=screen,
        actions=actions,
    )
    if start_flow_plan is not None:
        return start_flow_plan, ""

    plan, reason = normalize_execution_plan(
        call_scene_policy(screen, state, actions),
        screen=screen,
        actions=actions,
    )
    if plan is not None:
        return plan, ""

    inferred_screen = _inferred_scene_from_actions(screen, actions)
    if inferred_screen != screen:
        inferred_plan, inferred_reason = normalize_execution_plan(
            call_scene_policy(inferred_screen, state, actions),
            screen=screen,
            actions=actions,
        )
        if inferred_plan is not None:
            return inferred_plan, ""
        if not reason:
            reason = inferred_reason

    if screen == "EVENT":
        fallback_event_plan, fallback_event_reason = normalize_execution_plan(
            build_generic_event_plan(state, actions),
            screen=screen,
            actions=actions,
        )
        if fallback_event_plan is not None:
            return fallback_event_plan, ""
        return None, fallback_event_reason or reason or "event_choice_unavailable"

    return None, generic_overlay_reason or run_over_reason or start_flow_reason or reason or f"unsupported_screen:{screen}"


def _responses_input_messages(messages: list[dict[str, str]]) -> list[dict[str, Any]]:
    converted = []
    for message in messages:
        role = str(message.get("role", "") or "").strip()
        content = str(message.get("content", "") or "").strip()
        if not role or not content:
            continue
        converted.append(
            {
                "role": role,
                "content": [{"type": "input_text", "text": content}],
            }
        )
    return converted


def _collect_text_fragments(value: Any, fragments: list[str]) -> None:
    if isinstance(value, str):
        text = value.strip()
        if text:
            fragments.append(text)
        return
    if isinstance(value, list):
        for item in value:
            _collect_text_fragments(item, fragments)
        return
    if isinstance(value, dict):
        text = value.get("text")
        if isinstance(text, str) and text.strip():
            fragments.append(text.strip())
        for item in value.values():
            _collect_text_fragments(item, fragments)
        return
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump(exclude_none=True)
        except TypeError:
            dumped = model_dump()
        except Exception:
            dumped = None
        if dumped is not None:
            _collect_text_fragments(dumped, fragments)


def _extract_response_text(response: Any) -> str:
    output_text = str(getattr(response, "output_text", "") or "").strip()
    if output_text:
        return output_text

    choices = getattr(response, "choices", None)
    if isinstance(choices, list) and choices:
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            fragments: list[str] = []
            _collect_text_fragments(content, fragments)
            if fragments:
                return "\n".join(fragments).strip()

    fragments = []
    _collect_text_fragments(response, fragments)
    return "\n".join(fragments).strip()


def _parse_llm_json_payload(text: str) -> dict[str, Any]:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.replace("json\n", "", 1).replace("JSON\n", "", 1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM did not return a JSON object.")
    return parsed


def _get_llm_fallback_client() -> OpenAI:
    cache_key = (
        str(AUTOPLAY_RUNTIME_CONFIG.get("llm_api_key", "") or ""),
        str(AUTOPLAY_RUNTIME_CONFIG.get("llm_base_url", "") or ""),
        str(AUTOPLAY_RUNTIME_CONFIG.get("llm_model", "") or ""),
        float(AUTOPLAY_RUNTIME_CONFIG.get("llm_timeout_seconds", 45.0) or 45.0),
    )
    cached_client = AUTOPLAY_RUNTIME_STATE.get("llm_client")
    if cached_client is not None and AUTOPLAY_RUNTIME_STATE.get("llm_client_cache_key") == cache_key:
        return cached_client

    client = OpenAI(
        api_key=cache_key[0],
        base_url=cache_key[1],
        timeout=cache_key[3],
        max_retries=1,
    )
    AUTOPLAY_RUNTIME_STATE["llm_client"] = client
    AUTOPLAY_RUNTIME_STATE["llm_client_cache_key"] = cache_key
    return client


def _execute_llm_request(messages: list[dict[str, str]]) -> tuple[str, str]:
    client = _get_llm_fallback_client()
    model_name = str(AUTOPLAY_RUNTIME_CONFIG.get("llm_model", "") or "").strip()
    if model_name.lower().startswith("gpt-5"):
        try:
            response = client.responses.create(
                model=model_name,
                input=_responses_input_messages(messages),
                temperature=0.2,
            )
            return _extract_response_text(response), "responses"
        except Exception as error:
            print(f"[{now_label()}] LLM fallback responses API failed, retrying chat.completions: {error}")

    response = client.chat.completions.create(
        model=model_name,
        messages=messages,
        temperature=0.2,
    )
    return _extract_response_text(response), "chat_completions"


def _active_planning_tools(state: dict[str, Any], *, screen: str) -> list[dict[str, Any]]:
    profile = str(AUTOPLAY_RUNTIME_CONFIG.get("tool_profile", "layered") or "layered").strip().lower()
    user_text = f"Autoplay planning for {screen}"
    tool_defs = skills.get_active_tools(
        all_tools=getattr(skills, "TOOLS", []),
        allow_ai_action=False,
        user_text=user_text,
        request_state=state,
        tool_profile=profile,
    )
    active: list[dict[str, Any]] = []
    for tool in list(tool_defs or []):
        if not isinstance(tool, dict):
            continue
        function_meta = tool.get("function", {}) if isinstance(tool.get("function"), dict) else {}
        name = str(function_meta.get("name", "") or "").strip()
        if not name or name == "execute_action":
            continue
        active.append(tool)
    return active


def _forced_planning_tool_choice(state: dict[str, Any], *, screen: str, tools: list[dict[str, Any]]) -> Any:
    active_names = {
        str((tool.get("function", {}) if isinstance(tool.get("function"), dict) else {}).get("name", "") or "").strip()
        for tool in tools
        if isinstance(tool, dict)
    }
    active_names.discard("")

    desired_name = ""
    if screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        if str(event.get("title", "")).strip():
            desired_name = "query_event_decision"
    elif screen == "REWARD":
        if reward_has_pending_card_choice(state):
            desired_name = "query_card_pick"
    elif screen == "CARD_SELECTION":
        if is_remove_selection(state):
            desired_name = "query_card_remove"
        elif selection_has_visible_cards(state):
            desired_name = "query_card_pick"
    elif screen == "MAP":
        desired_name = "query_route_planning"
    elif screen == "SHOP":
        shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
        if shop.get("is_open"):
            desired_name = "query_shop_analysis"
    elif screen == "COMBAT":
        desired_name = "query_combat_turn_plan"
    elif screen in {"GAME_OVER", "VICTORY", "DEFEAT"}:
        if state.get("run") or state.get("game_over"):
            desired_name = "query_run_postmortem"

    if desired_name and desired_name in active_names:
        return {"type": "function", "function": {"name": desired_name}}
    return "auto"


def _normalize_tool_call_arguments(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return dict(arguments)
    if isinstance(arguments, str) and str(arguments).strip():
        try:
            parsed = json.loads(arguments)
        except Exception:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def _build_tool_call_trace_entry(tool_name: str, arguments: dict[str, Any], result: Any) -> dict[str, Any]:
    return {
        "tool": tool_name,
        "arguments": _summarize_tool_result(arguments),
        "result": _summarize_tool_result(result),
    }


def _query_llm_tool_call_plan(
    state: dict[str, Any],
    *,
    screen: str,
    actions: list[str],
    local_plan: dict[str, Any] | None,
    fallback_reason: str,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    tools = _active_planning_tools(state, screen=screen)
    if not tools:
        return None, "tool_call_no_active_tools", None

    client = _get_llm_fallback_client()
    model_name = str(AUTOPLAY_RUNTIME_CONFIG.get("llm_model", "") or "").strip()
    payload = _llm_prompt_payload(
        state,
        screen=screen,
        actions=actions,
        local_plan=local_plan,
        fallback_reason=fallback_reason,
        tool_context=None,
    )
    system_prompt = (
        "You are the action planner for a Slay the Spire 2 autoplay agent. "
        "Use the provided adapter tools when you need live tactical context. "
        "Call tools before deciding whenever the state is uncertain, especially in combat, map, shop, reward, or event scenes. "
        "After you finish tool use, return JSON only with keys action_name, option_index, card_index, target_index, confidence, reason. "
        "Use null for unused indexes. Never invent an illegal action or out-of-range index."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]
    tool_trace: list[dict[str, Any]] = []
    tool_choice = _forced_planning_tool_choice(state, screen=screen, tools=tools)

    for _round in range(6):
        response = client.chat.completions.create(
            model=model_name,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            temperature=0.2,
        )
        message = response.choices[0].message
        tool_calls = list(message.tool_calls or [])
        if tool_calls:
            reasoning_content = str(getattr(message, "reasoning_content", "") or "").strip()
            if not reasoning_content:
                reasoning_content = str(getattr(message, "reasoning", "") or "").strip()
            assistant_payload: dict[str, Any] = {
                "role": "assistant",
                "content": message.content or "",
                "reasoning_content": reasoning_content,
                "tool_calls": [call.model_dump() for call in tool_calls],
            }
            messages.append(assistant_payload)
            for tool_call in tool_calls:
                tool_name = str(getattr(getattr(tool_call, "function", None), "name", "") or "").strip()
                raw_arguments = getattr(getattr(tool_call, "function", None), "arguments", "")
                arguments = _normalize_tool_call_arguments(raw_arguments)
                _emit_live_trace_line(
                    "[llm-tool]",
                    f"model_requested={tool_name} | args={_short_text(json.dumps(arguments, ensure_ascii=False), 220)}",
                )
                ok, result = _safe_runtime_tool_call(tool_name, state, **arguments)
                _emit_live_tool_result(tool_name, result)
                tool_trace.append(_build_tool_call_trace_entry(tool_name, arguments, result))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": json.dumps(_summarize_tool_result(result), ensure_ascii=False),
                    }
                )
                if not ok:
                    _emit_live_trace_line("[llm-tool]", f"{tool_name} failed")
            continue

        reply_text = str(message.content or "").strip()
        if not reply_text:
            return None, "tool_call_empty_final_reply", {
                "used_tools": [entry.get("tool", "") for entry in tool_trace],
                "results": {entry.get("tool", ""): entry.get("result") for entry in tool_trace},
                "tool_trace": tool_trace,
            }
        parsed = _parse_llm_json_payload(reply_text)
        decision: dict[str, Any] = {
            "action_name": str(parsed.get("action_name", "") or "").strip(),
            "label": str(parsed.get("label", parsed.get("action_name", "")) or "").strip(),
            "confidence": _clamp_confidence(parsed.get("confidence", 0.74), 0.74),
            "source": "llm_tool_calls",
            "reasons": [str(parsed.get("reason", "") or "").strip() or "LLM selected this action after tool use."],
        }
        for key in ("option_index", "card_index", "target_index"):
            value = _int_or_none(parsed.get(key))
            if isinstance(value, int):
                decision[key] = value
        normalized_plan, normalize_reason = normalize_execution_plan(
            decision,
            screen=screen,
            actions=actions,
        )
        context = {
            "used_tools": [entry.get("tool", "") for entry in tool_trace],
            "results": {entry.get("tool", ""): entry.get("result") for entry in tool_trace},
            "tool_trace": tool_trace,
        }
        if normalized_plan is None:
            return None, f"tool_call_invalid:{normalize_reason}", context
        normalized_plan["source"] = "llm_tool_calls"
        normalized_plan["llm_tool_context"] = context
        return normalized_plan, "", context

    return None, "tool_call_round_limit", {
        "used_tools": [entry.get("tool", "") for entry in tool_trace],
        "results": {entry.get("tool", ""): entry.get("result") for entry in tool_trace},
        "tool_trace": tool_trace,
    }


def _llm_fallback_request_key(
    state: dict[str, Any],
    *,
    screen: str,
    plan: dict[str, Any] | None,
    fallback_reason: str,
) -> str:
    plan_signature = [
        str((plan or {}).get("action_name", "") or ""),
        str((plan or {}).get("source", "") or ""),
        str(_int_or_none((plan or {}).get("option_index")) if plan else ""),
        str(_int_or_none((plan or {}).get("card_index")) if plan else ""),
        str(_int_or_none((plan or {}).get("target_index")) if plan else ""),
        str(round(_clamp_confidence((plan or {}).get("confidence", 0.0)), 2) if plan else ""),
    ]
    return "|".join([state_fingerprint(state), screen, fallback_reason] + plan_signature)


def _should_try_llm_fallback(
    state: dict[str, Any],
    *,
    screen: str,
    actions: list[str],
    local_plan: dict[str, Any] | None,
    fallback_reason: str,
) -> tuple[bool, str]:
    if not bool(AUTOPLAY_RUNTIME_CONFIG.get("llm_fallback_enabled")):
        return False, ""
    if not actions:
        return False, ""
    if _looks_like_pre_run_state(screen, actions) or _looks_like_run_over_state(state, screen, actions):
        return False, ""

    planner_mode = str(AUTOPLAY_RUNTIME_CONFIG.get("planner_mode", "local_first") or "local_first").strip().lower()
    combat_mode = str(AUTOPLAY_RUNTIME_CONFIG.get("combat_mode", "local") or "local").strip().lower()
    inferred_screen = _inferred_scene_from_actions(screen, actions)
    is_combat_scene = screen == "COMBAT" or inferred_screen == "COMBAT"
    eligible_scene = (
        screen in LLM_FALLBACK_SCENES
        or inferred_screen in LLM_FALLBACK_SCENES
        or is_combat_scene
        or str(fallback_reason or "").startswith("unsupported_screen:")
    )
    if not eligible_scene:
        return False, ""

    if planner_mode == "llm_first":
        return True, f"planner_mode:{planner_mode}"

    if is_combat_scene and combat_mode == "llm":
        return True, f"combat_mode:{combat_mode}"

    if local_plan is None:
        return True, fallback_reason or f"unsupported_screen:{screen}"

    threshold = _clamp_confidence(AUTOPLAY_RUNTIME_CONFIG.get("llm_low_confidence_threshold", 0.90), 0.90)
    confidence = _clamp_confidence(local_plan.get("confidence", 0.0))
    if confidence < threshold:
        return True, f"low_confidence:{confidence:.2f}<{threshold:.2f}"
    return False, ""


def _query_llm_fallback_plan(
    state: dict[str, Any],
    *,
    screen: str,
    actions: list[str],
    local_plan: dict[str, Any] | None,
    fallback_reason: str,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    request_key = _llm_fallback_request_key(
        state,
        screen=screen,
        plan=local_plan,
        fallback_reason=fallback_reason,
    )
    now = time.monotonic()
    if (
        AUTOPLAY_RUNTIME_STATE.get("llm_last_request_key") == request_key
        and (now - float(AUTOPLAY_RUNTIME_STATE.get("llm_last_request_at", 0.0) or 0.0))
        < float(AUTOPLAY_RUNTIME_CONFIG.get("llm_repeat_cooldown_seconds", 2.0) or 2.0)
    ):
        return None, "llm_repeat_cooldown", None

    try:
        tool_call_plan, tool_call_reason, tool_call_context = _query_llm_tool_call_plan(
            state,
            screen=screen,
            actions=actions,
            local_plan=local_plan,
            fallback_reason=fallback_reason,
        )
    except Exception as error:
        tool_call_plan, tool_call_context = None, None
        tool_call_reason = f"tool_call_error:{type(error).__name__}:{error}"
    if tool_call_plan is not None:
        _emit_live_trace_line(
            "[selected]",
            (
                f"llm_tool_call_candidate={tool_call_plan.get('action_name', '')} | "
                f"conf={float(tool_call_plan.get('confidence', 0.0) or 0.0):.2f} | "
                f"source={tool_call_plan.get('source', '')}"
            ),
        )
        return tool_call_plan, "", tool_call_context
    if tool_call_reason and tool_call_reason != "tool_call_no_active_tools":
        _emit_live_trace_line("[decision]", f"tool_call_path_unavailable={tool_call_reason}")

    _emit_live_trace_line(
        "[decision]",
        (
            f"screen={screen} | profile={AUTOPLAY_RUNTIME_CONFIG.get('tool_profile', 'layered')} | "
            f"fallback_trigger={fallback_reason or 'none'}"
        ),
    )
    if local_plan is not None:
        _emit_live_trace_line(
            "[decision]",
            (
                f"local_candidate={local_plan.get('action_name', '')} | "
                f"conf={float(local_plan.get('confidence', 0.0) or 0.0):.2f} | "
                f"source={local_plan.get('source', '')}"
            ),
        )
    tool_context = _build_llm_tool_context(
        state,
        screen=screen,
        local_plan=local_plan,
    )
    AUTOPLAY_RUNTIME_STATE["llm_last_request_key"] = request_key
    AUTOPLAY_RUNTIME_STATE["llm_last_request_at"] = now

    prompt_payload = _llm_prompt_payload(
        state,
        screen=screen,
        actions=actions,
        local_plan=local_plan,
        fallback_reason=fallback_reason,
        tool_context=tool_context,
    )
    _emit_live_trace_line(
        "[decision]",
        "llm_context_ready=" + _short_text(json.dumps(tool_context, ensure_ascii=False, default=str), 520),
    )
    messages = [
        {
            "role": "system",
            "content": (
            "You are the action planner for a Slay the Spire 2 autoplay agent. "
            "Choose exactly one next legal action from the provided legal_actions. "
            "Prefer the highest-quality tactical line that fits the live state, local metadata, scene flow, and tool_context. "
            "In combat, optimize survival, tempo, and efficient damage instead of blindly ending turn. "
            "You may override local_candidate when the scene data suggests a better line. "
            "Treat tool_context as trusted runtime evidence generated from adapter tools. "
            "Return JSON only with keys action_name, option_index, card_index, target_index, confidence, reason. "
            "Use null for unused indexes. Never invent an action or index outside the legal actions."
        ),
        },
        {
            "role": "user",
            "content": json.dumps(prompt_payload, ensure_ascii=False, indent=2),
        },
    ]

    reply_text, api_name = _execute_llm_request(messages)
    parsed = _parse_llm_json_payload(reply_text)
    decision: dict[str, Any] = {
        "action_name": str(parsed.get("action_name", "") or "").strip(),
        "label": str(parsed.get("label", parsed.get("action_name", "")) or "").strip(),
        "confidence": _clamp_confidence(parsed.get("confidence", 0.74), 0.74),
        "source": "llm_fallback",
        "reasons": [str(parsed.get("reason", "") or "").strip() or f"LLM fallback selected this action via {api_name}."],
    }
    for key in ("option_index", "card_index", "target_index"):
        value = _int_or_none(parsed.get(key))
        if isinstance(value, int):
            decision[key] = value

    normalized_plan, normalize_reason = normalize_execution_plan(
        decision,
        screen=screen,
        actions=actions,
    )
    if normalized_plan is None:
        _emit_live_trace_line("[decision]", f"llm_candidate_invalid={normalize_reason}")
        return None, f"llm_invalid:{normalize_reason}", tool_context
    normalized_plan["source"] = f"llm_fallback:{api_name}"
    normalized_plan["llm_tool_context"] = tool_context
    _emit_live_trace_line(
        "[selected]",
        (
            f"llm_candidate={normalized_plan.get('action_name', '')} | "
            f"conf={float(normalized_plan.get('confidence', 0.0) or 0.0):.2f} | "
            f"source={normalized_plan.get('source', '')}"
        ),
    )
    return normalized_plan, "", tool_context


def resolve_execution_plan(state: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    local_plan, local_reason = choose_execution_plan(state)
    screen = screen_name(state)
    actions = available_action_names(state)
    should_fallback, fallback_reason = _should_try_llm_fallback(
        state,
        screen=screen,
        actions=actions,
        local_plan=local_plan,
        fallback_reason=local_reason,
    )
    if not should_fallback:
        if local_plan is not None:
            return (
                _attach_decision_trace(
                    local_plan,
                    state=state,
                    screen=screen,
                    actions=actions,
                    selection_path="local_only",
                    local_plan=local_plan,
                    local_reason=local_reason,
                    fallback_reason="",
                    llm_plan=None,
                    llm_reason="",
                    llm_tool_context=None,
                ),
                local_reason,
            )
        return local_plan, local_reason

    try:
        llm_plan, llm_reason, llm_tool_context = _query_llm_fallback_plan(
            state,
            screen=screen,
            actions=actions,
            local_plan=local_plan,
            fallback_reason=fallback_reason,
        )
    except Exception as error:
        llm_plan = None
        llm_reason = f"llm_error:{error}"
        llm_tool_context = None

    if llm_plan is not None:
        print(
            f"[{now_label()}] LLM fallback engaged on screen={screen}: "
            f"{fallback_reason} -> {llm_plan.get('action_name', '')}"
        )
        return (
            _attach_decision_trace(
                llm_plan,
                state=state,
                screen=screen,
                actions=actions,
                selection_path="local_to_llm_override",
                local_plan=local_plan,
                local_reason=local_reason,
                fallback_reason=fallback_reason,
                llm_plan=llm_plan,
                llm_reason=llm_reason,
                llm_tool_context=llm_tool_context,
            ),
            "",
        )

    if local_plan is not None:
        if llm_reason and llm_reason != "llm_repeat_cooldown":
            print(
                f"[{now_label()}] LLM fallback unavailable on screen={screen}: "
                f"{llm_reason}. Reusing local plan {local_plan.get('action_name', '')}."
            )
        return (
            _attach_decision_trace(
                local_plan,
                state=state,
                screen=screen,
                actions=actions,
                selection_path="local_after_llm_fail",
                local_plan=local_plan,
                local_reason=local_reason,
                fallback_reason=fallback_reason,
                llm_plan=llm_plan,
                llm_reason=llm_reason,
                llm_tool_context=llm_tool_context,
            ),
            local_reason,
        )

    return None, llm_reason or local_reason


def _plan_signature(anchor: str, plan: dict[str, Any]) -> tuple[str, str, int | None, int | None, int | None]:
    return (
        anchor,
        str(plan.get("action_name", "") or ""),
        plan.get("card_index") if isinstance(plan.get("card_index"), int) else None,
        plan.get("target_index") if isinstance(plan.get("target_index"), int) else None,
        plan.get("option_index") if isinstance(plan.get("option_index"), int) else None,
    )


def _should_wait_for_reason(screen: str, reason: str) -> bool:
    return screen in PASSIVE_WAIT_SCREENS or reason in {"combat_waiting_for_actions", "shop_exit_pending", "run_over_waiting_for_actions"}


def _render_step_header(plan: dict[str, Any]) -> str:
    bits = [
        f"[{now_label()}]",
        f"screen={plan.get('screen', 'UNKNOWN')}",
        f"action={plan.get('action_name', '')}",
        f"label={plan.get('label', '')}",
        f"conf={float(plan.get('confidence', 0.0) or 0.0):.2f}",
        f"source={plan.get('source', 'unknown')}",
    ]
    if isinstance(plan.get("card_index"), int):
        bits.append(f"card_index={plan['card_index']}")
    if isinstance(plan.get("target_index"), int):
        target_name = str(plan.get("target_name", "") or "").strip()
        if target_name:
            bits.append(f"target={plan['target_index']}:{target_name}")
        else:
            bits.append(f"target_index={plan['target_index']}")
    if isinstance(plan.get("option_index"), int):
        bits.append(f"option_index={plan['option_index']}")
    if str(plan.get("encounter_name", "") or "").strip():
        bits.append(f"encounter={plan['encounter_name']}")
    if str(plan.get("policy_name", "") or "").strip():
        bits.append(f"policy={plan['policy_name']}")
    return " | ".join(bits)


def _render_combat_step_details(plan: dict[str, Any]) -> list[str]:
    snapshot = plan.get("combat_snapshot", {}) if isinstance(plan.get("combat_snapshot"), dict) else {}
    preview_summary = plan.get("preview_summary", {}) if isinstance(plan.get("preview_summary"), dict) else {}
    player = snapshot.get("player", {}) if isinstance(snapshot.get("player"), dict) else {}
    enemies = snapshot.get("enemies", []) if isinstance(snapshot.get("enemies"), list) else []

    lines: list[str] = []

    player_bits = []
    current_hp = _int_or_none(player.get("current_hp"))
    max_hp = _int_or_none(player.get("max_hp"))
    if isinstance(current_hp, int):
        player_bits.append(f"hp={current_hp}/{max_hp}" if isinstance(max_hp, int) else f"hp={current_hp}")
    for key, label in (("block", "block"), ("energy", "energy"), ("incoming_damage", "incoming")):
        value = _int_or_none(player.get(key))
        if isinstance(value, int):
            player_bits.append(f"{label}={value}")
    if player_bits:
        lines.append(f"  player: {' | '.join(player_bits)}")

    enemy_texts: list[str] = []
    for enemy in enemies[:4]:
        if not isinstance(enemy, dict):
            continue
        index = _int_or_none(enemy.get("index"))
        name = str(enemy.get("name", "") or "").strip() or "Enemy"
        hp = _int_or_none(enemy.get("current_hp"))
        max_hp = _int_or_none(enemy.get("max_hp"))
        intent_damage = _int_or_none(enemy.get("intent_damage"))
        pieces = [f"{index}:{name}" if isinstance(index, int) else name]
        if isinstance(hp, int):
            pieces.append(f"{hp}/{max_hp}" if isinstance(max_hp, int) else str(hp))
        if isinstance(intent_damage, int):
            pieces.append(f"intent={intent_damage}")
        enemy_texts.append(" ".join(pieces))
    if enemy_texts:
        lines.append(f"  enemies: {' ; '.join(enemy_texts)}")

    preview_bits = []
    for key, label in (
        ("projected_damage", "dmg"),
        ("projected_block_delta", "block_delta"),
        ("projected_kill_count", "kills"),
        ("projected_block_after", "block_after"),
        ("projected_incoming_after", "incoming_after"),
        ("projected_unblocked_after", "unblocked_after"),
        ("remaining_energy", "energy_after"),
    ):
        value = _int_or_none(preview_summary.get(key))
        if isinstance(value, int):
            preview_bits.append(f"{label}={value}")
    if preview_bits:
        lines.append(f"  preview: {' | '.join(preview_bits)}")

    return lines


def execute_plan(plan: dict[str, Any], *, dry_run: bool) -> dict[str, Any] | None:
    trace_mode = str(AUTOPLAY_RUNTIME_CONFIG.get("decision_trace", "detailed") or "detailed").strip().lower()
    reason_text = compact_reasons(plan)
    print(_render_step_header(plan))
    if reason_text and trace_mode != "compact":
        print(f"  reasons: {reason_text}")
    _emit_decision_trace(plan)
    if trace_mode == "detailed" and str(plan.get("screen", "")).upper() == "COMBAT":
        for line in _render_combat_step_details(plan):
            print(line)

    if dry_run:
        return None

    args: dict[str, Any] = {}
    for key in ("card_index", "target_index", "option_index"):
        if key in plan:
            args[key] = plan[key]
    return api_layer.execute_action(action_name=plan["action_name"], args=args)


def wait_for_scene_change(
    previous_fingerprint: str,
    *,
    timeout_seconds: float,
    poll_seconds: float,
) -> bool:
    deadline = time.monotonic() + max(0.1, float(timeout_seconds))
    while time.monotonic() < deadline:
        try:
            state = api_layer.get_game_state()
        except Exception:
            time.sleep(max(0.1, float(poll_seconds)))
            continue
        if state_fingerprint(state) != previous_fingerprint:
            return True
        time.sleep(max(0.1, min(float(poll_seconds), 0.3)))
    return False


def print_summary(step_count: int, by_screen: Counter[str]) -> None:
    print("")
    print("Autoplayer summary:")
    print(f"  steps={step_count}")
    if by_screen:
        for screen, count in by_screen.most_common():
            print(f"  {screen}: {count}")


def main() -> int:
    args = parse_args()
    configure_autoplay_runtime(args)
    if not api_layer.check_api_available():
        raise RuntimeError("STS2 API is not available. Ensure the game and mod are running first.")

    print("Live STS2 autoplay started.")
    print(f"- poll_seconds={args.poll_seconds}")
    print(f"- post_action_timeout={args.post_action_timeout}")
    print(f"- dry_run={bool(args.dry_run)}")
    print(f"- ignore_unsupported={bool(args.ignore_unsupported)}")
    print(f"- planner_mode={AUTOPLAY_RUNTIME_CONFIG['planner_mode']}")
    print(f"- combat_mode={AUTOPLAY_RUNTIME_CONFIG['combat_mode']}")
    print(f"- tool_profile={AUTOPLAY_RUNTIME_CONFIG['tool_profile']}")
    print(f"- decision_trace={AUTOPLAY_RUNTIME_CONFIG['decision_trace']}")
    print(f"- combat_policy={AUTOPLAY_RUNTIME_CONFIG['combat_policy_path'] or 'disabled'}")
    print(
        "- combat_thresholds="
        f"rl_conf>={float(AUTOPLAY_RUNTIME_CONFIG['combat_policy_min_confidence']):.2f}, "
        f"teacher_preview>={float(AUTOPLAY_RUNTIME_CONFIG['combat_teacher_min_preview_confidence']):.2f}, "
        f"teacher_uncertainty<={float(AUTOPLAY_RUNTIME_CONFIG['combat_teacher_max_uncertainty']):.2f}, "
        f"teacher_candidates={int(AUTOPLAY_RUNTIME_CONFIG['combat_teacher_max_candidates'])}"
    )
    print(
        "- llm_fallback="
        f"{'enabled' if AUTOPLAY_RUNTIME_CONFIG.get('llm_fallback_enabled') else 'disabled'}"
    )
    if AUTOPLAY_RUNTIME_CONFIG.get("llm_fallback_enabled"):
        print(
            "- llm_thresholds="
            f"non_combat_conf>={float(AUTOPLAY_RUNTIME_CONFIG['llm_low_confidence_threshold']):.2f}, "
            f"model={AUTOPLAY_RUNTIME_CONFIG.get('llm_model', '')}"
        )
    elif AUTOPLAY_RUNTIME_CONFIG.get("llm_fallback_requested"):
        print(f"- llm_fallback_reason={AUTOPLAY_RUNTIME_CONFIG.get('llm_fallback_disabled_reason', 'unknown')}")
    print("Stop with Ctrl+C.")

    step_count = 0
    by_screen: Counter[str] = Counter()
    last_plan_signature: tuple[str, str, int | None, int | None, int | None] | None = None
    last_semantic_signature: tuple[str, str, int | None, int | None, int | None] | None = None
    last_plan_at = 0.0
    last_semantic_at = 0.0
    last_reason = ""
    run_started = False
    run_over_seen = False

    try:
        while True:
            try:
                state = api_layer.get_game_state()
            except Exception as error:
                print(f"[{now_label()}] State read failed: {error}")
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue

            fingerprint = state_fingerprint(state)
            screen = screen_name(state)
            actions = available_action_names(state)
            if _looks_like_active_run_state(state, screen, actions):
                run_started = True
            if run_started and _looks_like_run_over_state(state, screen, actions):
                run_over_seen = True
            if run_over_seen and _looks_like_pre_run_state(screen, actions):
                print(f"[{now_label()}] Completed one run and returned to the pre-run menu. Stopping autoplay.")
                print_summary(step_count, by_screen)
                return 0
            plan, reason = resolve_execution_plan(state)
            if plan is None:
                if _should_wait_for_reason(screen, reason):
                    time.sleep(max(0.2, float(args.poll_seconds)))
                    continue
                if reason != last_reason:
                    actions_text = ", ".join(actions) or "none"
                    print(f"[{now_label()}] Autoplay blocked on screen={screen}: {reason} | available_actions={actions_text}")
                    last_reason = reason
                if not args.ignore_unsupported:
                    print_summary(step_count, by_screen)
                    return 1
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue

            plan_signature = _plan_signature(fingerprint, plan)
            semantic_signature = _plan_signature(screen, plan)
            now = time.monotonic()
            if (
                last_plan_signature == plan_signature
                and (now - last_plan_at) < max(0.1, float(args.repeat_guard_seconds))
            ):
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue
            if (
                screen != "COMBAT"
                and last_semantic_signature == semantic_signature
                and (now - last_semantic_at) < max(0.1, float(args.repeat_guard_seconds))
            ):
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue

            execute_plan(plan, dry_run=bool(args.dry_run))
            step_count += 1
            by_screen[screen] += 1
            last_plan_signature = plan_signature
            last_semantic_signature = semantic_signature
            last_plan_at = now
            last_semantic_at = now
            last_reason = ""

            if int(args.max_steps) > 0 and step_count >= int(args.max_steps):
                print_summary(step_count, by_screen)
                return 0

            if not args.dry_run:
                changed = wait_for_scene_change(
                    fingerprint,
                    timeout_seconds=float(args.post_action_timeout),
                    poll_seconds=float(args.poll_seconds),
                )
                if not changed:
                    print(f"[{now_label()}] Warning: state did not visibly change after the action timeout.")
            time.sleep(max(0.1, float(args.poll_seconds)))
    except KeyboardInterrupt:
        print("")
        print(f"[{now_label()}] Live STS2 autoplay stopped.")
        print_summary(step_count, by_screen)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
