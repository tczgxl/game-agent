from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
DECISION_USER_TEXT_BY_SCREEN = {
    "EVENT": "which option",
    "MAP": "which path",
    "COMBAT": "what should i play",
    "REWARD": "which reward",
    "CARD_SELECTION": "which card",
}
ACTIONABLE_COMBAT_ACTIONS = {"play_card", "end_turn"}
SUPPORTED_DECISION_SCREENS = {"EVENT", "MAP", "COMBAT", "REWARD", "CARD_SELECTION"}
TERMINAL_CAPTURE_SCREENS = {"COMBAT_REWARD", "VICTORY", "DEFEAT", "GAME_OVER"}
EXHAUST_KEYWORDS = {
    "burning_pact",
    "true_grit",
    "second_wind",
    "fiend_fire",
    "sever_soul",
    "corruption",
    "dark_embrace",
    "feel_no_pain",
    "exhume",
    "烧",
    "灼",
    "祭品",
    "焚",
    "烧牌",
    "腐化",
    "黑暗拥抱",
    "无惧疼痛",
}
DRAW_CYCLE_KEYWORDS = {
    "battle_trance",
    "pommel_strike",
    "shrug_it_off",
    "offering",
    "burning_pact",
    "dropkick",
    "evolve",
    "draw",
    "过牌",
    "循环",
    "抽牌",
}
ENGINE_KEYWORDS = {
    "corruption",
    "dark_embrace",
    "feel_no_pain",
    "evolve",
    "barricade",
    "juggernaut",
    "demon_form",
    "battle_focus",
    "引擎",
    "循环",
    "成型",
}

ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_GREEN = "\033[92m"
ANSI_YELLOW = "\033[93m"
ANSI_CYAN = "\033[96m"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import project_config  # noqa: E402

import skills  # noqa: E402
import api_layer  # noqa: E402
from runtime_layout import LIVE_COACH_SESSION_DIR
from capture_live_fixture import (  # noqa: E402
    build_capture_payload,
    build_combat_capture_summary,
    build_true_rl_capture_snapshot,
    load_state_from_file,
    parse_tag_values,
    slugify,
    summarize_generic_scene,
    write_json,
)

