from __future__ import annotations

from typing import Any

from combat_encounter_profile import (
    build_encounter_intent_forecast,
    detect_encounter_profile_from_candidates,
)


DEFAULT_MAX_DEPTH = 4
DEFAULT_BEAM_WIDTH = 4
DEFAULT_MAX_ROOT_CANDIDATES = 15
ROLLOUT_BONUS_CAP = 8.0

SETUP_VALUE_CARD_IDS = {
    "ARMAMENTS",
    "BATTLE_TRANCE",
    "OFFERING",
    "SHRUG_IT_OFF",
}

HIGH_SETUP_DRAW_CARD_IDS = {
    "BATTLE_TRANCE",
}

HIDDEN_VALUE_SETUP_CARD_IDS = {
    "HAVOC",
}


def _round(value: Any, digits: int = 4) -> float:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return 0.0


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _copy_working_state(working_state: dict[str, Any]) -> dict[str, Any]:
    return {
        "phase": "COMBAT",
        "scene_state": dict(working_state.get("scene_state", {}) or {}),
        "hand": [dict(card) for card in list(working_state.get("hand", []) or []) if isinstance(card, dict)],
        "playable_cards": [dict(card) for card in list(working_state.get("playable_cards", []) or []) if isinstance(card, dict)],
        "enemies": [dict(enemy) for enemy in list(working_state.get("enemies", []) or []) if isinstance(enemy, dict)],
        "energy": _coerce_int(working_state.get("energy"), 0),
        "block": _coerce_int(working_state.get("block"), 0),
        "incoming_damage": _coerce_int(working_state.get("incoming_damage"), 0),
        "available_actions": list(working_state.get("available_actions", []) or []),
    }


def _build_working_state(scene_state: dict[str, Any], hand: list[dict[str, Any]]) -> dict[str, Any]:
    working_hand = [dict(card) for card in list(hand or []) if isinstance(card, dict)]
    energy = _coerce_int(scene_state.get("energy"), 0)
    block = _coerce_int(scene_state.get("block"), 0)
    incoming_damage = _coerce_int(scene_state.get("incoming_damage"), 0)
    available_actions = [
        str(action).strip()
        for action in list(scene_state.get("available_actions", []) or [])
        if str(action).strip()
    ]
    enemies = [dict(enemy) for enemy in list(scene_state.get("enemies", []) or []) if isinstance(enemy, dict)]
    playable_cards = []
    for card in working_hand:
        cost = _coerce_int(card.get("cost"), _coerce_int(card.get("energy_cost"), 99))
        if cost <= energy:
            playable_cards.append(dict(card))
    return {
        "phase": "COMBAT",
        "scene_state": dict(scene_state or {}),
        "hand": working_hand,
        "playable_cards": playable_cards,
        "enemies": enemies,
        "energy": energy,
        "block": block,
        "incoming_damage": incoming_damage,
        "available_actions": available_actions,
    }


def _enemy_block_for_target(working_state: dict[str, Any], target_index: Any) -> int:
    if not isinstance(target_index, int):
        return 0
    for enemy in list(working_state.get("enemies", []) or []):
        if not isinstance(enemy, dict):
            continue
        if _coerce_int(enemy.get("index"), -1) != target_index:
            continue
        return max(0, _coerce_int(enemy.get("block"), 0))
    return 0


def _candidate_step_score(candidate: dict[str, Any], preview: dict[str, Any], depth: int) -> float:
    action_name = str(candidate.get("action_name", preview.get("action_name", "")) or "")
    enabled = bool(candidate.get("enabled", preview.get("enabled", False)))
    projected_damage = _round(preview.get("projected_damage", 0.0))
    projected_block_delta = _round(preview.get("projected_block_delta", 0.0))
    projected_kill_count = _round(preview.get("projected_kill_count", 0.0))
    projected_prevented_damage = _round(preview.get("projected_prevented_damage", 0.0))
    projected_unblocked_after = _round(preview.get("projected_unblocked_after", 0.0))
    self_damage = _round(preview.get("projected_self_damage", 0.0))
    remaining_energy = _round(preview.get("remaining_energy", 0.0))
    confidence = _round(preview.get("confidence", 0.0))
    target_index = candidate.get("target_index", preview.get("target_index"))

    score = 0.0
    if enabled:
        score += 100.0
    score += projected_damage * 1.9
    score += projected_block_delta * 0.75
    score += projected_kill_count * 25.0
    score += projected_prevented_damage * 1.0
    score -= projected_unblocked_after * 2.6
    score -= self_damage * 3.0
    score += confidence * 4.0

    if action_name == "end_turn":
        score -= 6.0
        score -= remaining_energy * 0.75
        if projected_unblocked_after >= 15 and remaining_energy <= 0:
            score += 22.0
    else:
        score += min(remaining_energy, 3.0) * 0.1
        if projected_damage <= 0 and projected_block_delta > 0 and projected_unblocked_after > 0:
            score -= 7.0
        if projected_damage > 0 and isinstance(target_index, int):
            score += 4.0
            if target_index == 1:
                score += 0.2
    if depth > 1:
        score -= (depth - 1) * 0.15
    return _round(score)


