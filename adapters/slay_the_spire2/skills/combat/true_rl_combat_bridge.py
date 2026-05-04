from __future__ import annotations

from typing import Any

from card_catalog import coerce_runtime_card
from deck_ops import build_runtime_deck

STATE_TRUE_RL_HINT_KEY = "_ow_true_rl_capture"


def _coerce_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return default


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _coerce_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        "_",
        "-",
        "/",
        "\\",
        ":",
        ",",
        ".",
        "!",
        "?",
        "+",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "'",
        '"',
    ):
        text = text.replace(token, "")
    return text


def _unwrap_state(payload: dict[str, Any]) -> dict[str, Any]:
    if isinstance(payload.get("state"), dict):
        return payload["state"]
    return payload


def _normalize_intent_family(enemy: dict[str, Any]) -> str:
    if not isinstance(enemy, dict):
        return "unknown"

    intents = list(enemy.get("intents", []) or [])
    if intents and isinstance(intents[0], dict):
        normalized = _normalize_text(intents[0].get("intent_type", intents[0].get("label", "")))
        hits = _int_or_none(intents[0].get("hits")) or 0
        if "multi" in normalized or hits > 1:
            return "multi_attack"
        if "attack" in normalized:
            return "attack"
        if "defend" in normalized or "block" in normalized:
            return "defend"
        if "buff" in normalized:
            return "buff"
        if "debuff" in normalized:
            return "debuff"

    normalized = _normalize_text(enemy.get("intent", enemy.get("move_id", "")))
    if any(token in normalized for token in ("multiattack", "attackx", "attacktimes")):
        return "multi_attack"
    if "attack" in normalized or "lash" in normalized or "strike" in normalized or "smash" in normalized:
        return "attack"
    if "defend" in normalized or "guard" in normalized or "block" in normalized:
        return "defend"
    if "buff" in normalized:
        return "buff"
    if "debuff" in normalized or "weak" in normalized or "vulnerable" in normalized or "poison" in normalized:
        return "debuff"
    return "unknown"


def _serialize_power(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"power_id": str(entry or "").strip(), "name": str(entry or "").strip(), "amount": 0.0}
    return {
        "power_id": str(entry.get("power_id", entry.get("id", entry.get("name", ""))) or "").strip(),
        "name": str(entry.get("name", entry.get("power_id", entry.get("id", ""))) or "").strip(),
        "amount": _coerce_float(entry.get("amount", entry.get("stack", entry.get("value", 0.0))), default=0.0),
        "is_debuff": bool(entry.get("is_debuff", False)),
    }


def _serialize_runtime_card(raw_card: Any, *, fallback_index: int | None = None, zone: str = "") -> dict[str, Any]:
    runtime_card = coerce_runtime_card(raw_card if isinstance(raw_card, dict) else {})
    raw = raw_card if isinstance(raw_card, dict) else {}
    return {
        "index": _int_or_none(raw.get("index")) if isinstance(raw.get("index"), int) else fallback_index,
        "zone": zone,
        "card_id": str(runtime_card.card_id or raw.get("card_id", raw.get("id", "")) or "").strip(),
        "name": str(runtime_card.name or raw.get("name", "") or "").strip(),
        "card_type": str(runtime_card.card_type or raw.get("card_type", raw.get("type", "")) or "").strip(),
        "target_type": str(runtime_card.target_type or raw.get("target_type", raw.get("target", "")) or "").strip(),
        "rarity": str(runtime_card.rarity or raw.get("rarity", "") or "").strip(),
        "cost": runtime_card.cost if runtime_card.cost is not None else _int_or_none(raw.get("energy_cost", raw.get("cost"))),
        "upgraded": bool(runtime_card.upgraded or raw.get("upgraded", False)),
        "base_damage": runtime_card.base_damage if runtime_card.base_damage is not None else _int_or_none(raw.get("base_damage", raw.get("damage"))),
        "base_block": runtime_card.base_block if runtime_card.base_block is not None else _int_or_none(raw.get("base_block", raw.get("block"))),
        "playable": bool(raw.get("playable", False)),
        "requires_target": bool(raw.get("requires_target", False)),
        "valid_target_indices": [
            value for value in list(raw.get("valid_target_indices", []) or []) if isinstance(value, int)
        ],
        "keywords": list(runtime_card.keywords),
        "tags": list(runtime_card.tags),
    }