DEFAULT_SESSION_DIR = LIVE_COACH_SESSION_DIR


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def timestamp_label() -> str:
    return datetime.now().strftime("%H:%M:%S")


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def compact_text(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def normalize_token(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "_", "-", "/", "\\", ":", ",", ".", "!", "?", "+", "(", ")", "[", "]", "{", "}", "'", '"'):
        text = text.replace(token, "")
    return text


def contains_keyword(value: Any, keywords: set[str]) -> bool:
    normalized = normalize_token(value)
    if not normalized:
        return False
    return any(normalize_token(keyword) in normalized for keyword in keywords)


def print_block(lines: list[str]) -> None:
    print("")
    for line in lines:
        print(line)
    sys.stdout.flush()


def color_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    stream = getattr(sys, "stdout", None)
    return bool(getattr(stream, "isatty", lambda: False)())


def style_text(text: str, color: str, *, bold: bool = False) -> str:
    if not color_enabled():
        return text
    prefix = ANSI_BOLD if bold else ""
    return f"{prefix}{color}{text}{ANSI_RESET}"


def rank_color(rank: int) -> str:
    if rank == 1:
        return ANSI_GREEN
    if rank == 2:
        return ANSI_YELLOW
    if rank == 3:
        return ANSI_CYAN
    return ANSI_CYAN


def load_live_state() -> tuple[dict[str, Any], dict[str, Any]]:
    state = api_layer.get_game_state()
    if not isinstance(state, dict):
        raise RuntimeError("Live API returned a non-dict state payload.")

    try:
        action_details = api_layer.get_available_actions_details()
    except Exception:
        action_details = []

    return state, {
        "available_action_details": action_details if isinstance(action_details, list) else [],
    }


def screen_name(state: dict[str, Any]) -> str:
    return str(state.get("screen", "UNKNOWN") or "UNKNOWN").upper()


def has_alive_combat_enemies(state: dict[str, Any]) -> bool:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    return any(isinstance(enemy, dict) and bool(enemy.get("is_alive", True)) for enemy in enemies)


def get_available_actions(state: dict[str, Any], live_meta: dict[str, Any] | None = None) -> list[str]:
    names: list[str] = []
    details = list((live_meta or {}).get("available_action_details", []) or [])
    for item in details:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if name and name not in names:
            names.append(name)

    if names:
        return names

    fallback = state.get("available_actions", []) if isinstance(state.get("available_actions"), list) else []
    for item in fallback:
        name = str(item).strip()
        if name and name not in names:
            names.append(name)
    return names


def get_pending_choice(state: dict[str, Any]) -> dict[str, Any] | None:
    pending_choice = skills.get_pending_choice(request_state=copy.deepcopy(state))
    return pending_choice if isinstance(pending_choice, dict) else None


def build_recommendation_snapshot(
    state: dict[str, Any],
    *,
    pending_choice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    screen = screen_name(state)
    if screen == "COMBAT":
        rl_decision = skills.query_combat_rl_decision(request_state=copy.deepcopy(state))
        selected_step = rl_decision.get("selected_step") if isinstance(rl_decision, dict) else None
        if isinstance(selected_step, dict):
            preview = dict(selected_step.get("preview", {}) or {})
            top_choices = []
            for rank, item in enumerate(list((selected_step.get("policy_debug") or {}).get("top_candidates", []) or [])[:3], start=1):
                if not isinstance(item, dict):
                    continue
                top_choices.append(
                    {
                        "rank": rank,
                        "candidate_id": item.get("candidate_id"),
                        "label": item.get("label"),
                        "action_name": item.get("action_name"),
                        "card_name": item.get("card_name"),
                        "card_index": item.get("card_index"),
                        "target_index": item.get("target_index"),
                        "target_name": item.get("target_name"),
                        "score": item.get("score"),
                        "rank_confidence": item.get("rank_confidence"),
                        "score_gap_vs_best": item.get("score_gap_vs_best"),
                        "display_score": item.get("display_score"),
                    }
                )
            return {
                "source": "combat_rl_policy",
                "action_name": selected_step.get("action_name"),
                "card_name": selected_step.get("card_name"),
                "card_index": selected_step.get("card_index"),
                "card_id": selected_step.get("card_id"),
                "card_type": selected_step.get("card_type"),
                "target_index": selected_step.get("target_index"),
                "target_name": selected_step.get("target_name"),
                "confidence": selected_step.get("confidence"),
                "policy_name": selected_step.get("policy_name"),
                "reason": compact_text(
                    preview.get("headline")
                    or preview.get("reason")
                    or selected_step.get("policy_reason")
                    or selected_step.get("reason"),
                    220,
                ),
                "candidate_features": dict(selected_step.get("candidate_features", {}) or {}),
                "decision_tags": derive_decision_tags(
                    state,
                    action_name=str(selected_step.get("action_name", "")).strip(),
                    candidate={
                        "preview": preview,
                        "features": dict(selected_step.get("candidate_features", {}) or {}),
                        "card_name": selected_step.get("card_name"),
                        "card_id": selected_step.get("card_id"),
                        "card_type": selected_step.get("card_type"),
                    },
                    card_name=str(selected_step.get("card_name", "")).strip(),
                    card_id=str(selected_step.get("card_id", "")).strip(),
                    card_type=str(selected_step.get("card_type", "")).strip(),
                ),
                "top_choices": top_choices,
            }

    fast = skills.try_fast_response(
        user_text=DECISION_USER_TEXT_BY_SCREEN.get(screen, "what now"),
        interaction_mode="advisor",
        action_permission="analysis_only",
        request_state=copy.deepcopy(state),
    )
    if not isinstance(fast, dict):
        return {}

    meta = fast.get("meta", {}) if isinstance(fast.get("meta"), dict) else {}
    snapshot = {
        "source": str(meta.get("source", "local_rules") or "local_rules"),
        "action_name": meta.get("action_name"),
        "card_index": meta.get("card_index"),
        "target_index": meta.get("target_index"),
        "option_index": meta.get("option_index"),
        "confidence": meta.get("confidence"),
        "reply": compact_text(fast.get("reply", ""), 220),
    }

    if screen == "COMBAT":
        preview = build_fast_preview_from_meta(state, meta)
        candidate = find_combat_candidate(
            state,
            action_name=str(meta.get("action_name", "")).strip(),
            card_index=meta.get("card_index"),
            target_index=meta.get("target_index"),
        )
        if isinstance(preview, dict):
            snapshot["card_name"] = str(preview.get("label", "") or preview.get("card_name", "")).strip()
            snapshot["target_name"] = str(preview.get("target_name", "")).strip()
            snapshot["reason"] = compact_text(
                preview.get("headline") or preview.get("reason") or preview.get("teaching"),
                220,
            )
        if "card_name" not in snapshot:
            snapshot["card_name"] = lookup_hand_card_name(state, meta.get("card_index"))
        if "target_name" not in snapshot:
            snapshot["target_name"] = lookup_enemy_name(state, meta.get("target_index"))
        target_label = format_target_display(
            state,
            meta.get("target_index"),
            snapshot.get("target_name", ""),
        )
        if target_label:
            snapshot["target_label"] = target_label
        if isinstance(candidate, dict):
            snapshot["card_id"] = candidate.get("card_id")
            snapshot["card_type"] = candidate.get("card_type")
            snapshot["candidate_features"] = dict(candidate.get("features", {}) or {})
            if "card_name" not in snapshot:
                snapshot["card_name"] = candidate.get("card_name")
            if "target_name" not in snapshot:
                snapshot["target_name"] = candidate.get("target_name")
        debug_summary = meta.get("debug_summary", {}) if isinstance(meta.get("debug_summary"), dict) else {}
        debug_top_candidates = [
            item
            for item in list(debug_summary.get("top_candidates", []) or [])[:3]
            if isinstance(item, dict)
        ]
        if debug_top_candidates:
            snapshot["top_choices"] = [
                {
                    "rank": index,
                    "candidate_id": item.get("candidate_id"),
                    "label": item.get("label"),
                    "action_name": item.get("action_name"),
                    "card_name": item.get("card_name"),
                    "card_index": item.get("card_index"),
                    "target_index": item.get("target_index"),
                    "target_name": item.get("target_name"),
                    "score": item.get("score"),
                    "rank_confidence": item.get("rank_confidence"),
                    "score_gap_vs_best": item.get("score_gap_vs_best"),
                    "display_score": item.get("display_score"),
                }
                for index, item in enumerate(debug_top_candidates, start=1)
            ]
        if isinstance(debug_summary.get("candidate_count"), int):
            snapshot["candidate_count"] = debug_summary.get("candidate_count")
        snapshot["decision_tags"] = derive_decision_tags(
            state,
            action_name=str(meta.get("action_name", "")).strip(),
            candidate=candidate,
            card_name=str(snapshot.get("card_name", "")).strip(),
            card_id=str(snapshot.get("card_id", "")).strip(),
            card_type=str(snapshot.get("card_type", "")).strip(),
        )
        return snapshot

    if pending_choice and isinstance(snapshot.get("option_index"), int):
        option_label = find_option_label(
            list(pending_choice.get("options", []) or []),
            snapshot.get("option_index"),
        )
        if option_label:
            snapshot["option_label"] = option_label
    return snapshot


def build_scene_record(
    state: dict[str, Any],
    *,
    scene_key: str,
    live_meta: dict[str, Any] | None = None,
    pending_choice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "captured_at": iso_timestamp(),
        "scene_key": scene_key,
        "screen": screen_name(state),
        "available_actions": get_available_actions(state, live_meta),
        "scene_summary": summarize_generic_scene(state),
    }
    if record["screen"] == "COMBAT":
        record["combat_summary"] = build_combat_capture_summary(state)
        true_rl_snapshot = build_true_rl_capture_snapshot(state)
        if true_rl_snapshot:
            record["true_rl_bundle"] = true_rl_snapshot
    if pending_choice:
        record["pending_choice"] = {
            "prompt": pending_choice.get("prompt"),
            "resolver_action": pending_choice.get("resolver_action"),
            "allow_skip": pending_choice.get("allow_skip"),
            "options": [
                {
                    "index": option.get("index"),
                    "label": option.get("label"),
                    "enabled": option.get("enabled"),
                }
                for option in list(pending_choice.get("options", []) or [])
                if isinstance(option, dict)
            ],
        }
    recommendation = build_recommendation_snapshot(state, pending_choice=pending_choice)
    if recommendation:
        record["coach_recommendation"] = recommendation
    return record


def build_hand_counter(state: dict[str, Any]) -> Counter:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    counts: Counter = Counter()
    for card in hand:
        if not isinstance(card, dict):
            continue
        identity = str(card.get("card_id", "") or card.get("name", "")).strip()
        if not identity:
            continue
        counts[identity] += 1
    return counts


def build_enemy_map(state: dict[str, Any]) -> dict[int, dict[str, Any]]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    result: dict[int, dict[str, Any]] = {}
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        index = enemy.get("index")
        if not isinstance(index, int):
            continue
        result[index] = {
            "name": str(enemy.get("name", "")).strip(),
            "current_hp": enemy.get("current_hp"),
            "block": enemy.get("block"),
            "alive": bool(enemy.get("is_alive", True)),
        }
    return result


def build_preview_enemy_map(preview: dict[str, Any]) -> dict[int, dict[str, Any]]:
    enemies = preview.get("projected_enemies", []) if isinstance(preview.get("projected_enemies"), list) else []
    result: dict[int, dict[str, Any]] = {}
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        index = enemy.get("index")
        if not isinstance(index, int):
            continue
        result[index] = {
            "name": str(enemy.get("name", "")).strip(),
            "current_hp": enemy.get("current_hp"),
            "block": enemy.get("block"),
            "alive": bool(enemy.get("is_alive", True)),
        }
    return result


def _int_value(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def find_combat_candidate(
    state: dict[str, Any],
    *,
    action_name: str,
    card_index: int | None = None,
    target_index: int | None = None,
    candidate_id: str = "",
    card_name: str = "",
) -> dict[str, Any] | None:
    payload = skills.query_combat_rl_candidates(request_state=copy.deepcopy(state))
    candidates = list(payload.get("candidates", []) or []) if isinstance(payload, dict) else []
    normalized_candidate_id = str(candidate_id or "").strip()
    normalized_card_name = normalize_token(card_name)

    if normalized_candidate_id:
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("candidate_id", "")).strip() == normalized_candidate_id:
                return candidate

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("action_name", "")).strip() != str(action_name or "").strip():
            continue
        if isinstance(card_index, int) and candidate.get("card_index") != card_index:
            continue
        if isinstance(target_index, int) and candidate.get("target_index") != target_index:
            continue
        if normalized_card_name:
            candidate_card_name = normalize_token(candidate.get("card_name", ""))
            if candidate_card_name and candidate_card_name != normalized_card_name:
                continue
        return candidate
    return None


def derive_decision_tags(
    state: dict[str, Any],
    *,
    action_name: str,
    candidate: dict[str, Any] | None = None,
    card_name: str = "",
    card_id: str = "",
    card_type: str = "",
) -> list[str]:
    tags: list[str] = []
    summary = build_combat_capture_summary(state) if screen_name(state) == "COMBAT" else {}
    incoming = int(summary.get("incoming_damage", 0) or 0)
    player_block = int(summary.get("player_block", 0) or 0)
    gap = max(0, incoming - player_block)

    preview = dict((candidate or {}).get("preview", {}) or {})
    features = dict((candidate or {}).get("features", {}) or {})
    resolved_card_name = str(card_name or (candidate or {}).get("card_name", "")).strip()
    resolved_card_id = str(card_id or (candidate or {}).get("card_id", "")).strip()
    resolved_card_type = str(card_type or (candidate or {}).get("card_type", "")).strip().upper()
    joined_identity = " ".join([resolved_card_name, resolved_card_id])

    if action_name == "end_turn":
        tags.append("turn_commit")
        if gap > 0:
            tags.append("accept_damage_end_turn")
        else:
            tags.append("clean_end_turn")
    elif action_name == "play_card":
        tags.append("play_card")
        projected_block_delta = float(preview.get("projected_block_delta", features.get("projected_block_delta", 0.0)) or 0.0)
        projected_damage = float(preview.get("projected_damage", features.get("projected_damage", 0.0)) or 0.0)
        projected_kill_count = int(preview.get("projected_kill_count", features.get("projected_kill_count", 0.0)) or 0)
        if gap > 0 and projected_block_delta > 0:
            tags.append("survive_block")
        if projected_kill_count > 0:
            tags.append("lethal_push")
        elif projected_damage > 0:
            tags.append("pressure_attack" if gap <= 0 else "trade_hp_for_tempo")
        if resolved_card_type == "POWER":
            tags.append("power_setup")
        if projected_damage <= 0 and projected_block_delta <= 0:
            tags.append("engine_setup")
        if contains_keyword(joined_identity, EXHAUST_KEYWORDS):
            tags.append("exhaust_setup")
        if contains_keyword(joined_identity, DRAW_CYCLE_KEYWORDS):
            tags.append("draw_cycle")
        if contains_keyword(joined_identity, ENGINE_KEYWORDS):
            tags.append("loop_setup")

    deduped: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        normalized = normalize_token(tag)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(tag)
    return deduped


def score_candidate_transition(
    candidate: dict[str, Any],
    previous_state: dict[str, Any],
    next_state: dict[str, Any],
) -> tuple[float, list[str]]:
    score = 0.0
    evidence: list[str] = []
    action_name = str(candidate.get("action_name", "")).strip()
    preview = dict(candidate.get("preview", {}) or {})

    previous_screen = screen_name(previous_state)
    next_screen = screen_name(next_state)
    previous_turn = _int_value(previous_state.get("turn"))
    next_turn = _int_value(next_state.get("turn"))

    previous_combat = previous_state.get("combat", {}) if isinstance(previous_state.get("combat"), dict) else {}
    next_combat = next_state.get("combat", {}) if isinstance(next_state.get("combat"), dict) else {}
    previous_player = previous_combat.get("player", {}) if isinstance(previous_combat.get("player"), dict) else {}
    next_player = next_combat.get("player", {}) if isinstance(next_combat.get("player"), dict) else {}

    previous_energy = _int_value(previous_player.get("energy"))
    next_energy = _int_value(next_player.get("energy"))
    previous_block = _int_value(previous_player.get("block"))
    next_block = _int_value(next_player.get("block"))
    previous_enemy_map = build_enemy_map(previous_state)
    next_enemy_map = build_enemy_map(next_state)
    previous_hand = build_hand_counter(previous_state)
    next_hand = build_hand_counter(next_state)
    visible_same_turn_change = (
        previous_energy != next_energy
        or previous_block != next_block
        or previous_enemy_map != next_enemy_map
        or previous_hand != next_hand
    )

    same_turn = (
        previous_screen == "COMBAT"
        and next_screen == "COMBAT"
        and isinstance(previous_turn, int)
        and isinstance(next_turn, int)
        and previous_turn == next_turn
    )
    turn_advanced = (
        previous_screen == "COMBAT"
        and next_screen == "COMBAT"
        and isinstance(previous_turn, int)
        and isinstance(next_turn, int)
        and next_turn > previous_turn
    )

    if action_name == "end_turn":
        if turn_advanced:
            score += 5.0
            evidence.append("turn advanced after previous actionable combat scene")
        elif same_turn:
            score -= 3.0
        elif previous_screen == "COMBAT" and next_screen != "COMBAT":
            score += 1.0
            evidence.append("combat scene resolved after previous actionable state")
        if isinstance(previous_energy, int) and previous_energy == 0:
            score += 0.5
            evidence.append("previous energy was already zero")
        return score, evidence

    if action_name != "play_card":
        return score, evidence

    if same_turn:
        if not visible_same_turn_change:
            score -= 4.0
        else:
            score += 1.5
            evidence.append("combat stayed on the same turn after input")
    elif turn_advanced:
        score -= 2.0
    elif previous_screen == "COMBAT" and next_screen != "COMBAT":
        score += 0.5
        evidence.append("combat scene resolved immediately after a playable action")

    expected_energy = _int_value(preview.get("remaining_energy"))
    if isinstance(expected_energy, int) and isinstance(next_energy, int):
        energy_delta = abs(expected_energy - next_energy)
        score += max(0.0, 2.5 - float(energy_delta))
        if energy_delta == 0:
            evidence.append("remaining energy matches preview")

    expected_block = _int_value(preview.get("projected_block_after"))
    if isinstance(expected_block, int) and isinstance(next_block, int):
        block_delta = abs(expected_block - next_block)
        score += max(0.0, 1.5 - (0.5 * float(block_delta)))
        if block_delta == 0:
            evidence.append("player block matches preview")

    card_identity = str(candidate.get("card_id", "") or candidate.get("card_name", "")).strip()
    if card_identity:
        if previous_hand[card_identity] > next_hand[card_identity]:
            score += 2.5
            evidence.append("played card disappeared from hand")
        elif same_turn:
            score -= 0.5

    expected_enemy_map = build_preview_enemy_map(preview)
    enemy_match_score = 0.0
    if expected_enemy_map and next_enemy_map:
        for index, expected_enemy in expected_enemy_map.items():
            actual_enemy = next_enemy_map.get(index)
            if not isinstance(actual_enemy, dict):
                continue
            if expected_enemy.get("alive") == actual_enemy.get("alive"):
                enemy_match_score += 0.4
            expected_hp = _int_value(expected_enemy.get("current_hp"))
            actual_hp = _int_value(actual_enemy.get("current_hp"))
            if isinstance(expected_hp, int) and isinstance(actual_hp, int):
                hp_delta = abs(expected_hp - actual_hp)
                enemy_match_score += max(0.0, 0.9 - (0.2 * float(hp_delta)))
            expected_block_value = _int_value(expected_enemy.get("block"))
            actual_block_value = _int_value(actual_enemy.get("block"))
            if isinstance(expected_block_value, int) and isinstance(actual_block_value, int):
                if expected_block_value == actual_block_value:
                    enemy_match_score += 0.2
        if enemy_match_score > 0:
            score += min(3.0, enemy_match_score)
            evidence.append("enemy hp/block pattern partially matches preview")

    if previous_screen == "COMBAT" and next_screen != "COMBAT":
        projected_kill_count = _int_value(preview.get("projected_kill_count")) or 0
        if projected_kill_count > 0:
            score += 1.0
            evidence.append("candidate had kill pressure before combat ended")

    if isinstance(previous_energy, int) and isinstance(next_energy, int) and isinstance(expected_energy, int):
        if previous_energy > next_energy and expected_energy == next_energy:
            evidence.append("observed energy loss matches this card cost")

    return score, evidence


def infer_transition_action(
    previous_state: dict[str, Any],
    next_state: dict[str, Any],
    *,
    previous_pending_choice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous_screen = screen_name(previous_state)
    next_screen = screen_name(next_state)
    result: dict[str, Any] = {
        "source": "state_transition_inference",
        "confidence": 0.0,
        "summary": "Could not infer a concrete user action from the visible state transition.",
    }

    previous_key = build_scene_key(previous_state)
    next_key = build_scene_key(next_state)
    if previous_key == next_key:
        return result

    if previous_screen == "COMBAT":
        payload = skills.query_combat_rl_candidates(request_state=copy.deepcopy(previous_state))
        candidates = list(payload.get("candidates", []) or []) if isinstance(payload, dict) else []
        scored: list[tuple[float, dict[str, Any], list[str]]] = []
        for candidate in candidates:
            if not isinstance(candidate, dict) or not bool(candidate.get("enabled", False)):
                continue
            score, evidence = score_candidate_transition(candidate, previous_state, next_state)
            scored.append((score, candidate, evidence))

        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            best_score, best_candidate, best_evidence = scored[0]
            second_score = scored[1][0] if len(scored) > 1 else 0.0
            if best_score >= 3.0:
                confidence = max(0.2, min(0.95, 0.42 + (0.06 * best_score) + (0.07 * max(0.0, best_score - second_score))))
                preview = dict(best_candidate.get("preview", {}) or {})
                result = {
                    "source": "state_transition_inference",
                    "action_name": best_candidate.get("action_name"),
                    "card_name": best_candidate.get("card_name"),
                    "card_id": best_candidate.get("card_id"),
                    "card_type": best_candidate.get("card_type"),
                    "card_index": best_candidate.get("card_index"),
                    "target_index": best_candidate.get("target_index"),
                    "target_name": best_candidate.get("target_name") or preview.get("target_name"),
                    "confidence": round(confidence, 2),
                    "score": round(best_score, 2),
                    "evidence": best_evidence[:4],
                    "candidate_id": best_candidate.get("candidate_id"),
                    "candidate_features": dict(best_candidate.get("features", {}) or {}),
                    "decision_tags": derive_decision_tags(
                        previous_state,
                        action_name=str(best_candidate.get("action_name", "")).strip(),
                        candidate=best_candidate,
                        card_name=str(best_candidate.get("card_name", "")).strip(),
                        card_id=str(best_candidate.get("card_id", "")).strip(),
                        card_type=str(best_candidate.get("card_type", "")).strip(),
                    ),
                    "summary": (
                        f"Inferred `{best_candidate.get('action_name')}` from the previous combat state "
                        f"with best transition score {best_score:.2f}."
                    ),
                }
                return result

        if next_screen == "COMBAT":
            previous_turn = _int_value(previous_state.get("turn"))
            next_turn = _int_value(next_state.get("turn"))
            if isinstance(previous_turn, int) and isinstance(next_turn, int) and next_turn > previous_turn:
                return {
                    "source": "state_transition_inference",
                    "action_name": "end_turn",
                    "confidence": 0.55,
                    "decision_tags": derive_decision_tags(previous_state, action_name="end_turn"),
                    "summary": "Turn number advanced between actionable combat scenes, so you likely ended the turn.",
                }

        return result

    if previous_pending_choice:
        resolver_action = str(previous_pending_choice.get("resolver_action", "")).strip()
        return {
            "source": "state_transition_inference",
            "action_name": resolver_action or "resolve_choice",
            "confidence": 0.2,
            "summary": "A pending choice disappeared, so you likely resolved that screen manually.",
        }

    return result


def format_inferred_action(inference: dict[str, Any]) -> str:
    action_name = str(inference.get("action_name", "")).strip()
    if action_name == "play_card":
        card_name = str(inference.get("card_name", "")).strip() or f"card_index={inference.get('card_index', '?')}"
        target_name = str(inference.get("target_label", "") or inference.get("target_name", "")).strip()
        text = f"Detected last action: play `{card_name}`"
        if target_name:
            text += f" -> `{target_name}`"
        elif isinstance(inference.get("target_index"), int):
            text += f" -> target_index={inference['target_index']}"
    elif action_name == "end_turn":
        text = "Detected last action: end turn."
    elif action_name:
        text = f"Detected last action: {action_name}."
    else:
        return ""

    confidence = inference.get("confidence")
    if isinstance(confidence, (int, float)):
        text += f" [confidence={float(confidence):.2f}]"
    return text


def compare_recommendation_to_inference(
    recommendation: dict[str, Any] | None,
    inference: dict[str, Any] | None,
) -> dict[str, Any]:
    rec = recommendation if isinstance(recommendation, dict) else {}
    inf = inference if isinstance(inference, dict) else {}

    rec_action = str(rec.get("action_name", "")).strip()
    inf_action = str(inf.get("action_name", "")).strip()
    if not rec_action or not inf_action:
        return {"available": False, "matches_top_choice": None}

    rec_card = str(rec.get("card_name", "")).strip()
    inf_card = str(inf.get("card_name", "")).strip()
    rec_target = str(rec.get("target_name", "")).strip()
    inf_target = str(inf.get("target_name", "")).strip()

    same = rec_action == inf_action
    if rec_action == "play_card":
        if rec_card and inf_card and rec_card != inf_card:
            same = False
        elif rec_target and inf_target and rec_target != inf_target:
            same = False

    result = {
        "available": True,
        "matches_top_choice": same,
        "matches_top3": same,
        "actual_rank_in_top_choices": 1 if same else None,
        "recommended": {
            "source": rec.get("source"),
            "action_name": rec.get("action_name"),
            "card_name": rec.get("card_name"),
            "card_index": rec.get("card_index"),
            "target_name": rec.get("target_name"),
            "target_index": rec.get("target_index"),
            "confidence": rec.get("confidence"),
            "decision_tags": list(rec.get("decision_tags", []) or []),
        },
        "actual": {
            "action_name": inf.get("action_name"),
            "card_name": inf.get("card_name"),
            "card_index": inf.get("card_index"),
            "target_name": inf.get("target_name"),
            "target_index": inf.get("target_index"),
            "confidence": inf.get("confidence"),
            "decision_tags": list(inf.get("decision_tags", []) or []),
        },
    }
    top_choices = list(rec.get("top_choices", []) or [])
    if not same and top_choices:
        for item in top_choices:
            if not isinstance(item, dict):
                continue
            candidate_action = str(item.get("action_name", "")).strip()
            candidate_card = str(item.get("card_name", item.get("label", ""))).strip()
            candidate_target_index = item.get("target_index")
            if candidate_action != inf_action:
                continue
            if candidate_action == "play_card":
                if candidate_card and inf_card and candidate_card != inf_card:
                    continue
                if isinstance(candidate_target_index, int) and isinstance(inf.get("target_index"), int):
                    if candidate_target_index != inf.get("target_index"):
                        continue
            result["matches_top3"] = True
            result["actual_rank_in_top_choices"] = item.get("rank")
            break

    if not same:
        if result["matches_top3"]:
            result["summary"] = (
                f"Inferred user action diverged from top-1 but matched ranked choice #{result['actual_rank_in_top_choices']}."
            )
        else:
            result["summary"] = "Inferred user action diverged from the top recommendation."
    else:
        result["summary"] = "Inferred user action matched the top recommendation."
    return result


def create_session_log(args: argparse.Namespace) -> tuple[Path, dict[str, Any]]:
    session_dir = Path(args.session_dir).resolve()
    session_dir.mkdir(parents=True, exist_ok=True)
    session_id = f"live_coach_{timestamp_slug()}"
    session_path = session_dir / f"{session_id}.json"
    payload = {
        "version": 1,
        "session_id": session_id,
        "started_at": iso_timestamp(),
        "updated_at": iso_timestamp(),
        "settings": {
            "poll_seconds": args.poll_seconds,
            "only_combat": bool(args.only_combat),
            "auto_capture": bool(args.auto_capture),
            "capture_dir": str(Path(args.capture_dir).resolve()) if args.auto_capture else "",
        },
        "transitions": [],
        "overrides": [],
        "latest_actionable_scene": None,
    }
    write_json(session_path, payload)
    return session_path, payload


def persist_session_log(session_path: Path, payload: dict[str, Any]) -> None:
    payload["updated_at"] = iso_timestamp()
    write_json(session_path, payload)


def build_scene_key_payload(
    state: dict[str, Any],
    *,
    live_meta: dict[str, Any] | None = None,
    pending_choice: dict[str, Any] | None = None,
) -> dict[str, Any]:
    screen = screen_name(state)
    payload: dict[str, Any] = {
        "screen": screen,
        "available_actions": get_available_actions(state, live_meta),
    }
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    payload["floor"] = run.get("floor", state.get("floor"))

    if screen == "COMBAT":
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []

        payload["turn"] = state.get("turn")
        payload["player"] = {
            "current_hp": player.get("current_hp"),
            "block": player.get("block"),
            "energy": player.get("energy"),
        }
        payload["hand"] = [
            {
                "index": card.get("index"),
                "name": card.get("name"),
                "cost": card.get("energy_cost"),
                "playable": card.get("playable"),
            }
            for card in hand
            if isinstance(card, dict)
        ]
        payload["enemies"] = [
            {
                "index": enemy.get("index"),
                "name": enemy.get("name"),
                "current_hp": enemy.get("current_hp"),
                "block": enemy.get("block"),
                "intent": enemy.get("intent"),
                "alive": enemy.get("is_alive", True),
            }
            for enemy in enemies
            if isinstance(enemy, dict)
        ]
        return payload

    if pending_choice:
        payload["pending_choice"] = {
            "prompt": pending_choice.get("prompt"),
            "resolver_action": pending_choice.get("resolver_action"),
            "allow_skip": pending_choice.get("allow_skip"),
            "options": [
                {
                    "index": option.get("index"),
                    "label": option.get("label"),
                    "enabled": option.get("enabled"),
                }
                for option in list(pending_choice.get("options", []) or [])
                if isinstance(option, dict)
            ],
        }
        return payload

    if screen == "MAP":
        map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
        nodes = map_data.get("available_nodes", []) if isinstance(map_data.get("available_nodes"), list) else []
        payload["nodes"] = [
            {
                "index": node.get("index"),
                "node_type": node.get("node_type"),
                "row": node.get("row"),
                "col": node.get("col"),
            }
            for node in nodes
            if isinstance(node, dict)
        ]
        return payload

    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
    payload["selection_prompt"] = selection.get("prompt") or event.get("title") or reward.get("prompt")
    return payload


def build_scene_key(
    state: dict[str, Any],
    *,
    live_meta: dict[str, Any] | None = None,
    pending_choice: dict[str, Any] | None = None,
) -> str:
    payload = build_scene_key_payload(
        state,
        live_meta=live_meta,
        pending_choice=pending_choice,
    )
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha1(encoded).hexdigest()


def needs_user_input(
    state: dict[str, Any],
    *,
    live_meta: dict[str, Any] | None = None,
    pending_choice: dict[str, Any] | None = None,
    only_combat: bool = False,
) -> bool:
    screen = screen_name(state)
    if only_combat and screen != "COMBAT":
        return False

    available_actions = set(get_available_actions(state, live_meta))
    if screen == "COMBAT":
        if not has_alive_combat_enemies(state):
            return False
        return bool(available_actions & ACTIONABLE_COMBAT_ACTIONS)

    if screen in SUPPORTED_DECISION_SCREENS:
        if pending_choice:
            return True
        return bool(available_actions)

    return False


def should_record_terminal_scene(
    state: dict[str, Any],
    *,
    only_combat: bool = False,
) -> bool:
    screen = screen_name(state)
    if screen not in TERMINAL_CAPTURE_SCREENS:
        return False
    if only_combat and screen not in TERMINAL_CAPTURE_SCREENS:
        return False
    return True


def find_option_label(options: list[dict[str, Any]], option_index: int | None) -> str:
    if not isinstance(option_index, int):
        return ""
    for option in options:
        if not isinstance(option, dict):
            continue
        if option.get("index") != option_index:
            continue
        return str(option.get("label", "")).strip()
    return ""


def format_option_list(options: list[dict[str, Any]], limit: int = 5) -> str:
    chunks: list[str] = []
    for option in options[:limit]:
        if not isinstance(option, dict):
            continue
        label = compact_text(option.get("label", "option"), 40)
        index = option.get("index", "?")
        enabled = option.get("enabled", True)
        status = "" if enabled else " [locked]"
        chunks.append(f"{index}:{label}{status}")
    if len(options) > limit:
        chunks.append("...")
    return " | ".join(chunks)


def format_map_node(node: dict[str, Any]) -> str:
    node_type = str(node.get("node_type", "node")).strip() or "node"
    row = node.get("row", "?")
    col = node.get("col", "?")
    index = node.get("index", "?")
    return f"{node_type} at ({row},{col}) [option_index={index}]"


def format_action_summary(action_name: Any, card_name: Any, target_name: Any) -> str:
    action = str(action_name or "").strip() or "unknown"
    card = str(card_name or "").strip()
    target = str(target_name or "").strip()
    if action == "play_card":
        if card and target:
            return f"play {card} -> {target}"
        if card:
            return f"play {card}"
    if action == "end_turn":
        return "end_turn"
    if card and target:
        return f"{action} {card} -> {target}"
    if card:
        return f"{action} {card}"
    return action


def lookup_hand_card_name(state: dict[str, Any], card_index: Any) -> str:
    if not isinstance(card_index, int):
        return ""
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    for card in hand:
        if not isinstance(card, dict):
            continue
        if card.get("index") == card_index:
            return str(card.get("name", "")).strip()
    return ""


def lookup_enemy_name(state: dict[str, Any], target_index: Any) -> str:
    if not isinstance(target_index, int):
        return ""
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("index") == target_index:
            return str(enemy.get("name", "")).strip()
    return ""


def lookup_enemy_position(state: dict[str, Any], target_index: Any) -> str:
    if not isinstance(target_index, int):
        return ""
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    visible_enemies = [
        enemy
        for enemy in enemies
        if isinstance(enemy, dict) and bool(enemy.get("is_alive", True)) and bool(enemy.get("is_hittable", True))
    ]
    for position, enemy in enumerate(visible_enemies, start=1):
        if enemy.get("index") != target_index:
            continue
        total = len(visible_enemies)
        if total <= 1:
            return "唯一目标"
        if total == 2:
            return "左位" if position == 1 else "右位"
        if total == 3:
            return ("左位", "中位", "右位")[position - 1]
        return f"第{position}位/{total}"
    return ""


def format_target_display(state: dict[str, Any], target_index: Any, target_name: Any = "") -> str:
    resolved_name = str(target_name or "").strip() or lookup_enemy_name(state, target_index)
    position = lookup_enemy_position(state, target_index)
    if resolved_name and position:
        return f"{resolved_name} [{position}]"
    if resolved_name:
        return resolved_name
    if position:
        return position
    if isinstance(target_index, int):
        return f"target_index={target_index}"
    return ""


def show_raw_candidate_scores() -> bool:
    value = str(os.environ.get("STS2_COACH_SHOW_RAW_SCORES", "") or "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def format_candidate_header(candidate_count: Any) -> str:
    if isinstance(candidate_count, int) and candidate_count > 0:
        noun = "line" if candidate_count == 1 else "lines"
        return f"Top recommendations ({candidate_count} legal {noun}):"
    return "Top-3 recommendations:"


def format_missing_candidate_text(candidate_count: Any) -> str:
    if isinstance(candidate_count, int) and candidate_count > 0:
        noun = "option" if candidate_count == 1 else "options"
        return f"only {candidate_count} legal {noun} right now"
    return "no additional ranked choice"


def format_candidate_body(item: dict[str, Any], state: dict[str, Any] | None = None) -> str:
    label = (
        str(item.get("card_name", "")).strip()
        or str(item.get("label", item.get("candidate_id", "candidate"))).strip()
        or "candidate"
    )
    action_name = str(item.get("action_name", "")).strip()
    target_index = item.get("target_index")
    target_name = str(item.get("target_name", "")).strip()
    target_suffix = f", target_index={target_index}" if isinstance(target_index, int) else ""
    target_display = (
        format_target_display(state, target_index, target_name)
        if isinstance(state, dict)
        else (target_name or (f"target_index={target_index}" if isinstance(target_index, int) else ""))
    )
    if target_display:
        target_suffix = f", target={target_display}" + target_suffix

    detail_bits: list[str] = []
    display_score = item.get("display_score")
    if isinstance(display_score, (int, float)):
        detail_bits.append(f"priority={int(round(float(display_score)))}")

    rank_confidence = item.get("rank_confidence")
    if isinstance(rank_confidence, (int, float)):
        detail_bits.append(f"pref={int(round(float(rank_confidence) * 100.0))}%")

    score = item.get("score")
    if show_raw_candidate_scores() and isinstance(score, (int, float)):
        detail_bits.append(f"raw={float(score):.2f}")

    suffix = f", {', '.join(detail_bits)}" if detail_bits else ""
    return f"{label} [{action_name}{target_suffix}{suffix}]"


def format_top_candidates(step: dict[str, Any], state: dict[str, Any] | None = None) -> list[str]:
    debug = dict(step.get("policy_debug", {}) or {})
    top_candidates = list(debug.get("top_candidates", []) or [])
    normalized: list[dict[str, Any]] = []
    for rank, item in enumerate(top_candidates[:3], start=1):
        if not isinstance(item, dict):
            continue
        next_item = dict(item)
        next_item["rank"] = rank
        normalized.append(next_item)

    if not normalized:
        normalized.append(
            {
                "rank": 1,
                "action_name": step.get("action_name"),
                "card_name": step.get("card_name", step.get("label")),
                "target_name": step.get("target_name"),
                "target_index": step.get("target_index"),
                "display_score": 100.0,
                "score": None,
                "rank_confidence": step.get("confidence"),
                "score_gap_vs_best": None,
            }
        )

    candidate_count = debug.get("candidate_count")
    lines = [format_candidate_header(candidate_count if isinstance(candidate_count, int) else len(normalized))]
    for rank in (1, 2, 3):
        item = next((entry for entry in normalized if int(entry.get("rank", -1) or -1) == rank), None)
        rank_prefix = style_text(f"#{rank}", rank_color(rank), bold=True)
        if not isinstance(item, dict):
            lines.append(f"- {rank_prefix} {format_missing_candidate_text(candidate_count)}")
            continue
        body = format_candidate_body(item, state)
        lines.append(f"- {rank_prefix} {style_text(body, rank_color(rank), bold=(rank == 1))}")
    return lines


def format_fallback_top_choices(
    meta: dict[str, Any],
    preview: dict[str, Any] | None,
    state: dict[str, Any] | None = None,
) -> list[str]:
    debug_summary = meta.get("debug_summary", {}) if isinstance(meta.get("debug_summary"), dict) else {}
    debug_top_candidates = [
        item
        for item in list(debug_summary.get("top_candidates", []) or [])[:3]
        if isinstance(item, dict)
    ]
    if debug_top_candidates:
        candidate_count = debug_summary.get("candidate_count")
        lines = [format_candidate_header(candidate_count if isinstance(candidate_count, int) else len(debug_top_candidates))]
        for rank in (1, 2, 3):
            rank_prefix = style_text(f"#{rank}", rank_color(rank), bold=True)
            item = next(
                (
                    entry
                    for entry in debug_top_candidates
                    if int(entry.get("rank", rank) or rank) == rank
                ),
                None,
            )
            if not isinstance(item, dict):
                lines.append(f"- {rank_prefix} {format_missing_candidate_text(candidate_count)}")
                continue
            body = format_candidate_body(item, state)
            lines.append(f"- {rank_prefix} {style_text(body, rank_color(rank), bold=(rank == 1))}")
        return lines

    action_name = str(meta.get("action_name", "") or "").strip()
    card_name = ""
    target_name = ""
    if isinstance(preview, dict):
        card_name = str(preview.get("label", "") or preview.get("card_name", "")).strip()
        target_name = str(preview.get("target_name", "")).strip()
    if not card_name and isinstance(meta.get("card_index"), int):
        card_name = f"card_index={meta['card_index']}"
    target_display = (
        format_target_display(state, meta.get("target_index"), target_name)
        if isinstance(state, dict)
        else (target_name or (f"target_index={meta['target_index']}" if isinstance(meta.get("target_index"), int) else ""))
    )

    candidate_count = 1 if action_name else None
    lines = [format_candidate_header(candidate_count)]
    for rank in (1, 2, 3):
        rank_prefix = style_text(f"#{rank}", rank_color(rank), bold=True)
        if rank != 1 or not action_name:
            lines.append(f"- {rank_prefix} {format_missing_candidate_text(candidate_count)}")
            continue
        body = format_action_summary(action_name, card_name, target_display)
        confidence = meta.get("confidence")
        conf_suffix = f" | pref={int(round(float(confidence) * 100.0))}%" if isinstance(confidence, (int, float)) else ""
        lines.append(f"- {rank_prefix} {style_text(body + conf_suffix, rank_color(rank), bold=True)}")
    return lines


def build_fast_preview_from_meta(state: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any] | None:
    action_name = str(meta.get("action_name", "") or "").strip()
    if action_name == "play_card" and isinstance(meta.get("card_index"), int):
        preview = skills.query_combat_action_preview(
            action_name="play_card",
            card_index=meta.get("card_index"),
            target_index=meta.get("target_index"),
            request_state=copy.deepcopy(state),
        )
        if isinstance(preview, dict) and preview.get("enabled") is not False:
            return preview

    if action_name == "end_turn":
        preview = skills.query_combat_action_preview(
            action_name="end_turn",
            request_state=copy.deepcopy(state),
        )
        if isinstance(preview, dict) and preview.get("enabled") is not False:
            return preview

    return None


def build_combat_lines(state: dict[str, Any], *, show_candidates: bool = True) -> list[str]:
    summary = build_combat_capture_summary(state)
    lines = [
        f"[{timestamp_label()}] INPUT NEEDED - COMBAT",
        (
            "Scene: "
            f"floor={summary.get('floor', '?')} "
            f"turn={summary.get('turn', '?')} "
            f"energy={summary.get('player_energy', '?')} "
            f"incoming={summary.get('incoming_damage', '?')} "
            f"enemies={summary.get('enemy_count', '?')} "
            f"hand={summary.get('hand_count', '?')}"
        ),
    ]

    rl_decision = skills.query_combat_rl_decision(request_state=copy.deepcopy(state))
    selected_step = rl_decision.get("selected_step") if isinstance(rl_decision, dict) else None
    if isinstance(selected_step, dict):
        action_name = str(selected_step.get("action_name", "")).strip()
        card_name = str(selected_step.get("card_name", "") or selected_step.get("label", "")).strip()
        target_name = str(selected_step.get("target_name", "")).strip()
        confidence = selected_step.get("confidence")
        policy_name = str(selected_step.get("policy_name", "")).strip()
        preview = dict(selected_step.get("preview", {}) or {})
        reason = compact_text(
            preview.get("headline")
            or preview.get("reason")
            or selected_step.get("policy_reason")
            or selected_step.get("reason"),
            220,
        )

        if action_name == "play_card":
            fallback_card_label = f"card_index={selected_step.get('card_index', '?')}"
            play_line = f"Recommended action: play `{card_name or fallback_card_label}`"
            if isinstance(selected_step.get("card_index"), int):
                play_line += f" [card_index={selected_step['card_index']}]"
            lines.append(play_line)
            target_display = format_target_display(state, selected_step.get("target_index"), target_name)
            if target_display:
                target_line = f"Target: {target_display}"
                if isinstance(selected_step.get("target_index"), int):
                    target_line += f" [target_index={selected_step['target_index']}]"
                lines.append(target_line)
        elif action_name == "end_turn":
            lines.append("Recommended action: end turn now.")
        else:
            lines.append(f"Recommended action: {action_name or 'unknown'}")

        if reason:
            lines.append(f"Why: {reason}")
        source_bits = []
        if policy_name:
            source_bits.append(f"policy={policy_name}")
        if isinstance(confidence, (int, float)):
            source_bits.append(f"confidence={float(confidence):.2f}")
        source_bits.append("source=combat_rl_policy")
        lines.append("Source: " + " | ".join(source_bits))

        if show_candidates:
            lines.extend(format_top_candidates(selected_step, state))

        lines.append("Manual step: make that move in game, then wait for the next prompt.")
        return lines

    fast = skills.try_fast_response(
        user_text=DECISION_USER_TEXT_BY_SCREEN["COMBAT"],
        interaction_mode="advisor",
        action_permission="analysis_only",
        request_state=copy.deepcopy(state),
    )
    meta = fast.get("meta", {}) if isinstance(fast, dict) else {}
    preview = build_fast_preview_from_meta(state, meta)
    action_name = str(meta.get("action_name", "") or "").strip()
    confidence = meta.get("confidence")
    source_name = str(meta.get("source", "local_rules") or "local_rules")
    visible_actions = set(get_available_actions(state))
    potion_overlay_only = "discard_potion" in visible_actions and not (ACTIONABLE_COMBAT_ACTIONS & visible_actions)

    if action_name == "play_card":
        label = ""
        target_name = ""
        if isinstance(preview, dict):
            label = str(preview.get("label", "") or preview.get("card_name", "")).strip()
            target_name = str(preview.get("target_name", "")).strip()
        if not label:
            label = lookup_hand_card_name(state, meta.get("card_index"))
        target_display = format_target_display(state, meta.get("target_index"), target_name)
        if not label and isinstance(meta.get("card_index"), int):
            label = f"card_index={meta['card_index']}"
        lines.append(f"Recommended action: play `{label or 'best visible card'}`")
        if isinstance(meta.get("card_index"), int):
            lines[-1] += f" [card_index={meta['card_index']}]"
        if target_display:
            target_line = f"Target: {target_display}"
            if isinstance(meta.get("target_index"), int):
                target_line += f" [target_index={meta['target_index']}]"
            lines.append(target_line)
    elif action_name == "end_turn":
        lines.append("Recommended action: end turn now.")
    elif action_name:
        lines.append(f"Recommended action: {action_name}")
    else:
        lines.append("Recommended action: no stable recommendation yet.")
        if potion_overlay_only:
            lines.append("Coach note: current frame is waiting on a potion discard choice, so card-play ranking is paused.")

    if isinstance(preview, dict):
        reason = compact_text(preview.get("headline") or preview.get("reason") or preview.get("teaching"), 220)
        if reason:
            lines.append(f"Why: {reason}")
    elif isinstance(fast, dict):
        reply_text = compact_text(fast.get("reply", ""), 220)
        if reply_text:
            lines.append(f"Coach note: {reply_text}")

    source_bits = [f"source={source_name}"]
    if isinstance(confidence, (int, float)):
        source_bits.append(f"confidence={float(confidence):.2f}")
    lines.append("Source: " + " | ".join(source_bits))
    if show_candidates:
        if potion_overlay_only and not action_name:
            lines.append("Top recommendations: paused during potion discard.")
        else:
            lines.extend(format_fallback_top_choices(meta, preview if isinstance(preview, dict) else None, state))
    lines.append("Manual step: make that move in game, then wait for the next prompt.")
    return lines


def build_generic_lines(
    state: dict[str, Any],
    pending_choice: dict[str, Any] | None,
    *,
    show_candidates: bool = True,
) -> list[str]:
    screen = screen_name(state)
    scene_summary = summarize_generic_scene(state)
    lines = [
        f"[{timestamp_label()}] INPUT NEEDED - {screen}",
        (
            "Scene: "
            f"floor={scene_summary.get('floor', '?')} "
            f"turn={scene_summary.get('turn', '?')} "
            f"actions={scene_summary.get('available_action_count', '?')}"
        ),
    ]

    if pending_choice:
        prompt = compact_text(pending_choice.get("prompt", screen), 120)
        options = list(pending_choice.get("options", []) or [])
        lines.append(f"Decision prompt: {prompt}")
        if options:
            lines.append("Visible options: " + format_option_list(options))

    fast = skills.try_fast_response(
        user_text=DECISION_USER_TEXT_BY_SCREEN.get(screen, "what now"),
        interaction_mode="advisor",
        action_permission="analysis_only",
        request_state=copy.deepcopy(state),
    )
    if not isinstance(fast, dict):
        lines.append("Coach note: no fast recommendation is available for this screen yet.")
        return lines

    meta = fast.get("meta", {}) if isinstance(fast.get("meta"), dict) else {}
    reply = compact_text(fast.get("reply", ""), 220)
    option_index = meta.get("option_index")
    confidence = meta.get("confidence")
    source_name = str(meta.get("source", "local_rules") or "local_rules")

    if screen == "MAP":
        nodes = []
        map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
        raw_nodes = map_data.get("available_nodes", []) if isinstance(map_data.get("available_nodes"), list) else []
        for node in raw_nodes:
            if not isinstance(node, dict):
                continue
            nodes.append(node)
        chosen = next((node for node in nodes if node.get("index") == option_index), None)
        if isinstance(chosen, dict):
            lines.append("Recommended path: " + format_map_node(chosen))
        elif reply:
            lines.append(f"Coach note: {reply}")
    elif pending_choice and isinstance(option_index, int):
        options = list(pending_choice.get("options", []) or [])
        label = find_option_label(options, option_index)
        if label:
            lines.append(f"Recommended option: `{label}` [option_index={option_index}]")
        else:
            lines.append(f"Recommended option_index: {option_index}")
        if reply:
            lines.append(f"Coach note: {reply}")
    elif reply:
        lines.append(f"Coach note: {reply}")
    else:
        lines.append("Coach note: recommendation unavailable.")

    source_bits = [f"source={source_name}"]
    if isinstance(confidence, (int, float)):
        source_bits.append(f"confidence={float(confidence):.2f}")
    lines.append("Source: " + " | ".join(source_bits))
    if show_candidates:
        lines.extend(format_fallback_top_choices(meta, None, state))
    lines.append("Manual step: make the decision in game, then wait for the next prompt.")
    return lines


def build_coach_lines(
    state: dict[str, Any],
    *,
    pending_choice: dict[str, Any] | None = None,
    show_candidates: bool = True,
) -> list[str]:
    if screen_name(state) == "COMBAT":
        return build_combat_lines(state, show_candidates=show_candidates)
    return build_generic_lines(state, pending_choice, show_candidates=show_candidates)


def build_capture_name(state: dict[str, Any]) -> str:
    screen = screen_name(state).lower()
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    floor = run.get("floor", state.get("floor", "x"))
    turn = state.get("turn", "x")
    return slugify(f"live_{screen}_floor{floor}_turn{turn}_{timestamp_slug()}")


def write_auto_capture(
    state: dict[str, Any],
    *,
    live_meta: dict[str, Any] | None = None,
    output_dir: Path,
    extra_tags: list[str] | None = None,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    name = build_capture_name(state)
    if should_record_terminal_scene(state):
        capture_notes = [
            "Automatically captured by live_combat_coach.py",
            "This snapshot was taken when the run reached a combat terminal screen.",
        ]
    else:
        capture_notes = [
            "Automatically captured by live_combat_coach.py",
            "This snapshot was taken when the scene was waiting for user input.",
        ]
    payload = build_capture_payload(
        name=name,
        state=copy.deepcopy(state),
        source="live_coach_auto_capture",
        source_file="",
        live_meta=copy.deepcopy(live_meta or {}),
        tags=parse_tag_values(list(extra_tags or []) + ["live_coach", "auto_capture"]),
        capture_notes=capture_notes,
    )
    output_path = output_dir / f"{name}.json"
    write_json(output_path, payload)
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Watch the live STS2 state and print reminders when the game is waiting for a combat or choice input."
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=0.8,
        help="Polling interval for the live state. Default is 0.8 seconds.",
    )
    parser.add_argument(
        "--repeat-seconds",
        type=float,
        default=0.0,
        help="Optional repeat interval for the exact same pending scene. Default 0 disables repeat reminders.",
    )
    parser.add_argument(
        "--show-candidates",
        action="store_true",
        help="Compatibility flag. Top-3 combat recommendations are shown by default now.",
    )
    parser.add_argument(
        "--hide-candidates",
        action="store_true",
        help="Hide the colored top-3 combat recommendation block.",
    )
    parser.add_argument(
        "--only-combat",
        action="store_true",
        help="Ignore non-combat screens and only coach combat states.",
    )
    parser.add_argument(
        "--auto-capture",
        action="store_true",
        help="Automatically write a captured fixture for each distinct actionable scene.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Target directory for --auto-capture. Default writes under fixtures/captured/live_coach/.",
    )
    parser.add_argument(
        "--capture-tag",
        action="append",
        default=[],
        help="Extra tags to attach to --auto-capture snapshots. Can be repeated or comma-separated.",
    )
    parser.add_argument(
        "--no-session-log",
        action="store_true",
        help="Disable the automatic live session log.",
    )
    parser.add_argument(
        "--session-dir",
        default=str(DEFAULT_SESSION_DIR),
        help="Directory for automatic live session logs.",
    )
    parser.add_argument(
        "--state-file",
        default="",
        help="Read one state from a local JSON file instead of the live API. Useful with --once.",
    )
    parser.add_argument(
        "--index",
        type=int,
        default=0,
        help="When --state-file contains a list, choose which entry to inspect. Default is 0.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Print one recommendation and exit. Useful for offline state inspection.",
    )
    return parser.parse_args()


def run_once(args: argparse.Namespace) -> int:
    if args.state_file:
        state = load_state_from_file(Path(args.state_file).resolve(), index=args.index)
        live_meta: dict[str, Any] = {"available_action_details": []}
    else:
        state, live_meta = load_live_state()

    pending_choice = get_pending_choice(state)
    lines = build_coach_lines(
        state,
        pending_choice=pending_choice,
        show_candidates=not bool(args.hide_candidates),
    )
    print_block(lines)
    return 0


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    if args.once or args.state_file:
        return run_once(args)

    capture_dir = Path(args.capture_dir).resolve()
    extra_capture_tags = parse_tag_values(args.capture_tag)
    session_enabled = not bool(args.no_session_log)
    session_path: Path | None = None
    session_log: dict[str, Any] | None = None
    if session_enabled:
        session_path, session_log = create_session_log(args)

    startup_lines = [
        "Live STS2 coach started.",
        f"- poll_seconds={args.poll_seconds}",
        f"- repeat_seconds={args.repeat_seconds}",
        f"- only_combat={bool(args.only_combat)}",
        f"- auto_capture={bool(args.auto_capture)}",
        f"- show_top3={not bool(args.hide_candidates)}",
    ]
    if session_enabled and session_path is not None:
        startup_lines.append(f"- session_log={session_path}")
    else:
        startup_lines.append("- session_log=disabled")
    startup_lines.append("Waiting for actionable scene changes. Stop with Ctrl+C.")
    print_block(
        startup_lines
    )

    last_scene_key = ""
    last_printed_key = ""
    last_printed_at = 0.0
    last_capture_key = ""
    last_error_text = ""
    last_actionable_state: dict[str, Any] | None = None
    last_actionable_pending_choice: dict[str, Any] | None = None
    last_actionable_scene_key = ""
    transition_index = 0

    try:
        while True:
            try:
                state, live_meta = load_live_state()
                last_error_text = ""
            except Exception as error:
                error_text = compact_text(error, 200)
                if error_text != last_error_text:
                    print_block([f"[{timestamp_label()}] Live API read failed: {error_text}"])
                    last_error_text = error_text
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue

            pending_choice = get_pending_choice(state)
            actionable = needs_user_input(
                state,
                live_meta=live_meta,
                pending_choice=pending_choice,
                only_combat=bool(args.only_combat),
            )
            terminal_scene = should_record_terminal_scene(
                state,
                only_combat=bool(args.only_combat),
            )

            if not actionable and not terminal_scene:
                last_scene_key = ""
                time.sleep(max(0.2, float(args.poll_seconds)))
                continue

            scene_key = build_scene_key(
                state,
                live_meta=live_meta,
                pending_choice=pending_choice,
            )
            changed = scene_key != last_scene_key
            repeat_seconds = float(args.repeat_seconds)
            reminder_due = (
                repeat_seconds > 0
                and scene_key == last_printed_key
                and (time.time() - last_printed_at) >= max(1.0, repeat_seconds)
            )

            if changed or reminder_due:
                inference = {}
                if changed and isinstance(last_actionable_state, dict):
                    inference = infer_transition_action(
                        last_actionable_state,
                        state,
                        previous_pending_choice=last_actionable_pending_choice,
                    )

                if changed and session_enabled and session_path is not None and isinstance(session_log, dict):
                    current_scene_record = build_scene_record(
                        state,
                        scene_key=scene_key,
                        live_meta=live_meta,
                        pending_choice=pending_choice,
                    )
                    if isinstance(last_actionable_state, dict):
                        previous_scene_record = build_scene_record(
                            last_actionable_state,
                            scene_key=last_actionable_scene_key,
                            pending_choice=last_actionable_pending_choice,
                        )
                        comparison = compare_recommendation_to_inference(
                            previous_scene_record.get("coach_recommendation"),
                            inference,
                        )
                        transition_index += 1
                        transition_record = {
                            "transition_index": transition_index,
                            "detected_at": iso_timestamp(),
                            "before": previous_scene_record,
                            "after": current_scene_record,
                            "inferred_user_action": inference,
                            "top_recommendation_comparison": comparison,
                        }
                        session_log["transitions"].append(transition_record)
                        if (
                            isinstance(comparison, dict)
                            and bool(comparison.get("available"))
                            and comparison.get("matches_top_choice") is False
                        ):
                            session_log["overrides"].append(
                                {
                                    "transition_index": transition_index,
                                    "detected_at": transition_record["detected_at"],
                                    "turn": (previous_scene_record.get("combat_summary") or {}).get("turn"),
                                    "comparison": comparison,
                                    "top_choices": list((previous_scene_record.get("coach_recommendation") or {}).get("top_choices", []) or []),
                                    "recommendation_reason": (previous_scene_record.get("coach_recommendation") or {}).get("reason"),
                                }
                            )
                    session_log["latest_actionable_scene"] = current_scene_record
                    persist_session_log(session_path, session_log)

                lines = build_coach_lines(
                    state,
                    pending_choice=pending_choice,
                    show_candidates=not bool(args.hide_candidates),
                )
                if terminal_scene:
                    lines.insert(1, f"Run reached terminal screen: {screen_name(state)}")
                inferred_action_line = format_inferred_action(inference) if isinstance(inference, dict) else ""
                if changed and inferred_action_line:
                    lines.insert(1, inferred_action_line)
                elif reminder_due and not changed:
                    lines.insert(1, "Reminder: the same input is still waiting on you.")
                print_block(lines)
                last_printed_key = scene_key
                last_printed_at = time.time()

            if changed and args.auto_capture and scene_key != last_capture_key:
                output_path = write_auto_capture(
                    state,
                    live_meta=live_meta,
                    output_dir=capture_dir,
                    extra_tags=extra_capture_tags,
                )
                print_block([f"[{timestamp_label()}] Auto-captured actionable scene: {output_path}"])
                last_capture_key = scene_key

            last_scene_key = scene_key
            if actionable:
                last_actionable_state = copy.deepcopy(state)
                last_actionable_pending_choice = copy.deepcopy(pending_choice) if isinstance(pending_choice, dict) else None
                last_actionable_scene_key = scene_key
            elif terminal_scene:
                last_actionable_state = None
                last_actionable_pending_choice = None
                last_actionable_scene_key = ""
            time.sleep(max(0.2, float(args.poll_seconds)))
    except KeyboardInterrupt:
        print_block([f"[{timestamp_label()}] Live STS2 coach stopped."])
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