def _terminal_bonus(node: dict[str, Any]) -> float:
    terminal_state = node.get("working_state", {}) if isinstance(node.get("working_state"), dict) else {}
    projected_unblocked = _round(max(0, _coerce_int(terminal_state.get("incoming_damage")) - _coerce_int(terminal_state.get("block"))))
    remaining_energy = _round(terminal_state.get("energy", 0.0))
    total_kills = _round(node.get("total_kills", 0.0))
    total_prevented = _round(node.get("total_prevented_damage", 0.0))
    score = 0.0
    score += total_kills * 3.0
    score += total_prevented * 0.15
    score -= projected_unblocked * 1.4
    if bool(node.get("terminal", False)) and str(node.get("terminal_reason", "")) == "end_turn":
        score -= remaining_energy * 0.6
    elif remaining_energy > 0 and projected_unblocked > 0:
        score -= remaining_energy * 0.3
    return _round(score)


def _node_priority(node: dict[str, Any]) -> float:
    score = _round(node.get("score", 0.0))
    depth = _coerce_int(node.get("depth"), 0)
    projected_unblocked = _round(node.get("projected_unblocked", 0.0))
    total_kills = _round(node.get("total_kills", 0.0))
    return _round(score - (depth * 0.05) - (projected_unblocked * 0.2) + (total_kills * 0.5))


def _build_line_step(candidate: dict[str, Any], preview: dict[str, Any], step_score: float, cumulative_score: float, depth: int) -> dict[str, Any]:
    return {
        "candidate_id": candidate.get("candidate_id"),
        "action_name": candidate.get("action_name"),
        "card_index": candidate.get("card_index"),
        "card_name": candidate.get("card_name"),
        "target_index": candidate.get("target_index"),
        "target_name": candidate.get("target_name"),
        "enabled": bool(candidate.get("enabled", False)),
        "score": _round(step_score),
        "cumulative_score": _round(cumulative_score),
        "reason": str(candidate.get("reason", preview.get("reason", "")) or "").strip(),
        "preview": dict(preview or {}),
        "depth": depth,
    }


def _build_search_node(
    candidate: dict[str, Any],
    working_state: dict[str, Any],
    line: list[dict[str, Any]],
    cumulative_score: float,
    root_candidate_id: str,
    depth: int,
) -> dict[str, Any]:
    projected_unblocked = max(0, _coerce_int(working_state.get("incoming_damage")) - _coerce_int(working_state.get("block")))
    total_kills = sum(_round((step.get("preview", {}) or {}).get("projected_kill_count", 0.0)) for step in line)
    total_prevented_damage = sum(_round((step.get("preview", {}) or {}).get("projected_prevented_damage", 0.0)) for step in line)
    return {
        "root_candidate_id": root_candidate_id,
        "last_candidate": dict(candidate),
        "working_state": working_state,
        "line": line,
        "score": _round(cumulative_score),
        "depth": depth,
        "projected_unblocked": _round(projected_unblocked),
        "total_kills": _round(total_kills),
        "total_prevented_damage": _round(total_prevented_damage),
        "terminal": False,
        "terminal_reason": "",
    }


def _line_sort_key(node: dict[str, Any]) -> tuple[float, float, float]:
    return (
        _node_priority(node),
        _round(node.get("score", 0.0)),
        -_round(node.get("projected_unblocked", 0.0)),
    )


