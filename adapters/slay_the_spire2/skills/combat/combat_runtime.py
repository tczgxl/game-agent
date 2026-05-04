from __future__ import annotations

import re
from typing import Any

from combat_encounter_profile import enemy_name_matches
from scene_objects import build_combat_scene_state


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "_", "-", "/", "\\", ":", ",", ".", "!", "?", "+", "(", ")"):
        text = text.replace(token, "")
    return text


def _clip_text(value: Any, limit: int = 32) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def _copy_enemy(enemy: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": _int_or_none(enemy.get("index")),
        "name": str(enemy.get("name", "") or ""),
        "enemy_id": str(enemy.get("enemy_id", enemy.get("id", "")) or ""),
        "current_hp": _int_or_none(enemy.get("current_hp")),
        "max_hp": _int_or_none(enemy.get("max_hp")),
        "is_alive": bool(enemy.get("is_alive", True)),
        "is_hittable": bool(enemy.get("is_hittable", True)),
        "intents": list(enemy.get("intents", []) or []),
    }


def _copy_enemy_list(enemies: Any) -> list[dict[str, Any]]:
    return [
        _copy_enemy(enemy)
        for enemy in list(enemies or [])
        if isinstance(enemy, dict)
    ]


def _combat_gap(combat_state: dict[str, Any]) -> int:
    incoming_damage = _int_or_none(combat_state.get("incoming_damage")) or 0
    block = _int_or_none(combat_state.get("block")) or 0
    return max(0, incoming_damage - block)


def _enemy_intent_damage(enemy: dict[str, Any]) -> int:
    total = 0
    for intent in list(enemy.get("intents", []) or []):
        if isinstance(intent, dict) and isinstance(intent.get("total_damage"), int):
            total += int(intent.get("total_damage"))
    return total


def _enemy_intent_rank(enemy: dict[str, Any]) -> int:
    has_buff = False
    for intent in list(enemy.get("intents", []) or []):
        if not isinstance(intent, dict):
            continue
        intent_type = _normalize_text(intent.get("intent_type"))
        if intent_type == "attack":
            return 2
        if intent_type in {"buff", "debuff"}:
            has_buff = True
    return 1 if has_buff else 0


def _alive_enemies(enemies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        enemy
        for enemy in enemies
        if isinstance(enemy, dict) and enemy.get("is_alive", True) and enemy.get("is_hittable", True)
    ]


def _living_enemy_count(enemies: list[dict[str, Any]]) -> int:
    return len(_alive_enemies(enemies))


def _incoming_damage(enemies: list[dict[str, Any]]) -> int:
    return sum(_enemy_intent_damage(enemy) for enemy in _alive_enemies(enemies))


def _find_enemy(enemies: list[dict[str, Any]], target_index: int | None) -> dict[str, Any] | None:
    if not isinstance(target_index, int):
        return None
    for enemy in enemies:
        if isinstance(enemy, dict) and enemy.get("index") == target_index and enemy.get("is_alive", True):
            return enemy
    return None


def _fallback_unknown_playable_cost(card: dict[str, Any], current_energy: int | None) -> int | None:
    if not isinstance(card, dict) or not bool(card.get("playable", False)):
        return None
    card_type = _normalize_text(card.get("card_type"))
    if card_type in {"curse", "status"}:
        return None
    if isinstance(current_energy, int) and current_energy <= 0:
        return 0
    # Upstream direct mode sometimes omits visible costs; use a conservative default
    # so playable cards stay enabled instead of being treated as impossible.
    return 1


def _card_energy_cost(card: dict[str, Any], current_energy: int | None) -> int:
    if bool(card.get("has_x_cost")):
        return current_energy if isinstance(current_energy, int) and current_energy >= 0 else 0
    value = _int_or_none(card.get("energy_cost"))
    if value is None:
        value = _fallback_unknown_playable_cost(card, current_energy)
    return value if value is not None else 99


def _card_block(card: dict[str, Any]) -> int:
    base_block = _int_or_none(card.get("base_block"))
    if isinstance(base_block, int):
        return max(0, base_block)
    effect_vars = dict(card.get("effect_vars", {}) or {})
    fallback = _int_or_none(effect_vars.get("block"))
    if isinstance(fallback, int):
        return max(0, fallback)
    effect_text = str(card.get("effect_text", "") or "")
    match = re.search(r"\bgain\s+(\d+)\s+block\b", effect_text, flags=re.IGNORECASE)
    if not match:
        match = re.search(r"获得\s*(\d+)\s*点格挡", effect_text)
    if match:
        return max(0, int(match.group(1)))
    return 0


def _card_damage_per_hit(card: dict[str, Any]) -> int:
    base_damage = _int_or_none(card.get("base_damage"))
    if isinstance(base_damage, int):
        return max(0, base_damage)
    effect_vars = dict(card.get("effect_vars", {}) or {})
    fallback = _int_or_none(effect_vars.get("damage"))
    if isinstance(fallback, int):
        return max(0, fallback)
    effect_text = str(card.get("effect_text", "") or "")
    match = re.search(r"\bdeal\s+(\d+)\s+damage\b", effect_text, flags=re.IGNORECASE)
    if not match:
        match = re.search(r"造成\s*(\d+)\s*点伤害", effect_text)
    if match:
        return max(0, int(match.group(1)))
    return 0


def _card_self_damage(card: dict[str, Any]) -> int:
    effect_vars = dict(card.get("effect_vars", {}) or {})
    for key in ("self_damage", "lose_hp", "hp_loss"):
        value = _int_or_none(effect_vars.get(key))
        if isinstance(value, int):
            return max(0, value)

    effect_text = str(card.get("effect_text", "") or "")
    patterns = (
        r"\blose\s+(\d+)\s+hp\b",
        r"\blose\s+(\d+)\s+health\b",
        r"失去\s*(\d+)\s*点?生命",
        r"失去\s*(\d+)\s*点?生命值",
        r"扣除?\s*(\d+)\s*点?生命",
    )
    for pattern in patterns:
        match = re.search(pattern, effect_text, flags=re.IGNORECASE)
        if match:
            return max(0, int(match.group(1)))
    return 0


def _card_hit_count(card: dict[str, Any]) -> int:
    effect_vars = dict(card.get("effect_vars", {}) or {})
    for key in ("hits", "times", "repeat", "repeat_count"):
        value = _int_or_none(effect_vars.get(key))
        if isinstance(value, int) and value > 0:
            return value

    effect_text = str(card.get("effect_text", "") or "")
    lowered = effect_text.lower()
    if "three times" in lowered or re.search(r"\b3\s+times\b", lowered):
        return 3
    if "twice" in lowered or re.search(r"\b2\s+times\b", lowered):
        return 2
    match = re.search(r"(\d+)\s*次", effect_text)
    if match:
        return max(1, int(match.group(1)))
    if "两次" in effect_text:
        return 2
    if "三次" in effect_text:
        return 3
    return 1


def _targets_all_enemies(card: dict[str, Any]) -> bool:
    target_type = _normalize_text(card.get("target_type"))
    if target_type in {"allenemy", "allenemies", "allmonsters"}:
        return True
    effect_text = str(card.get("effect_text", "") or "")
    lowered = effect_text.lower()
    return "all enemies" in lowered or "所有敌人" in effect_text or "全体敌人" in effect_text


def _build_combat_view(state: dict[str, Any]) -> dict[str, Any]:
    if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
        return {}

    combat_scene = build_combat_scene_state(state).to_dict()
    hand = [dict(card) for card in list(combat_scene.get("hand", []) or []) if isinstance(card, dict)]
    enemies = _copy_enemy_list(combat_scene.get("enemies", []))
    energy = _int_or_none(combat_scene.get("energy"))
    block = _int_or_none(combat_scene.get("block")) or 0
    available_actions = [
        str(action).strip()
        for action in list(state.get("available_actions", []) or [])
        if str(action).strip()
    ]

    return {
        "phase": "COMBAT",
        "scene_state": combat_scene,
        "hand": hand,
        "playable_cards": [dict(card) for card in list(combat_scene.get("playable_cards", []) or []) if isinstance(card, dict)],
        "enemies": enemies,
        "energy": energy,
        "max_energy": _int_or_none(combat_scene.get("max_energy")),
        "block": block,
        "turn": _int_or_none(combat_scene.get("turn")),
        "current_hp": _int_or_none(combat_scene.get("current_hp")),
        "max_hp": _int_or_none(combat_scene.get("max_hp")),
        "incoming_damage": _int_or_none(combat_scene.get("incoming_damage")) or 0,
        "relics": [str(item).strip() for item in list(combat_scene.get("relics", []) or []) if str(item).strip()],
        "piles": {
            key: _int_or_none(value) or 0
            for key, value in dict(combat_scene.get("piles", {}) or {}).items()
        },
        "available_actions": available_actions,
    }


def _is_attack_card(card: dict[str, Any]) -> bool:
    return _normalize_text(card.get("card_type")) == "attack"


def _is_skill_card(card: dict[str, Any]) -> bool:
    return _normalize_text(card.get("card_type")) == "skill"


def _is_power_card(card: dict[str, Any]) -> bool:
    return _normalize_text(card.get("card_type")) == "power"