def _serialize_enemy(enemy: dict[str, Any]) -> dict[str, Any]:
    intents = list(enemy.get("intents", []) or [])
    first_intent = intents[0] if intents and isinstance(intents[0], dict) else {}
    return {
        "index": _int_or_none(enemy.get("index")),
        "enemy_id": str(enemy.get("enemy_id", enemy.get("id", "")) or "").strip(),
        "name": str(enemy.get("name", "") or "").strip(),
        "current_hp": _int_or_none(enemy.get("current_hp", enemy.get("hp"))),
        "max_hp": _int_or_none(enemy.get("max_hp")),
        "block": _int_or_none(enemy.get("block")),
        "is_alive": bool(enemy.get("is_alive", True)),
        "is_hittable": bool(enemy.get("is_hittable", True)),
        "intent_family": _normalize_intent_family(enemy),
        "intent_label": str(first_intent.get("label", enemy.get("intent", "")) or "").strip(),
        "intent_damage": _coerce_float(first_intent.get("damage", first_intent.get("total_damage", 0.0)), default=0.0),
        "intent_hits": _int_or_none(first_intent.get("hits")) or 1,
        "powers": [_serialize_power(item) for item in list(enemy.get("powers", []) or [])],
    }


def _serialize_relic(entry: Any, index: int) -> dict[str, Any]:
    if isinstance(entry, dict):
        relic_id = str(entry.get("relic_id", entry.get("id", entry.get("name", ""))) or "").strip()
        name = str(entry.get("name", entry.get("relic_id", entry.get("id", ""))) or "").strip()
    else:
        relic_id = str(entry or "").strip()
        name = relic_id
    return {
        "index": index,
        "relic_id": relic_id,
        "name": name,
    }