def _iter_follow_up_previews(
    working_state: dict[str, Any],
    *,
    build_play_card_preview,
    build_end_turn_preview,
) -> list[dict[str, Any]]:
    previews: list[dict[str, Any]] = []
    playable_cards = [dict(card) for card in list(working_state.get("playable_cards", []) or []) if isinstance(card, dict)]
    living_enemy_indices = [
        enemy.get("index")
        for enemy in list(working_state.get("enemies", []) or [])
        if isinstance(enemy, dict) and isinstance(enemy.get("index"), int) and _coerce_int(enemy.get("current_hp"), 0) > 0
    ]

    for card in playable_cards:
        requires_target = bool(card.get("requires_target", False))
        target_indices: list[int | None] = [None]
        if requires_target:
            valid_targets = [
                target
                for target in list(card.get("valid_target_indices", []) or [])
                if isinstance(target, int)
            ]
            target_indices = valid_targets or living_enemy_indices
            if not target_indices:
                target_indices = [None]

        for target_index in target_indices:
            preview = build_play_card_preview(
                card,
                working_state,
                preferred_target_index=target_index,
                include_alternatives=True,
            )
            if isinstance(preview, dict):
                previews.append(dict(preview))

    end_turn_preview = build_end_turn_preview(working_state)
    if isinstance(end_turn_preview, dict):
        previews.append(dict(end_turn_preview))
    return previews