def _normalized_enemy_names(combat_state: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for enemy in _alive_enemies(list(combat_state.get("enemies", []) or [])):
        normalized = _normalize_text(enemy.get("name"))
        if normalized:
            names.append(normalized)
    return names


def _match_enemy_name(combat_state: dict[str, Any], *tokens: str) -> bool:
    for enemy in _alive_enemies(list(combat_state.get("enemies", []) or [])):
        if enemy_name_matches(enemy, *tokens, allow_substring=True):
            return True
    return False


def _has_all_enemy_names(combat_state: dict[str, Any], *tokens: str) -> bool:
    normalized_enemies = [enemy for enemy in _alive_enemies(list(combat_state.get("enemies", []) or [])) if isinstance(enemy, dict)]
    return bool(tokens) and all(
        any(enemy_name_matches(enemy, token, allow_substring=False) for enemy in normalized_enemies)
        for token in tokens
        if str(token or "").strip()
    )


def _enemy_name_matches(enemy: dict[str, Any], *tokens: str) -> bool:
    return enemy_name_matches(enemy, *tokens, allow_substring=False)


def _hp_ratio(combat_state: dict[str, Any]) -> float:
    current_hp = _int_or_none(combat_state.get("current_hp"))
    max_hp = _int_or_none(combat_state.get("max_hp"))
    if not isinstance(current_hp, int) or not isinstance(max_hp, int) or max_hp <= 0:
        return 1.0
    return current_hp / max_hp


def _has_visible_defense(combat_state: dict[str, Any]) -> bool:
    for card in list(combat_state.get("playable_cards", []) or []):
        if isinstance(card, dict) and _card_block(card) > 0:
            return True
    return False


def _build_matchup_profile(combat_state: dict[str, Any]) -> dict[str, Any]:
    incoming_damage = _int_or_none(combat_state.get("incoming_damage")) or 0
    current_block = _int_or_none(combat_state.get("block")) or 0
    current_gap = max(0, incoming_damage - current_block)
    enemy_count = _living_enemy_count(list(combat_state.get("enemies", []) or []))
    current_hp = _int_or_none(combat_state.get("current_hp"))
    hp_ratio = _hp_ratio(combat_state)

    profile = {
        "tags": [],
        "notes": [],
        "attack_bias": 0,
        "skill_penalty": 0,
        "power_penalty": 0,
        "power_bonus": 0,
        "aoe_bias": 0,
        "single_card_value_bias": 0,
        "split_bias": 0,
        "survival_bias": 0,
        "hp_buffer_ok": False,
    }

    if isinstance(current_hp, int):
        profile["hp_buffer_ok"] = current_hp - current_gap >= 18

    if _match_enemy_name(combat_state, "Gremlin Nob", "Nob"):
        profile["tags"].append("gremlin_nob")
        profile["notes"].append("Gremlin Nob 会惩罚低价值技能牌；血量缓冲足够时，主动攻击权重更高。")
        profile["attack_bias"] += 8 if profile["hp_buffer_ok"] else 4
        profile["skill_penalty"] += 6 if profile["hp_buffer_ok"] else 2
        profile["power_penalty"] += 4

    if _match_enemy_name(combat_state, "Time Eater"):
        profile["tags"].append("time_eater")
        profile["notes"].append("Time Eater 更看重单卡价值，而不是低收益连打。")
        profile["single_card_value_bias"] += 4
        profile["skill_penalty"] += 1

    if _match_enemy_name(combat_state, "Lagavulin") and incoming_damage <= 0:
        profile["tags"].append("lagavulin_setup_window")
        profile["notes"].append("Lagavulin 还没给到可见压力时，优先落持续收益或高质量铺垫。")
        profile["power_bonus"] += 7

    if _match_enemy_name(combat_state, "Guardian", "The Guardian") and incoming_damage <= 0:
        profile["tags"].append("guardian_setup_window")
        profile["notes"].append("Guardian 的低压窗口很适合先落铺垫，不必急着交低质量攻击。")
        profile["power_bonus"] += 5

    if _match_enemy_name(combat_state, "Champ") and incoming_damage <= 0:
        profile["tags"].append("champ_setup_window")
        profile["notes"].append("Champ 暂时没给压力时，要尽量把这类铺垫窗口转成长期收益。")
        profile["power_bonus"] += 6

    if _match_enemy_name(combat_state, "Slime Boss"):
        profile["tags"].append("slime_boss")
        profile["notes"].append("Slime Boss 要提前规划分裂线；安全压进分裂通常比平推更值。")
        profile["split_bias"] += 7

    if _has_all_enemy_names(combat_state, "Donu", "Deca"):
        profile["tags"].append("donu_deca_pair")
        profile["notes"].append("Donu 会持续抬高全场强度；压力可控时，优先压 Donu 更合理。")
        profile["attack_bias"] += 1

    if _match_enemy_name(combat_state, "Reptomancer"):
        profile["tags"].append("reptomancer_daggers")
        profile["notes"].append("Reptomancer 对局里，能直接处理匕首时通常要优先减员。")
        profile["attack_bias"] += 2

    if _match_enemy_name(combat_state, "The Collector", "Collector"):
        profile["tags"].append("collector_summons")
        profile["notes"].append("Collector 的召唤物会把场面越拖越乱，能减员时别只顾着打本体。")
        profile["attack_bias"] += 1

    if _match_enemy_name(combat_state, "Bronze Automaton"):
        profile["tags"].append("automaton_summons")
        profile["notes"].append("Bronze Automaton 的附属单位会放大场面压力，能顺手减员时价值很高。")
        profile["attack_bias"] += 1

    if _match_enemy_name(combat_state, "Sentry", "Sentries", "Gremlin Leader", "Reptomancer", "The Collector"):
        profile["tags"].append("multi_target_pressure")
        profile["notes"].append("这是多目标压力盘面；AoE 和直接减员的价值会更高。")
        profile["aoe_bias"] += 3

    if _match_enemy_name(combat_state, "Book of Stabbing", "Hexaghost", "Champ", "Bronze Automaton", "Donu", "Deca"):
        profile["tags"].append("high_pressure_single")
        profile["notes"].append("这是高压精英或 Boss 对局；先活过关键可见回合更重要。")
        profile["survival_bias"] += 3

    if enemy_count > 1 and incoming_damage >= 12:
        profile["tags"].append("multi_attack_pressure")
        profile["notes"].append("当前有多个攻击者在行动；减员和补格挡都很重要。")
        profile["survival_bias"] += 2
        profile["aoe_bias"] += 1

    if current_gap >= 12 or hp_ratio <= 0.35:
        profile["tags"].append("survival_critical")
        profile["notes"].append("当前血量缓冲较薄；减伤和保命会被提高权重。")
        profile["survival_bias"] += 5

    return profile


def _has_small_greed_window(preview: dict[str, Any], combat_state: dict[str, Any]) -> bool:
    if not isinstance(preview, dict) or not isinstance(combat_state, dict):
        return False

    current_gap = max(
        0,
        (_int_or_none(combat_state.get("incoming_damage")) or 0) - (_int_or_none(combat_state.get("block")) or 0),
    )
    if current_gap <= 0 or current_gap > 4:
        return False

    current_hp = _int_or_none(combat_state.get("current_hp"))
    if not isinstance(current_hp, int) or current_hp - current_gap < 15:
        return False

    if int(preview.get("projected_damage", 0) or 0) <= 0:
        return False
    if int(preview.get("projected_kill_count", 0) or 0) > 0:
        return False

    projected_enemies = _alive_enemies(list(preview.get("projected_enemies", []) or []))
    if bool(preview.get("targets_all_enemies", False)):
        remaining = [
            _int_or_none(enemy.get("current_hp"))
            for enemy in projected_enemies
            if isinstance(enemy, dict)
        ]
        remaining = [hp for hp in remaining if isinstance(hp, int)]
        return bool(remaining) and all(0 < hp <= 3 for hp in remaining)

    target_index = _int_or_none(preview.get("target_index"))
    target = _find_enemy(projected_enemies, target_index) if isinstance(target_index, int) else None
    if not isinstance(target, dict) and len(projected_enemies) == 1:
        target = projected_enemies[0]
    if not isinstance(target, dict):
        return False

    hp_after = _int_or_none(target.get("current_hp"))
    return isinstance(hp_after, int) and 0 < hp_after <= 3


def _can_take_strategic_line(combat_state: dict[str, Any], *, max_gap: int = 6, min_hp_after_gap: int = 18) -> bool:
    current_gap = max(
        0,
        (_int_or_none(combat_state.get("incoming_damage")) or 0) - (_int_or_none(combat_state.get("block")) or 0),
    )
    if current_gap > max_gap:
        return False

    current_hp = _int_or_none(combat_state.get("current_hp"))
    return isinstance(current_hp, int) and current_hp - current_gap >= min_hp_after_gap


def _split_threshold(enemy: dict[str, Any]) -> int | None:
    max_hp = _int_or_none(enemy.get("max_hp"))
    if not isinstance(max_hp, int) or max_hp <= 0:
        return None
    return max_hp // 2


def _triggers_slime_boss_split(preview: dict[str, Any], combat_state: dict[str, Any]) -> bool:
    if not isinstance(preview, dict) or not isinstance(combat_state, dict):
        return False
    if not _match_enemy_name(combat_state, "Slime Boss"):
        return False
    if not _can_take_strategic_line(combat_state, max_gap=6, min_hp_after_gap=18):
        return False

    target_index = _int_or_none(preview.get("target_index"))
    original_enemies = _alive_enemies(list(combat_state.get("enemies", []) or []))
    projected_enemies = _alive_enemies(list(preview.get("projected_enemies", []) or []))
    original_target = _find_enemy(original_enemies, target_index) if isinstance(target_index, int) else None
    projected_target = _find_enemy(projected_enemies, target_index) if isinstance(target_index, int) else None
    if not isinstance(original_target, dict) and len(original_enemies) == 1:
        original_target = original_enemies[0]
    if not isinstance(projected_target, dict) and len(projected_enemies) == 1:
        projected_target = projected_enemies[0]
    if not isinstance(original_target, dict) or not isinstance(projected_target, dict):
        return False

    original_hp = _int_or_none(original_target.get("current_hp"))
    projected_hp = _int_or_none(projected_target.get("current_hp"))
    threshold = _split_threshold(original_target)
    if not isinstance(original_hp, int) or not isinstance(projected_hp, int) or not isinstance(threshold, int):
        return False
    return original_hp > threshold >= projected_hp


def _resolve_summon_pressure_target(
    enemies: list[dict[str, Any]],
    combat_state: dict[str, Any],
    damage: int,
) -> dict[str, Any] | None:
    if damage <= 0 or not enemies:
        return None

    pressure_summons: list[tuple[dict[str, Any], str]] = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if _match_enemy_name(combat_state, "Reptomancer") and _enemy_name_matches(enemy, "Dagger"):
            pressure_summons.append((enemy, "dagger_pressure"))
            continue
        if _match_enemy_name(combat_state, "The Collector", "Collector") and _enemy_name_matches(enemy, "Torch Head"):
            pressure_summons.append((enemy, "summon_pressure"))
            continue
        if _match_enemy_name(combat_state, "Bronze Automaton") and not _enemy_name_matches(enemy, "Bronze Automaton"):
            pressure_summons.append((enemy, "summon_pressure"))

    if not pressure_summons:
        return None

    lethal_summons = []
    for enemy, reason in pressure_summons:
        current_hp = _int_or_none(enemy.get("current_hp"))
        if isinstance(current_hp, int) and current_hp <= damage:
            lethal_summons.append((enemy, reason))

    candidates = lethal_summons or pressure_summons
    if not lethal_summons and not _can_take_strategic_line(combat_state, max_gap=10, min_hp_after_gap=18):
        return None

    def _priority(item: tuple[dict[str, Any], str]) -> tuple[int, int, int]:
        enemy, _reason = item
        hp = _int_or_none(enemy.get("current_hp"))
        hp_value = hp if isinstance(hp, int) else 999
        return (
            _enemy_intent_damage(enemy),
            _enemy_intent_rank(enemy),
            -hp_value,
        )

    chosen_enemy, chosen_reason = sorted(candidates, key=_priority, reverse=True)[0]
    return {
        "target_index": _int_or_none(chosen_enemy.get("index")),
        "target_name": str(chosen_enemy.get("name", "") or ""),
        "reason": chosen_reason,
    }


def build_combat_runtime_exports(env: dict) -> dict[str, object]:
    get_game_state_safe = env["_get_game_state_safe"]

    def _resolve_state(request_state) -> dict[str, Any]:
        return request_state if isinstance(request_state, dict) else get_game_state_safe()

    def _build_plan_step(preview: dict[str, Any]) -> dict[str, Any]:
        return {
            "action_name": preview.get("action_name"),
            "label": preview.get("label"),
            "card_index": preview.get("card_index"),
            "target_index": preview.get("target_index"),
            "target_name": preview.get("target_name"),
            "target_reason": preview.get("target_reason"),
            "reason": preview.get("reason"),
            "confidence": preview.get("confidence"),
        }

    def _build_turn_plan_payload(
        combat_state: dict[str, Any],
        working_state: dict[str, Any],
        steps: list[dict[str, Any]],
        confidence_values: list[float],
        notes: list[str],
    ) -> dict[str, Any]:
        projected_block = int(working_state.get("block", 0) or 0)
        return {
            "phase": "COMBAT",
            "energy": combat_state.get("energy"),
            "starting_block": combat_state.get("block"),
            "incoming_damage": combat_state.get("incoming_damage"),
            "steps": steps,
            "projected_block": projected_block,
            "projected_unblocked": _combat_gap(working_state),
            "remaining_energy": int(working_state.get("energy", 0) or 0),
            "confidence": round(sum(confidence_values) / len(confidence_values), 2) if confidence_values else 0.0,
            "notes": notes,
        }

    def can_play_card(card: dict[str, Any], combat_state: dict[str, Any]) -> bool:
        if not isinstance(card, dict) or not isinstance(combat_state, dict):
            return False
        if "play_card" not in set(combat_state.get("available_actions", []) or []):
            return False
        if not bool(card.get("playable", False)):
            return False
        current_energy = _int_or_none(combat_state.get("energy"))
        energy_cost = _card_energy_cost(card, current_energy)
        if isinstance(current_energy, int) and energy_cost > current_energy:
            return False
        return isinstance(_int_or_none(card.get("index")), int)

    def resolve_card_target(
        card: dict[str, Any],
        combat_state: dict[str, Any],
        preferred_target_index: int | None = None,
    ) -> dict[str, Any] | None:
        if not isinstance(card, dict) or not isinstance(combat_state, dict):
            return None
        if not bool(card.get("requires_target", False)):
            return None

        enemies = _alive_enemies(list(combat_state.get("enemies", []) or []))
        valid_target_indices = [
            item for item in list(card.get("valid_target_indices", []) or [])
            if isinstance(item, int)
        ]
        if valid_target_indices:
            enemies = [enemy for enemy in enemies if enemy.get("index") in valid_target_indices]
        if not enemies:
            return None

        if isinstance(preferred_target_index, int):
            preferred = _find_enemy(enemies, preferred_target_index)
            if preferred:
                return {
                    "target_index": preferred_target_index,
                    "target_name": str(preferred.get("name", "") or ""),
                    "reason": "preferred_target",
                }

        damage = _card_damage_per_hit(card) * _card_hit_count(card)
        lethal_targets = []
        if damage > 0 and not _targets_all_enemies(card):
            for enemy in enemies:
                current_hp = _int_or_none(enemy.get("current_hp"))
                if isinstance(current_hp, int) and current_hp <= damage:
                    lethal_targets.append(enemy)

        if (
            not lethal_targets
            and damage > 0
            and not _targets_all_enemies(card)
            and _has_all_enemy_names(combat_state, "Donu", "Deca")
            and _can_take_strategic_line(combat_state, max_gap=10, min_hp_after_gap=20)
        ):
            donu_target = next(
                (
                    enemy
                    for enemy in enemies
                    if _normalize_text(enemy.get("name")) == _normalize_text("Donu")
                ),
                None,
            )
            if isinstance(donu_target, dict):
                return {
                    "target_index": _int_or_none(donu_target.get("index")),
                    "target_name": str(donu_target.get("name", "") or ""),
                    "reason": "scaling_target",
                }

        if damage > 0 and not _targets_all_enemies(card):
            summon_target = _resolve_summon_pressure_target(enemies, combat_state, damage)
            if isinstance(summon_target, dict):
                return summon_target

        candidates = lethal_targets if lethal_targets else enemies

        def _priority(enemy: dict[str, Any]) -> tuple[int, int, int, int]:
            current_hp = _int_or_none(enemy.get("current_hp"))
            hp_value = current_hp if isinstance(current_hp, int) else 999
            return (
                _enemy_intent_rank(enemy),
                _enemy_intent_damage(enemy),
                -hp_value,
                -(_int_or_none(enemy.get("index")) or 0),
            )

        chosen = sorted(candidates, key=_priority, reverse=True)[0]
        return {
            "target_index": _int_or_none(chosen.get("index")),
            "target_name": str(chosen.get("name", "") or ""),
            "reason": "highest_visible_pressure",
        }

    def _project_card_effect(
        card: dict[str, Any],
        combat_state: dict[str, Any],
        preferred_target_index: int | None = None,
    ) -> dict[str, Any]:
        matchup_profile = _build_matchup_profile(combat_state)
        current_block = _int_or_none(combat_state.get("block")) or 0
        enemies = _copy_enemy_list(combat_state.get("enemies", []))
        target_info = resolve_card_target(card, combat_state, preferred_target_index=preferred_target_index)
        energy_now = _int_or_none(combat_state.get("energy"))
        energy_cost = _card_energy_cost(card, energy_now)
        block_delta = _card_block(card)
        damage_per_hit = _card_damage_per_hit(card)
        hit_count = _card_hit_count(card)
        damage_per_target = damage_per_hit * hit_count
        self_damage = _card_self_damage(card)
        targets_all = _targets_all_enemies(card)
        projected_damage = 0
        kill_count = 0
        prevented_damage = 0

        target_indexes: set[int] = set()
        if targets_all:
            target_indexes = {
                enemy.get("index")
                for enemy in _alive_enemies(enemies)
                if isinstance(enemy.get("index"), int)
            }
        elif isinstance(target_info, dict) and isinstance(target_info.get("target_index"), int):
            target_indexes = {int(target_info["target_index"])}

        if damage_per_target > 0:
            for enemy in enemies:
                enemy_index = _int_or_none(enemy.get("index"))
                if enemy_index not in target_indexes:
                    continue
                current_hp = _int_or_none(enemy.get("current_hp"))
                if not isinstance(current_hp, int):
                    continue
                projected_damage += damage_per_target
                next_hp = current_hp - damage_per_target
                enemy["current_hp"] = max(0, next_hp)
                if next_hp <= 0 and enemy.get("is_alive", True):
                    enemy["is_alive"] = False
                    kill_count += 1
                    prevented_damage += _enemy_intent_damage(enemy)

        alive_after = _alive_enemies(enemies)
        projected_incoming = _incoming_damage(alive_after)
        projected_block = current_block + block_delta
        projected_unblocked = max(0, projected_incoming - projected_block)
        remaining_energy = 0
        if isinstance(energy_now, int):
            remaining_energy = max(0, energy_now - energy_cost)

        confidence = 0.55
        if block_delta > 0:
            confidence += 0.15
        if damage_per_target > 0:
            confidence += 0.15
        if bool(card.get("requires_target", False)):
            confidence += 0.05 if isinstance(target_info, dict) else -0.1
        if not block_delta and not damage_per_target:
            confidence -= 0.15
        if bool(card.get("has_x_cost")):
            confidence -= 0.05
        confidence = max(0.1, min(0.95, confidence))

        notes = ["仅基于当前可见信息的预估。"]
        if not block_delta and not damage_per_target:
            notes.append("这张牌当前没有识别到明确的直伤或格挡信号。")
        if self_damage > 0:
            notes.append(f"这张牌会额外失去 {self_damage} 点生命。")
        if isinstance(target_info, dict) and str(target_info.get("reason", "")).strip() == "highest_visible_pressure":
            notes.append("目标已自动解析为当前可见压力最高的敌人。")
        if bool(card.get("has_x_cost")):
            notes.append("X 费牌的预估只按当前可见能量计算。")
        notes.extend(list(matchup_profile.get("notes", []) or [])[:2])

        return {
            "target_info": target_info,
            "matchup_profile": matchup_profile,
            "projected_enemies": enemies,
            "projected_damage": projected_damage,
            "projected_damage_per_target": damage_per_target,
            "projected_block_delta": block_delta,
            "projected_self_damage": self_damage,
            "projected_block_after": projected_block,
            "projected_incoming_after": projected_incoming,
            "projected_unblocked_after": projected_unblocked,
            "projected_kill_count": kill_count,
            "projected_prevented_damage": prevented_damage,
            "remaining_energy": remaining_energy,
            "confidence": round(confidence, 2),
            "notes": notes,
            "targets_all_enemies": targets_all,
        }

    def _build_target_reason(
        preview: dict[str, Any],
        combat_state: dict[str, Any],
        target_info: dict[str, Any] | None = None,
    ) -> str:
        target_name = str(preview.get("target_name", "") or "").strip()
        if not target_name:
            return ""

        if bool(preview.get("projected_split_triggered", False)):
            return f"目标选择：先点【{target_name}】，因为这一步能把它压进分裂线。"

        if int(preview.get("projected_kill_count", 0) or 0) > 0:
            return f"目标选择：先点【{target_name}】，因为这手能直接收掉它，立刻移除可见压力。"

        reason_key = str((target_info or {}).get("reason", "") or preview.get("target_pick_reason", "") or "").strip()
        original_target = _find_enemy(
            _alive_enemies(list(combat_state.get("enemies", []) or [])),
            _int_or_none(preview.get("target_index")),
        )
        visible_damage = _enemy_intent_damage(original_target) if isinstance(original_target, dict) else 0
        if reason_key == "highest_visible_pressure":
            if visible_damage > 0:
                return f"目标选择：先点【{target_name}】，因为它这回合的可见伤害最高，有 {visible_damage} 点。"
            return f"目标选择：先点【{target_name}】，因为它是当前最值得优先处理的目标。"
        if reason_key == "scaling_target":
            return f"目标选择：先点【{target_name}】，因为它会持续抬高对面的整体强度，压力可控时要先压它。"
        if reason_key == "dagger_pressure":
            return f"目标选择：先点【{target_name}】，因为这类匕首会立刻把场面压力抬高，能减员时要优先处理。"
        if reason_key == "summon_pressure":
            return f"目标选择：先点【{target_name}】，因为它会继续放大当前场面压力，能顺手减员时价值很高。"
        if reason_key == "preferred_target":
            return f"目标选择：当前按你指定的目标处理【{target_name}】。"
        return ""

    def _preview_has_strategic_value(preview: dict[str, Any], combat_state: dict[str, Any]) -> bool:
        if not isinstance(preview, dict):
            return False
        if int(preview.get("projected_damage", 0) or 0) > 0:
            return True
        if int(preview.get("projected_block_delta", 0) or 0) > 0:
            return True
        if int(preview.get("projected_kill_count", 0) or 0) > 0:
            return True
        if bool(preview.get("projected_split_triggered", False)):
            return True

        card = _find_playable_card_by_index(combat_state, _int_or_none(preview.get("card_index")))
        matchup_tags = {
            str(item).strip()
            for item in list(preview.get("matchup_tags", []) or [])
            if str(item).strip()
        }
        return (
            isinstance(card, dict)
            and _is_power_card(card)
            and bool({"lagavulin_setup_window", "guardian_setup_window", "champ_setup_window"} & matchup_tags)
        )

    def build_play_card_preview(
        card: dict[str, Any],
        combat_state: dict[str, Any],
        preferred_target_index: int | None = None,
        include_alternatives: bool = False,
    ) -> dict[str, Any]:
        label = _clip_text(card.get("name", "卡牌"), 24)
        preview = {
            "phase": "COMBAT",
            "action_name": "play_card",
            "label": label,
            "enabled": False,
            "card_index": _int_or_none(card.get("index")),
            "target_index": None,
            "target_name": "",
            "energy_cost": _card_energy_cost(card, _int_or_none(combat_state.get("energy"))),
            "projected_damage": 0,
            "projected_block_delta": 0,
            "projected_self_damage": 0,
            "projected_block_after": (_int_or_none(combat_state.get("block")) or 0),
            "projected_incoming_after": (_int_or_none(combat_state.get("incoming_damage")) or 0),
            "projected_unblocked_after": _combat_gap(combat_state),
            "projected_kill_count": 0,
            "projected_prevented_damage": 0,
            "remaining_energy": _int_or_none(combat_state.get("energy")) or 0,
            "confidence": 0.25,
            "reason": "当前不可执行这个动作。",
            "notes": [],
            "matchup_tags": [],
            "alternative_line": "",
            "target_pick_reason": "",
            "target_reason": "",
            "projected_split_triggered": False,
            "projected_enemies": _copy_enemy_list(combat_state.get("enemies", [])),
            "targets_all_enemies": False,
        }

        if bool(card.get("requires_target", False)) and isinstance(preferred_target_index, int):
            preferred_target = _find_enemy(
                _alive_enemies(list(combat_state.get("enemies", []) or [])),
                preferred_target_index,
            )
            if isinstance(preferred_target, dict):
                preview["target_index"] = preferred_target_index
                preview["target_name"] = str(preferred_target.get("name", "") or "")
                preview["target_pick_reason"] = "preferred_target"

        if not can_play_card(card, combat_state):
            preview["notes"] = ["这张牌当前不可打出。"]
            return preview

        effect_projection = _project_card_effect(
            card,
            combat_state,
            preferred_target_index=preferred_target_index,
        )
        target_info = effect_projection.get("target_info")
        if bool(card.get("requires_target", False)) and not isinstance(target_info, dict):
            preview["notes"] = ["这张牌需要目标，但当前没有稳定解析出目标。"]
            return preview

        preview.update(
            {
                "enabled": True,
                "target_index": target_info.get("target_index") if isinstance(target_info, dict) else None,
                "target_name": str(target_info.get("target_name", "") or "") if isinstance(target_info, dict) else "",
                "target_pick_reason": str(target_info.get("reason", "") or "") if isinstance(target_info, dict) else "",
                "projected_damage": effect_projection.get("projected_damage", 0),
                "projected_block_delta": effect_projection.get("projected_block_delta", 0),
                "projected_self_damage": effect_projection.get("projected_self_damage", 0),
                "projected_block_after": effect_projection.get("projected_block_after", preview["projected_block_after"]),
                "projected_incoming_after": effect_projection.get("projected_incoming_after", preview["projected_incoming_after"]),
                "projected_unblocked_after": effect_projection.get("projected_unblocked_after", preview["projected_unblocked_after"]),
                "projected_kill_count": effect_projection.get("projected_kill_count", 0),
                "projected_prevented_damage": effect_projection.get("projected_prevented_damage", 0),
                "remaining_energy": effect_projection.get("remaining_energy", preview["remaining_energy"]),
                "confidence": effect_projection.get("confidence", preview["confidence"]),
                "notes": list(effect_projection.get("notes", []) or []),
                "matchup_tags": list((effect_projection.get("matchup_profile") or {}).get("tags", []) or []),
                "projected_enemies": list(effect_projection.get("projected_enemies", []) or []),
                "targets_all_enemies": bool(effect_projection.get("targets_all_enemies", False)),
            }
        )
        preview["projected_split_triggered"] = _triggers_slime_boss_split(preview, combat_state)

        current_gap = _combat_gap(combat_state)
        prevented_gap = current_gap - int(preview.get("projected_unblocked_after", 0) or 0)
        small_greed_window = _has_small_greed_window(preview, combat_state)
        if int(preview.get("projected_kill_count", 0) or 0) > 0:
            preview["reason"] = "这一步可以直接收掉目标，或明显移除当前可见压力。"
        elif bool(preview.get("projected_split_triggered", False)):
            preview["reason"] = "这一步能把 Slime Boss 压进分裂线，通常比单纯平推更值。"
        elif current_gap > 0 and small_greed_window:
            preview["reason"] = "这一步会吃一点可接受的伤害，但能把目标压进很近的收头范围，当前值得先抢节奏。"
        elif prevented_gap > 0 and int(preview.get("projected_block_delta", 0) or 0) > 0:
            preview["reason"] = "这一步能补住一部分当前伤害缺口，同时不完全放掉节奏。"
        elif prevented_gap > 0:
            preview["reason"] = "这一步能减少当前回合的可见压力。"
        elif int(preview.get("projected_damage", 0) or 0) > 0 and bool(preview.get("targets_all_enemies", False)):
            preview["reason"] = "这一步能同时压低多个目标的血量，适合当前盘面。"
        elif int(preview.get("projected_damage", 0) or 0) > 0:
            preview["reason"] = "这一步是当前可打牌里最直接的稳定推进。"
        elif int(preview.get("projected_block_delta", 0) or 0) > 0:
            preview["reason"] = "这一步虽然不直接打伤害，但能先把当前回合稳住。"
        else:
            preview["reason"] = "这一步更多是基于当前可见信息的低置信度功能性预估。"

        matchup_tags = set(str(item).strip() for item in list(preview.get("matchup_tags", []) or []) if str(item).strip())
        if "lagavulin_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] = "这一步先把持续收益落地，适合当前难得的铺垫窗口。"
        elif "guardian_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] = "这一步先把铺垫价值落地，适合 Guardian 当前的低压窗口。"
        elif "champ_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] = "这一步先把长期收益落地，适合 Champ 当前暂时不给压的回合。"
        if "gremlin_nob" in matchup_tags and _is_attack_card(card):
            preview["reason"] += " Gremlin Nob 对局里，血量缓冲允许时，主动压攻击更值。"
        elif "gremlin_nob" in matchup_tags and _is_skill_card(card):
            preview["reason"] += " Gremlin Nob 对局里，只有当这张技能牌确实能补住可见缺口时，才值得先打。"
        elif "time_eater" in matchup_tags:
            preview["reason"] += " Time Eater 对局里，更优先看这张牌单独能换到多少价值。"
        elif "multi_target_pressure" in matchup_tags and bool(preview.get("targets_all_enemies", False)):
            preview["reason"] += " 多目标压力盘面下，这种同时压全场的收益会更高。"
        elif "lagavulin_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] += " Lagavulin 还没开始给压力，这种回合适合先落持续收益。"
        elif "guardian_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] += " Guardian 当前没有给出可见压力，这种窗口适合先铺垫。"
        elif "champ_setup_window" in matchup_tags and _is_power_card(card):
            preview["reason"] += " Champ 还没给出可见压力，这种回合要珍惜铺垫窗口。"

        explanation = _build_choice_explanation(preview, combat_state)
        preview["headline"] = str(explanation.get("headline", "") or "")
        preview["teaching"] = str(explanation.get("teaching", "") or "")
        preview["matchup_note"] = str(explanation.get("matchup_note", "") or "")
        preview["target_reason"] = _build_target_reason(preview, combat_state, target_info if isinstance(target_info, dict) else None)

        if include_alternatives:
            alternative_payload = _build_alternative_payload(preview, combat_state)
            if isinstance(alternative_payload, dict):
                preview["alternative_line"] = str(alternative_payload.get("line", "") or "")
                best_alternative = alternative_payload.get("best_alternative")
                if isinstance(best_alternative, dict):
                    preview["best_alternative"] = best_alternative
        return preview

    def build_end_turn_preview(combat_state: dict[str, Any]) -> dict[str, Any]:
        enabled = "end_turn" in set(combat_state.get("available_actions", []) or [])
        return {
            "phase": "COMBAT",
            "action_name": "end_turn",
            "label": "结束回合",
            "enabled": enabled,
            "energy_cost": 0,
            "projected_damage": 0,
            "projected_block_delta": 0,
            "projected_self_damage": 0,
            "projected_block_after": (_int_or_none(combat_state.get("block")) or 0),
            "projected_incoming_after": (_int_or_none(combat_state.get("incoming_damage")) or 0),
            "projected_unblocked_after": _combat_gap(combat_state),
            "projected_kill_count": 0,
            "projected_prevented_damage": 0,
            "remaining_energy": 0,
            "confidence": 0.9 if enabled else 0.25,
            "reason": "当前可见信息下没有更好的出牌线，结束回合更稳。" if enabled else "当前不能结束回合。",
            "notes": ["仅基于当前可见信息的预估。"],
            "projected_enemies": _copy_enemy_list(combat_state.get("enemies", [])),
            "targets_all_enemies": False,
        }

    def _preview_score(preview: dict[str, Any], combat_state: dict[str, Any]) -> tuple[int, int, int, int, int, int, float]:
        matchup_profile = _build_matchup_profile(combat_state)
        current_gap = _combat_gap(combat_state)
        projected_gap = int(preview.get("projected_unblocked_after", 0) or 0)
        prevented_gap = current_gap - projected_gap
        prevented_damage = int(preview.get("projected_prevented_damage", 0) or 0)
        kill_count = int(preview.get("projected_kill_count", 0) or 0)
        projected_damage = int(preview.get("projected_damage", 0) or 0)
        block_delta = int(preview.get("projected_block_delta", 0) or 0)
        self_damage = int(preview.get("projected_self_damage", 0) or 0)
        energy_cost = int(preview.get("energy_cost", 0) or 0)
        confidence = float(preview.get("confidence", 0.0) or 0.0)
        enemy_count = _living_enemy_count(list(combat_state.get("enemies", []) or []))
        aoe_bonus = 1 if enemy_count > 1 and bool(preview.get("targets_all_enemies", False)) else 0
        small_greed_bonus = 5 if _has_small_greed_window(preview, combat_state) else 0
        card = next(
            (
                item
                for item in list(combat_state.get("playable_cards", []) or [])
                if isinstance(item, dict) and item.get("index") == preview.get("card_index")
            ),
            None,
        )
        is_attack = _is_attack_card(card) if isinstance(card, dict) else False
        is_skill = _is_skill_card(card) if isinstance(card, dict) else False
        is_power = _is_power_card(card) if isinstance(card, dict) else False
        effect_density = projected_damage + block_delta + prevented_damage - self_damage
        matchup_bias = 0

        if bool(preview.get("targets_all_enemies", False)):
            matchup_bias += int(matchup_profile.get("aoe_bias", 0) or 0)

        if is_attack:
            matchup_bias += int(matchup_profile.get("attack_bias", 0) or 0)
        elif is_skill:
            matchup_bias -= int(matchup_profile.get("skill_penalty", 0) or 0)
        elif is_power:
            matchup_bias -= int(matchup_profile.get("power_penalty", 0) or 0)
            matchup_bias += int(matchup_profile.get("power_bonus", 0) or 0)

        if bool(preview.get("projected_split_triggered", False)):
            matchup_bias += int(matchup_profile.get("split_bias", 0) or 0)

        if int(matchup_profile.get("single_card_value_bias", 0) or 0) > 0:
            matchup_bias += min(
                effect_density,
                int(matchup_profile.get("single_card_value_bias", 0) or 0) + energy_cost,
            )

        if int(matchup_profile.get("survival_bias", 0) or 0) > 0:
            matchup_bias += min(
                max(prevented_gap, 0) + kill_count + max(block_delta // 5, 0),
                int(matchup_profile.get("survival_bias", 0) or 0) + 2,
            )

        if current_gap > 0:
            primary_gap_score = prevented_gap - self_damage
            primary_gap_score += small_greed_bonus
            if bool(preview.get("projected_split_triggered", False)):
                primary_gap_score += int(matchup_profile.get("split_bias", 0) or 0)
            if "gremlin_nob" in set(matchup_profile.get("tags", []) or []) and matchup_profile.get("hp_buffer_ok"):
                if is_attack and projected_damage > 0 and current_gap <= 10:
                    primary_gap_score += int(matchup_profile.get("attack_bias", 0) or 0)
                elif is_skill and projected_damage <= 0 and block_delta > 0:
                    primary_gap_score -= min(prevented_gap, int(matchup_profile.get("skill_penalty", 0) or 0))

            return (
                primary_gap_score,
                matchup_bias,
                kill_count + aoe_bonus,
                prevented_damage,
                block_delta,
                projected_damage - energy_cost - (self_damage * 2),
                confidence - (energy_cost * 0.01) - (self_damage * 0.02),
            )

        return (
            matchup_bias - self_damage,
            kill_count + aoe_bonus,
            prevented_damage,
            projected_damage - (self_damage * 2),
            block_delta,
            -energy_cost,
            confidence - (self_damage * 0.02),
        )

    def _find_playable_card_by_index(combat_state: dict[str, Any], card_index: int | None) -> dict[str, Any] | None:
        if not isinstance(card_index, int):
            return None
        return next(
            (
                item
                for item in list(combat_state.get("playable_cards", []) or [])
                if isinstance(item, dict) and item.get("index") == card_index
            ),
            None,
        )

    def _build_alternative_line(
        chosen_preview: dict[str, Any],
        alternative_preview: dict[str, Any],
        combat_state: dict[str, Any],
    ) -> str:
        chosen_label = str(chosen_preview.get("label", "当前方案") or "当前方案").strip()
        alt_label = str(alternative_preview.get("label", "另一张牌") or "另一张牌").strip()
        chosen_gap = int(chosen_preview.get("projected_unblocked_after", 0) or 0)
        alt_gap = int(alternative_preview.get("projected_unblocked_after", 0) or 0)
        chosen_kill = int(chosen_preview.get("projected_kill_count", 0) or 0)
        alt_kill = int(alternative_preview.get("projected_kill_count", 0) or 0)
        chosen_prevented = int(chosen_preview.get("projected_prevented_damage", 0) or 0)
        alt_prevented = int(alternative_preview.get("projected_prevented_damage", 0) or 0)
        chosen_damage = int(chosen_preview.get("projected_damage", 0) or 0)
        alt_damage = int(alternative_preview.get("projected_damage", 0) or 0)
        chosen_block = int(chosen_preview.get("projected_block_delta", 0) or 0)
        alt_block = int(alternative_preview.get("projected_block_delta", 0) or 0)
        chosen_self_damage = int(chosen_preview.get("projected_self_damage", 0) or 0)
        alt_self_damage = int(alternative_preview.get("projected_self_damage", 0) or 0)
        matchup_tags = {
            str(item).strip()
            for item in list(chosen_preview.get("matchup_tags", []) or []) + list(alternative_preview.get("matchup_tags", []) or [])
            if str(item).strip()
        }
        chosen_card = _find_playable_card_by_index(combat_state, _int_or_none(chosen_preview.get("card_index")))
        alternative_card = _find_playable_card_by_index(combat_state, _int_or_none(alternative_preview.get("card_index")))

        if "gremlin_nob" in matchup_tags and isinstance(chosen_card, dict) and isinstance(alternative_card, dict):
            if _is_attack_card(chosen_card) and _is_skill_card(alternative_card):
                return f"为什么不先打【{alt_label}】：Gremlin Nob 会惩罚低价值技能牌，而【{chosen_label}】能更主动地保住节奏。"
            if _is_skill_card(chosen_card) and _is_attack_card(alternative_card) and chosen_gap < alt_gap:
                return f"为什么不先打【{alt_label}】：它更偏推进，但【{chosen_label}】能把当前伤害缺口从 {alt_gap} 降到 {chosen_gap}。"

        if "time_eater" in matchup_tags and (chosen_damage + chosen_block) > (alt_damage + alt_block):
            return f"为什么不先打【{alt_label}】：在 Time Eater 对局里，【{chosen_label}】的单卡价值更高。"

        if "multi_target_pressure" in matchup_tags and bool(chosen_preview.get("targets_all_enemies", False)) and not bool(alternative_preview.get("targets_all_enemies", False)):
            return f"为什么不先打【{alt_label}】：【{chosen_label}】能同时压多个目标，不只是处理一个点。"

        if "lagavulin_setup_window" in matchup_tags and isinstance(chosen_card, dict) and isinstance(alternative_card, dict):
            if _is_power_card(chosen_card) and _is_attack_card(alternative_card):
                return f"为什么不先打【{alt_label}】：Lagavulin 还没开始给压力，这一手先落【{chosen_label}】的长期收益更好。"

        if "guardian_setup_window" in matchup_tags and isinstance(chosen_card, dict) and isinstance(alternative_card, dict):
            if _is_power_card(chosen_card) and _is_attack_card(alternative_card):
                return f"为什么不先打【{alt_label}】：Guardian 这类低压窗口很适合先落【{chosen_label}】的铺垫价值。"

        if "champ_setup_window" in matchup_tags and isinstance(chosen_card, dict) and isinstance(alternative_card, dict):
            if _is_power_card(chosen_card) and _is_attack_card(alternative_card):
                return f"为什么不先打【{alt_label}】：Champ 这回合还没给压力，先把【{chosen_label}】的长期收益落地更好。"

        if "donu_deca_pair" in matchup_tags and str(chosen_preview.get("target_pick_reason", "")).strip() == "scaling_target":
            return f"为什么先点【{chosen_label}】这个目标：它会持续抬高全场强度，压力可控时优先压它更合理。"

        if str(chosen_preview.get("target_pick_reason", "")).strip() in {"dagger_pressure", "summon_pressure"}:
            return f"为什么先点【{chosen_label}】这个目标：它是当前更该优先减掉的场面压力来源。"

        if bool(chosen_preview.get("projected_split_triggered", False)):
            return f"为什么不先打【{alt_label}】：【{chosen_label}】这一步能把 Slime Boss 压进分裂线。"

        if alt_self_damage > chosen_self_damage and alt_damage >= chosen_damage:
            return (
                f"为什么不先打【{alt_label}】：它虽然能多打一些伤害，"
                f"但会额外失去 {alt_self_damage} 点生命；当前更稳的是先用【{chosen_label}】。"
            )

        if alt_gap > chosen_gap:
            return f"为什么不先打【{alt_label}】：它会留下 {alt_gap} 点伤害缺口，而【{chosen_label}】只会留下 {chosen_gap} 点。"

        if chosen_kill > alt_kill:
            return f"为什么不先打【{alt_label}】：【{chosen_label}】这手能移除更多当前可见压力。"

        if chosen_prevented > alt_prevented:
            return f"为什么不先打【{alt_label}】：【{chosen_label}】这手能减少更多当前可见压力。"

        if chosen_block > alt_block and chosen_damage >= alt_damage:
            return f"为什么不先打【{alt_label}】：【{chosen_label}】能补住更多当前缺口，而且没有明显丢掉节奏。"

        if chosen_damage > alt_damage and chosen_block >= alt_block:
            return f"为什么不先打【{alt_label}】：【{chosen_label}】在当前盘面上的可见交换更强。"

        return f"为什么不先打【{alt_label}】：【{chosen_label}】是当前回合更好的可见交换。"

    def _build_general_explanation(combat_state: dict[str, Any]) -> dict[str, Any]:
        incoming = _int_or_none(combat_state.get("incoming_damage")) or 0
        block = _int_or_none(combat_state.get("block")) or 0
        gap = max(0, incoming - block)
        enemy_count = _living_enemy_count(list(combat_state.get("enemies", []) or []))
        matchup_profile = _build_matchup_profile(combat_state)
        matchup_tags = set(str(item).strip() for item in list(matchup_profile.get("tags", []) or []) if str(item).strip())
        has_visible_defense = _has_visible_defense(combat_state)

        if incoming <= 0:
            headline = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u662f\u53ef\u89c1\u7684\u8f93\u51fa\u7a97\u53e3\uff0c\u654c\u65b9\u672c\u56de\u5408\u6ca1\u6709\u53ef\u89c1\u4f24\u5bb3\u3002"
            teaching = "\u6559\u5b66\u91cd\u70b9\uff1a\u53ef\u63a7\u56de\u5408\u91cc\uff0c\u4f18\u5148\u62ff\u7a33\u5b9a\u8f93\u51fa\u6216\u9ad8\u8d28\u91cf\u94fa\u57ab\uff0c\u4e0d\u5fc5\u4e3a\u4e86\u8d76\u8282\u594f\u786c\u6253\u4f4e\u4ef7\u503c\u724c\u3002"
        elif "survival_critical" in matchup_tags:
            headline = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u662f\u4fdd\u547d\u56de\u5408\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\uff0c\u8fd8\u5dee {gap}\u3002"
            teaching = "\u6559\u5b66\u91cd\u70b9\uff1a\u8fd9\u79cd\u56de\u5408\u8981\u5148\u4fdd\u8bc1\u80fd\u6d3b\u8fc7\u8fd9\u4e00\u8f6e\uff0c\u4e0d\u8981\u9884\u8bbe\u4e0b\u4e00\u62bd\u4e00\u5b9a\u80fd\u6551\u56de\u6765\u3002"
        elif gap > 0 and ("high_pressure_single" in matchup_tags or "multi_attack_pressure" in matchup_tags):
            headline = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u662f\u9ad8\u538b\u56de\u5408\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\uff0c\u8fd8\u5dee {gap}\u3002"
            teaching = (
                "\u6559\u5b66\u91cd\u70b9\uff1a\u8fd9\u79cd\u56de\u5408\u8981\u4f18\u5148\u5904\u7406\u6700\u5371\u9669\u7684\u7f3a\u53e3\uff0c\u80fd\u51cf\u538b\u6216\u51cf\u5458\u7684\u724c\u4f1a\u6bd4\u7eaf\u8d2a\u8f93\u51fa\u66f4\u503c\u3002"
                if has_visible_defense
                else "\u6559\u5b66\u91cd\u70b9\uff1a\u5f53\u524d\u538b\u529b\u5df2\u7ecf\u5f88\u9ad8\uff0c\u4f46\u624b\u91cc\u6ca1\u6709\u7a33\u5b9a\u8865\u7ebf\u724c\uff0c\u8981\u4f18\u5148\u770b\u80fd\u4e0d\u80fd\u76f4\u63a5\u51cf\u5c11\u5bf9\u9762\u7684\u53ef\u89c1\u538b\u529b\u3002"
            )
        elif gap > 0:
            headline = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u6709\u4f24\u5bb3\u538b\u529b\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\uff0c\u8fd8\u5dee {gap}\u3002"
            teaching = (
                "\u6559\u5b66\u91cd\u70b9\uff1a\u5982\u679c\u624b\u91cc\u6709\u7a33\u5b9a\u9632\u724c\uff0c\u5148\u628a\u6700\u5371\u9669\u7684\u7f3a\u53e3\u8865\u4f4f\uff0c\u518d\u6309\u65b0\u72b6\u6001\u91cd\u7b97\u4e0b\u4e00\u624b\u3002"
                if has_visible_defense
                else "\u6559\u5b66\u91cd\u70b9\uff1a\u8fd9\u79cd\u56de\u5408\u9700\u8981\u5e73\u8861\u9632\u7ebf\u548c\u8f93\u51fa\uff0c\u5148\u770b\u80fd\u4e0d\u80fd\u7528\u5355\u6b65\u5c31\u51cf\u6389\u90e8\u5206\u53ef\u89c1\u538b\u529b\u3002"
            )
        else:
            headline = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u4f24\u5bb3\u538b\u529b\u53ef\u63a7\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\u5df2\u7ecf\u8986\u76d6\u3002"
            teaching = "\u6559\u5b66\u91cd\u70b9\uff1a\u53ef\u63a7\u56de\u5408\u91cc\uff0c\u4f18\u5148\u6253\u7a33\u5b9a\u6536\u76ca\u66f4\u9ad8\u7684\u724c\uff0c\u4e0d\u8981\u4e3a\u4e86\u51d1\u64cd\u4f5c\u800c\u964d\u4f4e\u5355\u724c\u8d28\u91cf\u3002"

        matchup_note = ""
        if "gremlin_nob" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aGremlin Nob \u5bf9\u4f4e\u4ef7\u503c\u6280\u80fd\u724c\u60e9\u7f5a\u5f88\u91cd\uff0c\u8840\u91cf\u7f13\u51b2\u591f\u65f6\u4e3b\u52a8\u538b\u4f24\u5bb3\u66f4\u597d\u3002"
        elif "time_eater" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aTime Eater \u66f4\u770b\u91cd\u5355\u5361\u4ef7\u503c\uff0c\u5c3d\u91cf\u907f\u514d\u4f4e\u6536\u76ca\u8fde\u6253\u3002"
        elif "lagavulin_setup_window" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aLagavulin \u8fd8\u6ca1\u5f00\u59cb\u7ed9\u53ef\u89c1\u538b\u529b\uff0c\u8fd9\u79cd\u56de\u5408\u8981\u73cd\u60dc\u94fa\u57ab\u7a97\u53e3\u3002"
        elif "guardian_setup_window" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aGuardian \u5f53\u524d\u662f\u4f4e\u538b\u7a97\u53e3\uff0c\u53ef\u4ee5\u5148\u628a\u94fa\u57ab\u6216\u589e\u76ca\u843d\u5730\u3002"
        elif "champ_setup_window" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aChamp \u6682\u65f6\u6ca1\u7ed9\u538b\u65f6\uff0c\u8981\u73cd\u60dc\u94fa\u57ab\u7a97\u53e3\uff0c\u522b\u6d6a\u8d39\u6210\u4f4e\u8d28\u91cf\u5e73\u63a8\u3002"
        elif "slime_boss" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aSlime Boss \u8981\u63d0\u524d\u7ba1\u7406\u5206\u88c2\u7ebf\uff0c\u5b89\u5168\u538b\u8fdb\u5206\u88c2\u901a\u5e38\u6bd4\u5e73\u63a8\u66f4\u91cd\u8981\u3002"
        elif "donu_deca_pair" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aDonu \u4f1a\u6301\u7eed\u628a\u573a\u9762\u6298\u5230\u66f4\u96be\u5904\u7406\uff0c\u538b\u529b\u53ef\u63a7\u65f6\u8981\u8003\u8651\u4f18\u5148\u538b Donu\u3002"
        elif "reptomancer_daggers" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aReptomancer \u7684\u5315\u9996\u4f1a\u5feb\u901f\u628a\u573a\u9762\u53d8\u5f97\u96be\u5904\u7406\uff0c\u80fd\u51cf\u5458\u65f6\u8981\u4f18\u5148\u51cf\u5458\u3002"
        elif "collector_summons" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aCollector \u7684\u53ec\u5524\u7269\u4f1a\u8ba9\u573a\u9762\u8d8a\u6253\u8d8a\u4e71\uff0c\u80fd\u987a\u624b\u51cf\u5458\u65f6\u4ef7\u503c\u5f88\u9ad8\u3002"
        elif "automaton_summons" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1aBronze Automaton \u7684\u9644\u5c5e\u5355\u4f4d\u4f1a\u653e\u5927\u573a\u9762\u538b\u529b\uff0c\u80fd\u51cf\u5458\u65f6\u4e0d\u8981\u53ea\u76ef\u7740\u672c\u4f53\u3002"
        elif "multi_target_pressure" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1a\u8fd9\u662f\u591a\u76ee\u6807\u538b\u529b\u76d8\u9762\uff0cAoE \u548c\u76f4\u63a5\u51cf\u5458\u7684\u4ef7\u503c\u4f1a\u660e\u663e\u4e0a\u5347\u3002"
        elif "high_pressure_single" in matchup_tags:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1a\u8fd9\u662f\u9ad8\u538b\u5355\u4f53\u5bf9\u5c40\uff0c\u5148\u4fdd\u8bc1\u4e0d\u88ab\u5173\u952e\u56de\u5408\u6253\u7a7f\u3002"

        if enemy_count > 1 and not matchup_note:
            matchup_note = "\u5bf9\u5c40\u63d0\u9192\uff1a\u591a\u76ee\u6807\u56de\u5408\u8981\u540c\u65f6\u770b\u603b\u4f24\u5bb3\u3001\u51cf\u5458\u548c\u540e\u7eed\u8282\u594f\u3002"

        return {
            "headline": headline,
            "teaching": teaching,
            "matchup_note": matchup_note,
        }

    def _build_choice_explanation(chosen_preview: dict[str, Any], combat_state: dict[str, Any]) -> dict[str, Any]:
        summary = _build_general_explanation(combat_state)
        incoming = _int_or_none(combat_state.get("incoming_damage")) or 0
        block = _int_or_none(combat_state.get("block")) or 0
        gap = max(0, incoming - block)
        chosen_gap = int(chosen_preview.get("projected_unblocked_after", 0) or 0)
        chosen_block = int(chosen_preview.get("projected_block_delta", 0) or 0)
        chosen_damage = int(chosen_preview.get("projected_damage", 0) or 0)
        chosen_kill = int(chosen_preview.get("projected_kill_count", 0) or 0)
        chosen_prevented = int(chosen_preview.get("projected_prevented_damage", 0) or 0)
        small_greed_window = _has_small_greed_window(chosen_preview, combat_state)
        split_triggered = bool(chosen_preview.get("projected_split_triggered", False))
        matchup_tags = {
            str(item).strip()
            for item in list(chosen_preview.get("matchup_tags", []) or [])
            if str(item).strip()
        }
        chosen_card = _find_playable_card_by_index(combat_state, _int_or_none(chosen_preview.get("card_index")))

        if incoming <= 0:
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u4e00\u624b\u662f\u5728\u53ef\u89c1\u8f93\u51fa\u7a97\u53e3\u91cc\u62ff\u7a33\u5b9a\u6536\u76ca\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u6ca1\u6709\u53ef\u89c1\u538b\u529b\u65f6\uff0c\u4f18\u5148\u62ff\u7a33\u5b9a\u8f93\u51fa\u6216\u9ad8\u8d28\u91cf\u94fa\u57ab\uff0c\u4e0d\u5fc5\u786c\u4ea4\u98ce\u9669\u724c\u3002"
        elif split_triggered:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u4e00\u624b\u80fd\u628a Slime Boss \u538b\u8fdb\u5206\u88c2\u7ebf\uff0c\u539f\u59cb\u7f3a\u53e3 {gap}\uff0c\u6253\u5b8c\u540e\u5269 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u53ea\u8981\u8840\u7ebf\u7f13\u51b2\u5141\u8bb8\uff0c\u4e3b\u52a8\u628a Slime Boss \u63a8\u8fdb\u5408\u7406\u5206\u88c2\uff0c\u901a\u5e38\u6bd4\u5355\u7eaf\u591a\u6321\u51e0\u70b9\u66f4\u503c\u3002"
        elif chosen_kill > 0:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u6709\u538b\u529b\uff0c\u4f46\u8fd9\u4e00\u624b\u80fd\u76f4\u63a5\u79fb\u9664\u53ef\u89c1\u538b\u529b\u3002\u539f\u59cb\u7f3a\u53e3 {gap}\uff0c\u9884\u4f30\u6253\u5b8c\u540e\u5269 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u80fd\u76f4\u63a5\u51cf\u5458\u6216\u6536\u6389\u8f93\u51fa\u6765\u6e90\u65f6\uff0c\u51cf\u538b\u901a\u5e38\u6bd4\u7eaf\u8865\u9632\u66f4\u503c\u3002"
        elif gap > 0 and chosen_block > 0 and chosen_damage > 0:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u6709\u4f24\u5bb3\u538b\u529b\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\uff0c\u8fd9\u4e00\u624b\u540e\u7f3a\u53e3\u4f1a\u964d\u5230 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u8fd9\u624b\u540c\u65f6\u8865\u7ebf\u548c\u63a8\u8fdb\uff0c\u662f\u9ad8\u538b\u56de\u5408\u91cc\u6700\u7a33\u7684\u4ea4\u6362\u3002"
        elif gap > 0 and chosen_block > 0:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u6709\u4f24\u5bb3\u538b\u529b\u3002\u53ef\u89c1\u4f24\u5bb3 {incoming}\uff0c\u5f53\u524d\u683c\u6321 {block}\uff0c\u8fd9\u4e00\u624b\u540e\u7f3a\u53e3\u4f1a\u4ece {gap} \u964d\u5230 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u5148\u628a\u6700\u5371\u9669\u7684\u7f3a\u53e3\u8865\u4f4f\uff0c\u6253\u5b8c\u540e\u518d\u6309\u65b0\u72b6\u6001\u91cd\u7b97\u4e0b\u4e00\u624b\u3002"
        elif gap > 0 and chosen_prevented > 0:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u6709\u4f24\u5bb3\u538b\u529b\u3002\u8fd9\u4e00\u624b\u4f1a\u51cf\u6389\u90e8\u5206\u53ef\u89c1\u538b\u529b\uff0c\u9884\u4f30\u7f3a\u53e3\u964d\u5230 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u6709\u4e9b\u56de\u5408\u8865\u7ebf\u4e0d\u662f\u9760\u5355\u7eaf\u52a0\u683c\u6321\uff0c\u800c\u662f\u9760\u51cf\u6389\u5bf9\u9762\u7684\u8f93\u51fa\u6765\u6e90\u3002"
        elif gap > 0 and small_greed_window:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u538b\u529b\u4e0d\u5927\uff0c\u53ef\u4ee5\u63a5\u53d7\u5c0f\u5e45\u5403\u4f24\u6765\u5148\u62a2\u8282\u594f\u3002\u539f\u59cb\u7f3a\u53e3 {gap}\uff0c\u8fd9\u4e00\u624b\u540e\u5269 {chosen_gap}\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u5f53\u53ef\u89c1\u4f24\u5bb3\u4e0d\u9ad8\u3001\u8840\u91cf\u7f13\u51b2\u8db3\u591f\uff0c\u800c\u4e14\u80fd\u628a\u76ee\u6807\u538b\u5230\u5f88\u8fd1\u7684\u6536\u5934\u8303\u56f4\u65f6\uff0c\u53ef\u4ee5\u63a5\u53d7\u5c11\u91cf\u5403\u4f24\u6362\u540e\u7eed\u4e3b\u52a8\u6743\u3002"
        elif "time_eater" in matchup_tags:
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u53ef\u89c1\u538b\u529b\u53ef\u63a7\uff0c\u8fd9\u624b\u66f4\u770b\u91cd\u5355\u5361\u4ef7\u503c\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1aTime Eater \u5bf9\u5c40\u91cc\uff0c\u8981\u4f18\u5148\u8003\u8651\u8fd9\u5f20\u724c\u5355\u72ec\u80fd\u6362\u5230\u591a\u5c11\u6536\u76ca\uff0c\u800c\u4e0d\u662f\u5355\u7eaf\u770b\u51fa\u724c\u6570\u3002"
        elif "multi_target_pressure" in matchup_tags and bool(chosen_preview.get("targets_all_enemies", False)):
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u662f\u591a\u76ee\u6807\u538b\u529b\u76d8\u9762\uff0c\u8fd9\u4e00\u624b\u80fd\u540c\u65f6\u538b\u591a\u4e2a\u76ee\u6807\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u591a\u76ee\u6807\u56de\u5408\u91cc\uff0cAoE \u4ef7\u503c\u4e0d\u53ea\u662f\u603b\u4f24\u5bb3\uff0c\u8fd8\u5305\u62ec\u540e\u7eed\u8282\u594f\u548c\u51cf\u8f7b\u76d8\u9762\u538b\u529b\u3002"
        elif chosen_damage > 0:
            summary["headline"] = f"\u5c40\u9762\u5224\u65ad\uff1a\u5f53\u524d\u538b\u529b\u53ef\u63a7\uff0c\u8fd9\u4e00\u624b\u66f4\u504f\u5411\u7a33\u5b9a\u63a8\u8fdb\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u53ef\u63a7\u56de\u5408\u91cc\uff0c\u4f18\u5148\u6253\u5355\u6b65\u6536\u76ca\u66f4\u9ad8\u3001\u526f\u4f5c\u7528\u66f4\u5c11\u7684\u724c\u3002"

        if "lagavulin_setup_window" in matchup_tags and isinstance(chosen_card, dict) and _is_power_card(chosen_card):
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u662f Lagavulin \u8fd8\u672a\u7ed9\u538b\u7684\u94fa\u57ab\u7a97\u53e3\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u5bf9\u65b9\u8fd8\u6ca1\u7ed9\u5230\u53ef\u89c1\u4f24\u5bb3\u65f6\uff0c\u4f18\u5148\u843d\u4e0b\u6301\u7eed\u6536\u76ca\u724c\uff0c\u901a\u5e38\u6bd4\u7acb\u5373\u6253\u4f4e\u8d28\u91cf\u8f93\u51fa\u66f4\u503c\u3002"
        elif "guardian_setup_window" in matchup_tags and isinstance(chosen_card, dict) and _is_power_card(chosen_card):
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u662f Guardian \u7684\u4f4e\u538b\u94fa\u57ab\u7a97\u53e3\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1aGuardian \u6682\u65f6\u6ca1\u7ed9\u51fa\u538b\u529b\u65f6\uff0c\u4f18\u5148\u843d\u4e0b\u94fa\u57ab\u6216\u589e\u76ca\uff0c\u901a\u5e38\u6bd4\u7acb\u5373\u6253\u4f4e\u8d28\u91cf\u4f24\u5bb3\u66f4\u503c\u3002"
        elif "champ_setup_window" in matchup_tags and isinstance(chosen_card, dict) and _is_power_card(chosen_card):
            summary["headline"] = "\u5c40\u9762\u5224\u65ad\uff1a\u8fd9\u662f Champ \u6682\u65f6\u4e0d\u7ed9\u538b\u7684\u94fa\u57ab\u56de\u5408\u3002"
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1aChamp \u8fd9\u79cd\u5bf9\u5c40\u8981\u628a\u5b89\u5168\u56de\u5408\u5c3d\u91cf\u8f6c\u6210\u957f\u671f\u6536\u76ca\uff0c\u800c\u4e0d\u662f\u6d6a\u8d39\u6210\u4f4e\u8d28\u91cf\u5e73\u63a8\u3002"

        if "gremlin_nob" in matchup_tags and chosen_damage > 0:
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1aGremlin Nob \u5bf9\u5c40\u4e0d\u662f\u9ed8\u8ba4\u5148\u9632\uff0c\u800c\u662f\u770b\u8840\u91cf\u7f13\u51b2\u662f\u5426\u5141\u8bb8\u4f60\u4e3b\u52a8\u538b\u8282\u594f\u3002"
        elif "gremlin_nob" in matchup_tags and chosen_block > 0:
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u8fd9\u624b\u867d\u7136\u662f\u6280\u80fd\u724c\uff0c\u4f46\u8fd9\u91cc\u662f\u4e3a\u4e86\u7acb\u523b\u8865\u4f4f\u53ef\u89c1\u7f3a\u53e3\uff0c\u4e0d\u662f\u7a7a\u8fc7\u8282\u594f\u3002"

        return summary

    def _build_alternative_payload(chosen_preview: dict[str, Any], combat_state: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(chosen_preview, dict) or not chosen_preview.get("enabled"):
            return None

        chosen_index = _int_or_none(chosen_preview.get("card_index"))
        alternatives = []
        for card in list(combat_state.get("playable_cards", []) or []):
            if not isinstance(card, dict):
                continue
            if chosen_index is not None and card.get("index") == chosen_index:
                continue
            alternative_preview = build_play_card_preview(card, combat_state, include_alternatives=False)
            if not isinstance(alternative_preview, dict) or not alternative_preview.get("enabled"):
                continue
            alternatives.append(alternative_preview)

        if not alternatives:
            return None

        best_alternative = sorted(
            alternatives,
            key=lambda item: _preview_score(item, combat_state),
            reverse=True,
        )[0]

        return {
            "line": _build_alternative_line(chosen_preview, best_alternative, combat_state),
            "best_alternative": {
                "label": best_alternative.get("label"),
                "card_index": best_alternative.get("card_index"),
                "target_index": best_alternative.get("target_index"),
                "target_name": best_alternative.get("target_name"),
                "reason": best_alternative.get("reason"),
                "projected_unblocked_after": best_alternative.get("projected_unblocked_after"),
                "projected_damage": best_alternative.get("projected_damage"),
                "projected_block_delta": best_alternative.get("projected_block_delta"),
            },
        }

    def get_combat_explanation_summary(
        request_state=None,
        action_name: str = "",
        card_index: int | None = None,
        target_index: int | None = None,
        **_kwargs,
    ) -> dict[str, Any]:
        state = _resolve_state(request_state)
        combat_state = _build_combat_view(state)
        if not combat_state:
            return {}

        normalized_action = str(action_name or "").strip().lower()
        if normalized_action == "play_card" and isinstance(card_index, int):
            preview = get_combat_action_preview(
                request_state=state,
                action_name="play_card",
                card_index=card_index,
                target_index=target_index,
            )
            if not isinstance(preview, dict):
                return {}
            return {
                "headline": str(preview.get("headline", "") or ""),
                "teaching": str(preview.get("teaching", "") or ""),
                "matchup_note": str(preview.get("matchup_note", "") or ""),
            }

        if normalized_action == "end_turn":
            summary = _build_general_explanation(combat_state)
            summary["teaching"] = "\u6559\u5b66\u91cd\u70b9\uff1a\u5f53\u524d\u770b\u4e0d\u5230\u66f4\u597d\u7684\u53ef\u89c1\u51fa\u724c\u7ebf\uff0c\u7ed3\u675f\u56de\u5408\u6bd4\u4e71\u4ea4\u4f4e\u4ef7\u503c\u724c\u66f4\u7a33\u3002"
            return summary

        return _build_general_explanation(combat_state)

    def _apply_action_preview(combat_state: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
        current_hp = _int_or_none(combat_state.get("current_hp"))
        projected_self_damage = int(preview.get("projected_self_damage", 0) or 0)
        next_state = {
            "phase": "COMBAT",
            "scene_state": dict(combat_state.get("scene_state", {}) or {}),
            "hand": [dict(card) for card in list(combat_state.get("hand", []) or []) if isinstance(card, dict)],
            "playable_cards": [],
            "enemies": _copy_enemy_list(preview.get("projected_enemies", combat_state.get("enemies", []))),
            "energy": int(preview.get("remaining_energy", 0) or 0),
            "max_energy": _int_or_none(combat_state.get("max_energy")),
            "block": int(preview.get("projected_block_after", 0) or 0),
            "incoming_damage": int(preview.get("projected_incoming_after", 0) or 0),
            "turn": _int_or_none(combat_state.get("turn")),
            "current_hp": max(0, current_hp - projected_self_damage) if isinstance(current_hp, int) else None,
            "max_hp": _int_or_none(combat_state.get("max_hp")),
            "relics": [str(item).strip() for item in list(combat_state.get("relics", []) or []) if str(item).strip()],
            "piles": {
                key: _int_or_none(value) or 0
                for key, value in dict(combat_state.get("piles", {}) or {}).items()
            },
            "available_actions": list(combat_state.get("available_actions", []) or []),
        }

        if preview.get("action_name") == "play_card" and isinstance(preview.get("card_index"), int):
            used_index = int(preview["card_index"])
            filtered_hand = []
            for card in next_state["hand"]:
                if card.get("index") == used_index:
                    continue
                filtered_hand.append(card)
            next_state["hand"] = filtered_hand
        next_state["playable_cards"] = [
            card
            for card in next_state["hand"]
            if can_play_card(card, next_state)
        ]
        return next_state

    def get_combat_action_preview(
        action_name: str = "play_card",
        card_index: int | None = None,
        target_index: int | None = None,
        request_state=None,
        **_kwargs,
    ) -> dict[str, Any]:
        state = _resolve_state(request_state)
        combat_state = _build_combat_view(state)
        if not combat_state:
            return {}

        normalized_action = str(action_name or "play_card").strip().lower()
        if normalized_action == "end_turn":
            return build_end_turn_preview(combat_state)
        if normalized_action != "play_card" or not isinstance(card_index, int):
            return {
                "phase": "COMBAT",
                "action_name": str(action_name or ""),
                "enabled": False,
                "reason": "当前不支持这种战斗动作预览请求。",
                "notes": ["当前支持的动作是：play_card、end_turn。"],
            }

        card = next(
            (
                item
                for item in list(combat_state.get("hand", []) or [])
                if isinstance(item, dict) and item.get("index") == card_index
            ),
            None,
        )
        if not isinstance(card, dict):
            return {
                "phase": "COMBAT",
                "action_name": "play_card",
                "enabled": False,
                "card_index": card_index,
                "reason": "当前可见手牌里没有这个 card_index。",
                "notes": ["仅基于当前可见信息的预估。"],
            }
        return build_play_card_preview(
            card,
            combat_state,
            preferred_target_index=target_index,
            include_alternatives=True,
        )

    def get_combat_turn_plan(
        request_state=None,
        max_steps: int = 3,
        seed_action: dict[str, Any] | None = None,
        **_kwargs,
    ) -> dict[str, Any]:
        state = _resolve_state(request_state)
        combat_state = _build_combat_view(state)
        if not combat_state:
            return {}

        step_limit = max(1, min(int(max_steps or 3), 5))
        working_state = combat_state
        steps: list[dict[str, Any]] = []
        confidence_values: list[float] = []
        notes = [
            "仅基于当前可见信息的回合计划。",
            "每打出一张牌后都应按新状态重新计算。",
            "不会模拟隐藏抽牌、弃牌、姿态、遗物或能力连锁。",
        ]
        matchup_profile = _build_matchup_profile(combat_state)
        notes.extend(list(matchup_profile.get("notes", []) or [])[:2])

        if isinstance(seed_action, dict) and len(steps) < step_limit:
            seed_name = str(seed_action.get("action_name", "play_card") or "play_card").strip().lower()
            if seed_name == "play_card" and isinstance(seed_action.get("card_index"), int):
                seed_preview = get_combat_action_preview(
                    action_name="play_card",
                    card_index=int(seed_action["card_index"]),
                    target_index=_int_or_none(seed_action.get("target_index")),
                    request_state=state,
                )
            elif seed_name == "end_turn":
                seed_preview = get_combat_action_preview(
                    action_name="end_turn",
                    request_state=state,
                )
            else:
                seed_preview = {}

            if isinstance(seed_preview, dict) and seed_preview.get("enabled"):
                seed_reason = str(seed_action.get("reason", "") or "").strip()
                if seed_reason:
                    seed_preview["reason"] = seed_reason
                steps.append(_build_plan_step(seed_preview))
                confidence_values.append(float(seed_preview.get("confidence", 0.0) or 0.0))
                working_state = _apply_action_preview(working_state, seed_preview)
                if seed_name == "end_turn":
                    return _build_turn_plan_payload(
                        combat_state,
                        working_state,
                        steps,
                        confidence_values,
                        notes,
                    )

        while len(steps) < step_limit:
            playable_cards = [
                card
                for card in list(working_state.get("playable_cards", []) or [])
                if can_play_card(card, working_state)
            ]
            previews = [build_play_card_preview(card, working_state) for card in playable_cards]
            previews = [preview for preview in previews if isinstance(preview, dict) and preview.get("enabled")]

            meaningful_previews = [
                preview
                for preview in previews
                if _preview_has_strategic_value(preview, working_state)
            ]
            if meaningful_previews:
                chosen_preview = sorted(
                    meaningful_previews,
                    key=lambda item: _preview_score(item, working_state),
                    reverse=True,
                )[0]
            elif previews:
                chosen_preview = sorted(
                    previews,
                    key=lambda item: _preview_score(item, working_state),
                    reverse=True,
                )[0]
            else:
                chosen_preview = build_end_turn_preview(working_state)
                if not chosen_preview.get("enabled"):
                    break

            steps.append(_build_plan_step(chosen_preview))
            confidence_values.append(float(chosen_preview.get("confidence", 0.0) or 0.0))
            working_state = _apply_action_preview(working_state, chosen_preview)
            if chosen_preview.get("action_name") == "end_turn":
                break

        return _build_turn_plan_payload(
            combat_state,
            working_state,
            steps,
            confidence_values,
            notes,
        )

    return {
        "can_play_card": can_play_card,
        "resolve_card_target": resolve_card_target,
        "build_play_card_preview": build_play_card_preview,
        "build_end_turn_preview": build_end_turn_preview,
        "get_combat_explanation_summary": get_combat_explanation_summary,
        "get_combat_action_preview": get_combat_action_preview,
        "get_combat_turn_plan": get_combat_turn_plan,
        "apply_action_preview": _apply_action_preview,
    }


__all__ = [
    "build_combat_runtime_exports",
]