def _serialize_potion(entry: Any, index: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {
            "slot": index,
            "potion_id": str(entry or "").strip(),
            "name": str(entry or "").strip(),
            "can_use": False,
            "requires_target": False,
            "target_type": "",
        }
    slot = _int_or_none(entry.get("slot"))
    return {
        "slot": slot if isinstance(slot, int) else index,
        "potion_id": str(entry.get("potion_id", entry.get("id", entry.get("name", ""))) or "").strip(),
        "name": str(entry.get("name", entry.get("potion_id", entry.get("id", ""))) or "").strip(),
        "can_use": bool(entry.get("can_use", True)),
        "requires_target": bool(entry.get("requires_target", False)),
        "target_type": str(entry.get("target_type", entry.get("target", "")) or "").strip(),
    }


def _serialize_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    preview = dict(candidate.get("preview", {}) or {})
    features = dict(candidate.get("features", {}) or {})
    return {
        "candidate_id": str(candidate.get("candidate_id", "") or "").strip(),
        "candidate_index": _int_or_none(candidate.get("candidate_index")),
        "enabled": bool(candidate.get("enabled", True)),
        "action_name": str(candidate.get("action_name", "") or "").strip(),
        "card_index": _int_or_none(candidate.get("card_index")),
        "card_id": str(candidate.get("card_id", "") or "").strip(),
        "card_name": str(candidate.get("card_name", candidate.get("label", "")) or "").strip(),
        "target_index": _int_or_none(candidate.get("target_index")),
        "target_name": str(candidate.get("target_name", "") or "").strip(),
        "label": str(candidate.get("label", "") or "").strip(),
        "reason": str(candidate.get("reason", preview.get("reason", "")) or "").strip(),
        "preview": {
            "headline": str(preview.get("headline", "") or "").strip(),
            "projected_damage": _coerce_float(preview.get("projected_damage", 0.0), default=0.0),
            "projected_block_delta": _coerce_float(preview.get("projected_block_delta", 0.0), default=0.0),
            "projected_unblocked_after": _coerce_float(preview.get("projected_unblocked_after", 0.0), default=0.0),
        },
        "features": {str(key): _coerce_float(value, default=0.0) for key, value in features.items()},
    }


def _extract_pile_cards(state: dict[str, Any], pile_name: str) -> list[dict[str, Any]]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    raw_value = run.get(f"{pile_name}_pile")
    if not isinstance(raw_value, list):
        raw_value = combat.get(f"{pile_name}_pile")
    if not isinstance(raw_value, list):
        return []
    return [
        _serialize_runtime_card(entry, fallback_index=index, zone=f"{pile_name}_pile")
        for index, entry in enumerate(raw_value)
    ]


def _extract_bundle_pile_cards(rl_bundle: dict[str, Any], pile_name: str) -> list[dict[str, Any]]:
    observation = rl_bundle.get("observation", {}) if isinstance(rl_bundle.get("observation"), dict) else {}
    piles = observation.get("piles", {}) if isinstance(observation.get("piles"), dict) else {}
    raw_cards = piles.get(f"{pile_name}_cards")
    if not isinstance(raw_cards, list):
        return []
    return [
        _serialize_runtime_card(entry, fallback_index=index, zone=f"{pile_name}_pile")
        for index, entry in enumerate(raw_cards)
        if isinstance(entry, dict)
    ]


def _extract_persisted_true_rl_snapshot(payload: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    root_snapshot = payload.get("true_rl_bundle")
    if isinstance(root_snapshot, dict):
        return root_snapshot

    state_snapshot = state.get(STATE_TRUE_RL_HINT_KEY)
    if isinstance(state_snapshot, dict):
        return state_snapshot
    return {}


def _extract_snapshot_pile_cards(snapshot: dict[str, Any], pile_name: str) -> list[dict[str, Any]]:
    piles = snapshot.get("piles", {}) if isinstance(snapshot.get("piles"), dict) else {}
    raw_cards = piles.get(f"{pile_name}_cards")
    if not isinstance(raw_cards, list):
        return []
    return [
        _serialize_runtime_card(entry, fallback_index=index, zone=f"{pile_name}_pile")
        for index, entry in enumerate(raw_cards)
        if isinstance(entry, dict)
    ]


def _extract_snapshot_pile_value(snapshot: dict[str, Any], key: str) -> Any:
    piles = snapshot.get("piles", {}) if isinstance(snapshot.get("piles"), dict) else {}
    return piles.get(key)


def _readiness_report(
    *,
    player: dict[str, Any],
    enemies: list[dict[str, Any]],
    hand_cards: list[dict[str, Any]],
    deck_cards: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    draw_pile_cards: list[dict[str, Any]],
    discard_pile_cards: list[dict[str, Any]],
    exhaust_pile_cards: list[dict[str, Any]],
    relics: list[dict[str, Any]],
    draw_pile_count: int | None = None,
    discard_pile_count: int | None = None,
    exhaust_pile_count: int | None = None,
    pile_tracking_exact: bool | None = None,
) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []

    if not player:
        issues.append("missing_player_state")
    if not enemies:
        issues.append("missing_enemy_state")
    if not hand_cards:
        issues.append("missing_hand_cards")
    if not deck_cards:
        issues.append("missing_full_deck_list")
    if not candidates:
        issues.append("missing_action_candidates")

    if (draw_pile_count or 0) > 0 and not draw_pile_cards:
        warnings.append("missing_draw_pile_identities")
    if (discard_pile_count or 0) > 0 and not discard_pile_cards:
        warnings.append("missing_discard_pile_identities")
    if (exhaust_pile_count or 0) > 0 and not exhaust_pile_cards:
        warnings.append("missing_exhaust_pile_identities")
    if not relics:
        warnings.append("missing_relic_state")
    if pile_tracking_exact is False:
        warnings.append("pile_tracking_not_exact")

    step_policy_ready = not issues
    lookahead_ready = step_policy_ready and not any(
        item in warnings
        for item in (
            "missing_draw_pile_identities",
            "missing_discard_pile_identities",
            "missing_exhaust_pile_identities",
            "pile_tracking_not_exact",
        )
    )

    training_stage = "blocked"
    if step_policy_ready:
        training_stage = "step_policy_ready"
    if lookahead_ready:
        training_stage = "lookahead_ready"

    return {
        "step_policy_ready": step_policy_ready,
        "lookahead_ready": lookahead_ready,
        "training_stage": training_stage,
        "blocking_issues": issues,
        "warnings": warnings,
    }


def build_true_rl_combat_bundle(
    payload: dict[str, Any],
    *,
    rl_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = _unwrap_state(payload if isinstance(payload, dict) else {})
    if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
        return {}

    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    rl_payload = rl_bundle if isinstance(rl_bundle, dict) else {}
    observation = rl_payload.get("observation", {}) if isinstance(rl_payload.get("observation"), dict) else {}
    scalars = observation.get("scalars", {}) if isinstance(observation.get("scalars"), dict) else {}
    scene_state = rl_payload.get("scene_state", {}) if isinstance(rl_payload.get("scene_state"), dict) else {}
    deck_state = rl_payload.get("deck_state", {}) if isinstance(rl_payload.get("deck_state"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    persisted_snapshot = _extract_persisted_true_rl_snapshot(payload if isinstance(payload, dict) else {}, state)

    runtime_deck = build_runtime_deck(state)
    deck_cards = [
        _serialize_runtime_card(
            {
                "index": index,
                "card_id": card.card_id,
                "name": card.name,
                "card_type": card.card_type,
                "target_type": card.target_type,
                "rarity": card.rarity,
                "energy_cost": card.cost,
                "base_damage": card.base_damage,
                "base_block": card.base_block,
                "upgraded": card.upgraded,
            },
            fallback_index=index,
            zone="deck",
        )
        for index, card in enumerate(list(runtime_deck.cards or []))
    ]

    hand_cards = [
        _serialize_runtime_card(entry, fallback_index=index, zone="hand")
        for index, entry in enumerate(list(combat.get("hand", []) or []))
        if isinstance(entry, dict)
    ]
    enemies = [
        _serialize_enemy(entry)
        for entry in list(combat.get("enemies", []) or [])
        if isinstance(entry, dict) and bool(entry.get("is_alive", True))
    ]
    relics = [
        _serialize_relic(entry, index)
        for index, entry in enumerate(list(run.get("relics", []) or []))
    ]
    potions = [
        _serialize_potion(entry, index)
        for index, entry in enumerate(list(run.get("potions", []) or []))
    ]

    draw_pile_cards = _extract_pile_cards(state, "draw")
    discard_pile_cards = _extract_pile_cards(state, "discard")
    exhaust_pile_cards = _extract_pile_cards(state, "exhaust")
    if not draw_pile_cards:
        draw_pile_cards = _extract_bundle_pile_cards(rl_payload, "draw")
    if not draw_pile_cards:
        draw_pile_cards = _extract_snapshot_pile_cards(persisted_snapshot, "draw")
    if not discard_pile_cards:
        discard_pile_cards = _extract_bundle_pile_cards(rl_payload, "discard")
    if not discard_pile_cards:
        discard_pile_cards = _extract_snapshot_pile_cards(persisted_snapshot, "discard")
    if not exhaust_pile_cards:
        exhaust_pile_cards = _extract_bundle_pile_cards(rl_payload, "exhaust")
    if not exhaust_pile_cards:
        exhaust_pile_cards = _extract_snapshot_pile_cards(persisted_snapshot, "exhaust")
    candidates = [
        _serialize_candidate(entry)
        for entry in list(rl_payload.get("candidates", []) or [])
        if isinstance(entry, dict)
    ]
    pile_observation = observation.get("piles", {}) if isinstance(observation.get("piles"), dict) else {}
    draw_pile_count = _coerce_int(run.get("draw_pile_count"))
    if draw_pile_count is None:
        draw_pile_count = _coerce_int(scalars.get("draw_pile_count"))
    if draw_pile_count is None:
        draw_pile_count = _coerce_int(_extract_snapshot_pile_value(persisted_snapshot, "draw_count"))
    discard_pile_count = _coerce_int(run.get("discard_pile_count"))
    if discard_pile_count is None:
        discard_pile_count = _coerce_int(scalars.get("discard_pile_count"))
    if discard_pile_count is None:
        discard_pile_count = _coerce_int(_extract_snapshot_pile_value(persisted_snapshot, "discard_count"))
    exhaust_pile_count = _coerce_int(run.get("exhaust_pile_count"))
    if exhaust_pile_count is None:
        exhaust_pile_count = _coerce_int(scalars.get("exhaust_pile_count"))
    if exhaust_pile_count is None:
        exhaust_pile_count = _coerce_int(_extract_snapshot_pile_value(persisted_snapshot, "exhaust_count"))
    if not pile_observation and isinstance(persisted_snapshot.get("piles"), dict):
        pile_observation = dict(persisted_snapshot.get("piles", {}) or {})

    readiness = _readiness_report(
        player=player,
        enemies=enemies,
        hand_cards=hand_cards,
        deck_cards=deck_cards,
        candidates=candidates,
        draw_pile_cards=draw_pile_cards,
        discard_pile_cards=discard_pile_cards,
        exhaust_pile_cards=exhaust_pile_cards,
        relics=relics,
        draw_pile_count=draw_pile_count,
        discard_pile_count=discard_pile_count,
        exhaust_pile_count=exhaust_pile_count,
        pile_tracking_exact=bool(pile_observation.get("exact")) if "exact" in pile_observation else None,
    )

    return {
        "schema_version": "true_rl_combat_v1",
        "phase": "COMBAT",
        "identity": {
            "run_id": str(state.get("run_id", "") or "").strip(),
            "floor": _int_or_none(run.get("floor", state.get("floor"))),
            "turn": _int_or_none(state.get("turn")),
            "character_id": str(run.get("character_id", "") or "").strip(),
            "screen": str(state.get("screen", "COMBAT") or "COMBAT").upper(),
            "encounter_signature": (
                str(scene_state.get("summary", {}).get("encounter_signature", ""))
                if isinstance(scene_state.get("summary"), dict)
                else str((persisted_snapshot.get("identity", {}) if isinstance(persisted_snapshot.get("identity"), dict) else {}).get("encounter_signature", "") or "")
            ),
        },
        "player": {
            "current_hp": _int_or_none(player.get("current_hp", run.get("current_hp"))),
            "max_hp": _int_or_none(player.get("max_hp", run.get("max_hp"))),
            "block": _int_or_none(player.get("block")),
            "energy": _int_or_none(player.get("energy")),
            "max_energy": _int_or_none(run.get("max_energy")),
            "powers": [_serialize_power(entry) for entry in list(player.get("powers", []) or [])],
        },
        "enemies": enemies,
        "hand_cards": hand_cards,
        "deck_cards": deck_cards,
        "piles": {
            "draw_count": draw_pile_count,
            "discard_count": discard_pile_count,
            "exhaust_count": exhaust_pile_count,
            "draw_cards": draw_pile_cards,
            "discard_cards": discard_pile_cards,
            "exhaust_cards": exhaust_pile_cards,
            "source": str(pile_observation.get("source", "") or ""),
            "exact": bool(pile_observation.get("exact", False)),
            "cold_start": bool(pile_observation.get("cold_start", False)),
            "history_depth": _int_or_none(pile_observation.get("history_depth")) if isinstance(pile_observation.get("history_depth"), int) else None,
            "notes": list(pile_observation.get("notes", []) or []),
        },
        "relics": relics,
        "potions": potions,
        "action_candidates": candidates,
        "candidate_feature_names": list(rl_payload.get("candidate_feature_names", []) or []),
        "observation_feature_names": list(observation.get("observation_feature_names", []) or []),
        "observation_scalars": {str(key): _coerce_float(value, default=0.0) for key, value in dict(scalars or {}).items()},
        "scene_state": scene_state,
        "deck_state": deck_state,
        "readiness": readiness,
    }


__all__ = [
    "build_true_rl_combat_bundle",
]