def _expand_visible_candidates(
    working_state: dict[str, Any],
    *,
    build_play_card_preview,
    build_end_turn_preview,
    apply_action_preview,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for preview in _iter_follow_up_previews(
        working_state,
        build_play_card_preview=build_play_card_preview,
        build_end_turn_preview=build_end_turn_preview,
    ):
        action_name = str(preview.get("action_name", "") or "")
        card_index = preview.get("card_index")
        target_index = preview.get("target_index")
        target_name = str(preview.get("target_name", "") or "")
        if action_name == "play_card":
            candidate_id = f"play_card|{card_index if isinstance(card_index, int) else '-'}|{target_index if target_index is not None else '-'}"
            matching_card = next(
                (
                    card
                    for card in list(working_state.get("playable_cards", []) or [])
                    if isinstance(card, dict) and card.get("index") == card_index
                ),
                None,
            )
            card_name = str((matching_card or {}).get("name", "") or preview.get("card_name", preview.get("label", "")) or "")
        elif action_name == "end_turn":
            candidate_id = "end_turn|-|-"
            card_name = ""
        else:
            candidate_id = str(preview.get("candidate_id", "") or f"{action_name}|-|-" )
            card_name = str(preview.get("card_name", preview.get("label", "")) or "")

        next_state = apply_action_preview(_copy_working_state(working_state), preview)
        candidates.append(
            {
                "candidate_id": candidate_id,
                "action_name": action_name,
                "card_index": card_index,
                "card_name": card_name,
                "target_index": target_index,
                "target_name": target_name,
                "enabled": bool(preview.get("enabled", False)),
                "reason": str(preview.get("reason", "") or ""),
                "preview": dict(preview),
                "working_state": next_state if isinstance(next_state, dict) else {},
            }
        )
    return candidates


def _rl_candidate_priority(candidate: dict[str, Any], root_index: int) -> tuple[float, float, float, float, float, float, float]:
    preview = dict(candidate.get("preview", {}) or {})
    action_name = str(candidate.get("action_name", preview.get("action_name", "")) or "")
    card_index = candidate.get("card_index")
    target_index = candidate.get("target_index")
    root_step_score = _candidate_step_score(candidate, preview, 1)
    candidate_index = _coerce_int(candidate.get("candidate_index"), root_index)
    confidence = _round(preview.get("confidence", 0.0))
    projected_damage = _round(preview.get("projected_damage", 0.0))
    is_targeted_play = action_name == "play_card" and isinstance(card_index, int) and isinstance(target_index, int)
    targeted_bonus = 3.0 if is_targeted_play else 0.0
    end_turn_bonus = 5.0 if action_name == "end_turn" and root_step_score >= 70.0 else 0.0
    non_end_turn_bonus = 1.0 if action_name != "end_turn" else 0.0
    return (
        root_step_score + targeted_bonus + end_turn_bonus,
        projected_damage,
        confidence,
        targeted_bonus,
        non_end_turn_bonus,
        -candidate_index,
        -root_index,
    )


def _candidate_root_rank_bonus(candidate: dict[str, Any], root_working_state: dict[str, Any]) -> float:
    preview = dict(candidate.get("preview", {}) or {})
    action_name = str(candidate.get("action_name", preview.get("action_name", "")) or "")
    incoming_damage = _coerce_int(root_working_state.get("incoming_damage"), 0)
    energy = _coerce_int(root_working_state.get("energy"), 0)
    playable_cards = [card for card in list(root_working_state.get("playable_cards", []) or []) if isinstance(card, dict)]
    targeted_attacks = [card for card in playable_cards if bool(card.get("requires_target", False))]

    if action_name == "end_turn":
        if energy <= 1 and incoming_damage >= 15:
            return 12.0
        return 0.0

    if action_name == "play_card" and isinstance(candidate.get("target_index"), int):
        if energy >= 3 and len(targeted_attacks) >= 1 and incoming_damage >= 15:
            return 3.0
        target_index = _coerce_int(candidate.get("target_index"), -1)
        return _round(max(0, 4 - target_index) * 0.01)
    return 0.0


def _encounter_future_intent_bonus(
    candidate: dict[str, Any],
    encounter_profile: dict[str, Any],
    root_working_state: dict[str, Any],
    intent_forecast: dict[str, Any],
) -> float:
    profile_id = str(encounter_profile.get("profile_id", "") or "")
    if profile_id != "lagavulin_setup_window":
        return 0.0
    if not isinstance(intent_forecast, dict) or not intent_forecast.get("available"):
        return 0.0

    preview = dict(candidate.get("preview", {}) or {})
    action_name = str(candidate.get("action_name", preview.get("action_name", "")) or "")
    card_type = str(candidate.get("card_type", "") or "").upper()
    card_id = str(candidate.get("card_id", "") or "").upper()
    projected_damage = _round(preview.get("projected_damage", 0.0))
    projected_block_delta = _round(preview.get("projected_block_delta", 0.0))
    projected_self_damage = _round(preview.get("projected_self_damage", 0.0))
    energy_cost = _coerce_int(candidate.get("energy_cost"), _coerce_int(preview.get("energy_cost"), 0))
    energy = _coerce_int(root_working_state.get("energy"), 0)
    incoming_damage = _coerce_int(root_working_state.get("incoming_damage"), 0)
    pressure_in_turns = intent_forecast.get("pressure_in_turns")
    current_move_id = str(intent_forecast.get("current_move_id", "") or "").strip().upper()
    target_index = candidate.get("target_index", preview.get("target_index"))
    target_block = _enemy_block_for_target(root_working_state, target_index)
    if not isinstance(pressure_in_turns, int):
        return 0.0

    bonus = 0.0
    if incoming_damage <= 0 and pressure_in_turns <= 1:
        if action_name == "end_turn" and energy > 0:
            bonus -= 6.0
        if action_name == "play_card" and card_type == "POWER":
            bonus += 6.0
        if action_name == "play_card" and card_id in SETUP_VALUE_CARD_IDS:
            bonus += 4.5
        if action_name == "play_card" and card_id in HIGH_SETUP_DRAW_CARD_IDS:
            if current_move_id == "SLEEP_MOVE":
                bonus += 12.0
            else:
                bonus += 10.0
        if action_name == "play_card" and card_id in HIDDEN_VALUE_SETUP_CARD_IDS:
            if current_move_id == "SLEEP_MOVE":
                bonus += 14.0
            else:
                bonus += 8.0
        if action_name == "play_card" and projected_damage > 0 and energy_cost == 0:
            bonus += 2.0
        if (
            action_name == "play_card"
            and projected_damage <= 0
            and projected_block_delta <= 0
            and projected_self_damage > 0
            and card_id not in SETUP_VALUE_CARD_IDS
            and card_id not in HIGH_SETUP_DRAW_CARD_IDS
            and card_id not in HIDDEN_VALUE_SETUP_CARD_IDS
        ):
            bonus -= 8.0
        if (
            action_name == "play_card"
            and projected_damage <= 0
            and projected_block_delta > 0
            and projected_self_damage > 0
        ):
            bonus -= 22.0
        elif (
            action_name == "play_card"
            and projected_damage <= 0
            and projected_block_delta > 0
            and card_id.startswith("DEFEND")
        ):
            bonus -= 6.0
        elif (
            action_name == "play_card"
            and projected_damage <= 0
            and projected_block_delta > 0
            and card_id not in SETUP_VALUE_CARD_IDS
        ):
            bonus -= 2.0
        if (
            action_name == "play_card"
            and projected_damage > 0
            and target_block > 0
            and target_block >= projected_damage
        ):
            if current_move_id == "SOUL_SIPHON_MOVE":
                bonus -= 2.5
            else:
                bonus -= 1.0
    return _round(bonus)


def _encounter_root_rank_bonus(
    candidate: dict[str, Any],
    encounter_profile: dict[str, Any],
    root_working_state: dict[str, Any],
) -> float:
    profile_id = str(encounter_profile.get("profile_id", "") or "")
    if not profile_id or profile_id == "generic_visible_rollout":
        return 0.0

    preview = dict(candidate.get("preview", {}) or {})
    action_name = str(candidate.get("action_name", preview.get("action_name", "")) or "")
    card_type = str(candidate.get("card_type", "") or "").upper()
    projected_damage = _round(preview.get("projected_damage", 0.0))
    projected_block_delta = _round(preview.get("projected_block_delta", 0.0))
    projected_prevented_damage = _round(preview.get("projected_prevented_damage", 0.0))
    incoming_damage = _coerce_int(root_working_state.get("incoming_damage"), 0)

    if profile_id in {"guardian_setup_window", "lagavulin_setup_window", "champ_setup_window"}:
        bonus = 0.0
        if action_name == "play_card" and card_type == "POWER":
            if profile_id == "guardian_setup_window":
                bonus += 20.0
            elif profile_id == "lagavulin_setup_window":
                bonus += 18.0
            else:
                bonus += 16.0
        if action_name == "play_card" and card_type == "ATTACK" and incoming_damage <= 0 and projected_damage <= 8:
            bonus -= 4.0
        if action_name == "end_turn" and incoming_damage <= 0:
            bonus -= 4.0
        return _round(bonus)

    if profile_id == "time_eater":
        bonus = 0.0
        if action_name == "play_card":
            bonus += min(4.0, (projected_damage * 0.18) + (projected_block_delta * 0.15) + (projected_prevented_damage * 0.08))
            if projected_damage <= 0 and projected_block_delta <= 0 and card_type != "POWER":
                bonus -= 3.0
        return _round(bonus)

    if profile_id == "slime_boss":
        if bool(preview.get("projected_split_triggered", False)):
            return 7.0
        if action_name == "end_turn" and projected_damage <= 0:
            return -2.0
        return 0.0

    return 0.0


def _build_root_result(
    root_candidate: dict[str, Any],
    node: dict[str, Any],
    rank: int,
    best_score: float,
    intent_forecast: dict[str, Any],
) -> dict[str, Any]:
    line = [dict(step) for step in list(node.get("line", []) or []) if isinstance(step, dict)]
    root_score = _round(node.get("root_score", line[0].get("score", 0.0) if line else root_candidate.get("score", 0.0)))
    rollout_bonus = _round(node.get("rollout_bonus", 0.0))
    root_rank_bonus = _round(node.get("root_rank_bonus", 0.0))
    encounter_rank_bonus = _round(node.get("encounter_rank_bonus", 0.0))
    future_intent_bonus = _round(node.get("future_intent_bonus", 0.0))
    ranking_score = _round(root_score + rollout_bonus + root_rank_bonus + encounter_rank_bonus + future_intent_bonus)
    preview = dict(root_candidate.get("preview", {}) or {})
    root_result = {
        "candidate_id": root_candidate.get("candidate_id"),
        "action_name": root_candidate.get("action_name"),
        "card_index": root_candidate.get("card_index"),
        "card_name": root_candidate.get("card_name"),
        "card_id": root_candidate.get("card_id"),
        "card_type": root_candidate.get("card_type"),
        "target_index": root_candidate.get("target_index"),
        "target_name": root_candidate.get("target_name"),
        "enabled": bool(root_candidate.get("enabled", False)),
        "score": ranking_score,
        "ranking_score": ranking_score,
        "root_score": root_score,
        "rollout_bonus": rollout_bonus,
        "root_rank_bonus": root_rank_bonus,
        "encounter_rank_bonus": encounter_rank_bonus,
        "future_intent_bonus": future_intent_bonus,
        "score_breakdown": {
            "root_score": root_score,
            "rollout_bonus": rollout_bonus,
            "root_rank_bonus": root_rank_bonus,
            "encounter_rank_bonus": encounter_rank_bonus,
            "future_intent_bonus": future_intent_bonus,
            "total_score": ranking_score,
        },
        "reason": str(root_candidate.get("reason", preview.get("reason", "")) or "").strip(),
        "preview": preview,
        "best_line": line,
        "summary_metadata": {
            "line_length": len(line),
            "terminal": bool(node.get("terminal", False)),
            "terminal_reason": str(node.get("terminal_reason", "") or ""),
            "projected_unblocked": _round(node.get("projected_unblocked", 0.0)),
            "total_kills": _round(node.get("total_kills", 0.0)),
            "total_prevented_damage": _round(node.get("total_prevented_damage", 0.0)),
            "sampled_search": True,
            "uncertainty": _round(max(0.0, 1.0 - _round((line[-1].get("preview", {}) or {}).get("confidence", 0.0), 2)), 4) if line else 1.0,
        },
        "intent_forecast_summary": str(intent_forecast.get("summary", "") or "").strip(),
        "rank": rank,
        "regret": _round(best_score - ranking_score),
    }
    return root_result


def solve_combat_turn(
    request_state: dict[str, Any] | None = None,
    *,
    get_combat_rl_state,
    hash_public_combat_state,
    build_play_card_preview,
    build_end_turn_preview,
    apply_action_preview,
    max_candidates: int = 6,
) -> dict[str, Any]:
    state = request_state if isinstance(request_state, dict) else {}
    if not callable(get_combat_rl_state) or not callable(hash_public_combat_state):
        return {
            "available": False,
            "error": "combat_teacher_dependencies_unavailable",
            "solver": "phase4_visible_rollout",
        }
    if not callable(build_play_card_preview) or not callable(build_end_turn_preview) or not callable(apply_action_preview):
        return {
            "available": False,
            "error": "combat_preview_helpers_unavailable",
            "solver": "phase4_visible_rollout",
        }

    rl_bundle = get_combat_rl_state(request_state=state)
    if not isinstance(rl_bundle, dict) or not rl_bundle:
        return {
            "available": False,
            "error": "combat_rl_state_unavailable",
            "solver": "phase4_visible_rollout",
        }

    candidates = [item for item in list(rl_bundle.get("candidates", []) or []) if isinstance(item, dict)]
    if not candidates:
        return {
            "available": False,
            "error": "no_candidates",
            "solver": "phase4_visible_rollout",
            "public_state": hash_public_combat_state(request_state=state),
        }

    scene_state = rl_bundle.get("scene_state", {}) if isinstance(rl_bundle.get("scene_state"), dict) else {}
    observation = rl_bundle.get("observation", {}) if isinstance(rl_bundle.get("observation"), dict) else {}
    deck_state = observation.get("deck_state", {}) if isinstance(observation.get("deck_state"), dict) else {}
    hand = [dict(card) for card in list(deck_state.get("hand", []) or []) if isinstance(card, dict)]
    root_working_state = _build_working_state(scene_state, hand)
    encounter_profile = detect_encounter_profile_from_candidates(candidates, combat_state=scene_state)
    intent_forecast = build_encounter_intent_forecast(encounter_profile, state, lookahead=3)

    beam_width = min(max(1, int(max_candidates or DEFAULT_BEAM_WIDTH)), DEFAULT_BEAM_WIDTH + 2)
    max_depth = DEFAULT_MAX_DEPTH
    max_root_candidates = max(1, min(int(max_candidates or DEFAULT_MAX_ROOT_CANDIDATES), len(candidates)))

    root_ranked = []
    for root_index, candidate in enumerate(candidates):
        root_ranked.append((_rl_candidate_priority(candidate, root_index), candidate))
    root_ranked.sort(key=lambda item: item[0], reverse=True)
    selected_roots = [candidate for _, candidate in root_ranked[:max_root_candidates]]

    selected_candidate_ids = {
        str(candidate.get("candidate_id", "") or "")
        for candidate in selected_roots
        if isinstance(candidate, dict)
    }
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        candidate_id = str(candidate.get("candidate_id", "") or "")
        if candidate_id in selected_candidate_ids:
            continue
        if candidate_id == "end_turn|-|-":
            selected_roots.append(candidate)
            selected_candidate_ids.add(candidate_id)
            break

    expanded_nodes = 0
    best_nodes_by_root: dict[str, dict[str, Any]] = {}

    for root_order, root_candidate in enumerate(selected_roots):
        root_preview = dict(root_candidate.get("preview", {}) or {})
        root_candidate_id = str(root_candidate.get("candidate_id", "") or "")
        root_step_score = _candidate_step_score(root_candidate, root_preview, 1)
        root_rank_bonus = _candidate_root_rank_bonus(root_candidate, root_working_state)
        encounter_rank_bonus = _encounter_root_rank_bonus(root_candidate, encounter_profile, root_working_state)
        future_intent_bonus = _encounter_future_intent_bonus(
            root_candidate,
            encounter_profile,
            root_working_state,
            intent_forecast,
        )
        root_line = [_build_line_step(root_candidate, root_preview, root_step_score, root_step_score, 1)]
        root_working_after = apply_action_preview(_copy_working_state(root_working_state), root_preview)
        if not isinstance(root_working_after, dict):
            root_working_after = _copy_working_state(root_working_state)

        root_node = _build_search_node(
            root_candidate,
            root_working_after,
            root_line,
            root_step_score,
            root_candidate_id,
            1,
        )
        root_node["root_score"] = _round(root_step_score)
        root_node["root_rank_bonus"] = _round(root_rank_bonus)
        root_node["encounter_rank_bonus"] = _round(encounter_rank_bonus)
        root_node["future_intent_bonus"] = _round(future_intent_bonus)
        root_node["root_order"] = root_order
        root_node["candidate_index"] = _coerce_int(root_candidate.get("candidate_index"), root_order)
        root_node["preview_confidence"] = _round(root_preview.get("confidence", 0.0))
        root_node["is_targeted_play"] = bool(
            root_candidate.get("action_name") == "play_card"
            and isinstance(root_candidate.get("card_index"), int)
            and isinstance(root_candidate.get("target_index"), int)
        )
        root_node["rollout_bonus"] = 0.0
        root_node["terminal_bonus"] = _round(_terminal_bonus(root_node))
        root_node["ranking_score"] = _round(
            root_node["root_score"]
            + root_node["rollout_bonus"]
            + root_node["root_rank_bonus"]
            + root_node["encounter_rank_bonus"]
            + root_node["future_intent_bonus"]
        )
        if root_candidate.get("action_name") == "end_turn":
            root_node["terminal"] = True
            root_node["terminal_reason"] = "end_turn"

        frontier = [root_node]
        best_node = root_node

        while frontier:
            frontier.sort(key=_line_sort_key, reverse=True)
            node = frontier.pop(0)
            if _line_sort_key(node) > _line_sort_key(best_node):
                best_node = node
            if bool(node.get("terminal", False)):
                continue
            depth = _coerce_int(node.get("depth"), 0)
            if depth >= max_depth:
                node["terminal"] = True
                node["terminal_reason"] = "depth_limit"
                if _line_sort_key(node) > _line_sort_key(best_node):
                    best_node = node
                continue

            next_candidates = _expand_visible_candidates(
                node.get("working_state", {}),
                build_play_card_preview=build_play_card_preview,
                build_end_turn_preview=build_end_turn_preview,
                apply_action_preview=apply_action_preview,
            )
            for candidate in next_candidates:
                next_preview = dict(candidate.get("preview", {}) or {})
                next_depth = depth + 1
                next_step_score = _candidate_step_score(candidate, next_preview, next_depth)
                cumulative_score = _round(node.get("score", 0.0) + next_step_score)
                next_line = list(node.get("line", []) or []) + [
                    _build_line_step(candidate, next_preview, next_step_score, cumulative_score, next_depth)
                ]
                next_working_state = candidate.get("working_state", {}) if isinstance(candidate.get("working_state"), dict) else {}
                next_node = _build_search_node(
                    candidate,
                    next_working_state,
                    next_line,
                    cumulative_score,
                    root_candidate_id,
                    next_depth,
                )
                raw_rollout_bonus = _round(cumulative_score + _terminal_bonus(next_node) - root_step_score)
                next_node["root_score"] = _round(root_step_score)
                next_node["root_rank_bonus"] = _round(root_rank_bonus)
                next_node["encounter_rank_bonus"] = _round(encounter_rank_bonus)
                next_node["future_intent_bonus"] = _round(future_intent_bonus)
                next_node["root_order"] = root_order
                next_node["candidate_index"] = _coerce_int(root_candidate.get("candidate_index"), root_order)
                next_node["preview_confidence"] = _round(root_preview.get("confidence", 0.0))
                next_node["is_targeted_play"] = bool(
                    root_candidate.get("action_name") == "play_card"
                    and isinstance(root_candidate.get("card_index"), int)
                    and isinstance(root_candidate.get("target_index"), int)
                )
                next_node["terminal_bonus"] = _round(_terminal_bonus(next_node))
                next_node["rollout_bonus"] = _round(max(0.0, min(raw_rollout_bonus, ROLLOUT_BONUS_CAP)))
                next_node["ranking_score"] = _round(
                    next_node["root_score"]
                    + next_node["rollout_bonus"]
                    + next_node["root_rank_bonus"]
                    + next_node["encounter_rank_bonus"]
                    + next_node["future_intent_bonus"]
                )
                if candidate.get("action_name") == "end_turn":
                    next_node["terminal"] = True
                    next_node["terminal_reason"] = "end_turn"
                elif not list(next_working_state.get("playable_cards", []) or []):
                    next_node["terminal"] = True
                    next_node["terminal_reason"] = "no_playable_cards"
                frontier.append(next_node)
                expanded_nodes += 1
            frontier.sort(key=_line_sort_key, reverse=True)
            frontier = frontier[:beam_width]

        best_nodes_by_root[root_candidate_id] = best_node

    ranked_candidates = []
    for candidate in selected_roots:
        root_candidate_id = str(candidate.get("candidate_id", "") or "")
        best_node = best_nodes_by_root.get(root_candidate_id)
        if not isinstance(best_node, dict):
            continue
        ranked_candidates.append((candidate, best_node))

    ranked_candidates.sort(
        key=lambda item: (
            _round(item[1].get("root_score", 0.0))
            + _round(item[1].get("root_rank_bonus", 0.0))
            + _round(item[1].get("encounter_rank_bonus", 0.0))
            + _round(item[1].get("future_intent_bonus", 0.0)),
            _round((item[0].get("preview", {}) or {}).get("projected_damage", 0.0)),
            _round(item[1].get("rollout_bonus", 0.0)),
            _round(item[1].get("preview_confidence", 0.0)),
            -_coerce_int(item[1].get("candidate_index"), 0),
            -_coerce_int(item[1].get("root_order"), 0),
        ),
        reverse=True,
    )

    if not ranked_candidates:
        return {
            "available": False,
            "error": "search_failed",
            "solver": "phase4_visible_rollout",
            "public_state": hash_public_combat_state(request_state=state),
        }

    best_score = _round(ranked_candidates[0][1].get("ranking_score", 0.0))
    top_candidates = []
    for rank, (candidate, node) in enumerate(ranked_candidates, start=1):
        top_candidates.append(_build_root_result(candidate, node, rank, best_score, intent_forecast))

    best = top_candidates[0] if top_candidates else None
    best_line = list(best.get("best_line", []) or []) if isinstance(best, dict) else []
    best_action = dict(best) if isinstance(best, dict) else None
    if isinstance(best_action, dict):
        best_action.pop("best_line", None)
        best_action.pop("summary_metadata", None)
        best_action.pop("rank", None)
        best_action.pop("regret", None)

    return {
        "available": True,
        "solver": "phase4_visible_rollout",
        "public_state": hash_public_combat_state(request_state=state),
        "best_action": best_action,
        "best_line": best_line,
        "ranked_candidates": top_candidates,
        "encounter_profile": encounter_profile,
        "intent_forecast": intent_forecast,
        "search_metadata": {
            "method": "beam_search_visible_rollout",
            "encounter_profile_id": encounter_profile.get("profile_id"),
            "intent_forecast_summary": intent_forecast.get("summary"),
            "candidate_count": len(candidates),
            "max_candidates": max_root_candidates,
            "expanded_nodes": expanded_nodes,
            "beam_width": beam_width,
            "max_depth": max_depth,
            "lookahead_depth": max((len(list(item.get("best_line", []) or [])) for item in top_candidates), default=1),
            "regret_available": True,
            "sampled_search": True,
            "notes": [
                "Public-information one-turn search skeleton using bounded visible-rollout beam expansion.",
                "Hidden draw is not simulated.",
                "Discard and exhaust side effects are not fully simulated.",
                "Powers, relics, status chains, and exact simulator parity remain approximated via the current preview system.",
                "This is not full MCTS and not simulator-grade parity.",
                f"Encounter profile: {encounter_profile.get('display_name', 'Generic Visible Rollout')}.",
            ],
        },
    }
