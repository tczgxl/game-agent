from __future__ import annotations

import copy
import hashlib
import json
from typing import Any


POWER_TRACK_KEYS = ("power_id", "id", "name", "amount", "is_debuff")
CARD_TRACK_KEYS = ("card_id", "name", "cost", "upgraded", "index", "zone")


def _trim_power(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"name": str(entry or "").strip()}
    return {
        key: entry.get(key)
        for key in POWER_TRACK_KEYS
        if entry.get(key) not in (None, "", [], {})
    }


def _trim_card(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"name": str(entry or "").strip()}
    return {
        key: entry.get(key)
        for key in CARD_TRACK_KEYS
        if entry.get(key) not in (None, "", [], {})
    }


def _trim_enemy(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {}
    intents = []
    for item in list(entry.get("intents", []) or []):
        if not isinstance(item, dict):
            continue
        intents.append(
            {
                key: item.get(key)
                for key in ("intent_type", "label", "damage", "total_damage", "hits")
                if item.get(key) not in (None, "", [], {})
            }
        )
    powers = [_trim_power(item) for item in list(entry.get("powers", []) or [])]
    result = {
        "index": entry.get("index"),
        "enemy_id": entry.get("enemy_id", entry.get("id")),
        "name": entry.get("name"),
        "current_hp": entry.get("current_hp", entry.get("hp")),
        "max_hp": entry.get("max_hp"),
        "block": entry.get("block"),
        "is_alive": entry.get("is_alive"),
        "is_hittable": entry.get("is_hittable"),
        "intent": entry.get("intent"),
        "intents": intents,
        "powers": powers,
    }
    return {key: value for key, value in result.items() if value not in (None, "", [], {})}


def build_public_combat_state(
    state: dict[str, Any],
    *,
    query_true_rl_combat_bundle,
) -> dict[str, Any]:
    bundle = query_true_rl_combat_bundle(request_state=copy.deepcopy(state))
    if not isinstance(bundle, dict) or not bundle or bundle.get("available") is False:
        return {}

    identity = dict(bundle.get("identity", {}) or {})
    player = dict(bundle.get("player", {}) or {})
    enemies = [_trim_enemy(item) for item in list(bundle.get("enemies", []) or []) if isinstance(item, dict)]
    hand_cards = [_trim_card(item) for item in list(bundle.get("hand_cards", []) or []) if isinstance(item, dict)]
    piles = dict(bundle.get("piles", {}) or {})
    action_candidates = [
        {
            key: candidate.get(key)
            for key in (
                "candidate_id",
                "action_name",
                "card_index",
                "card_id",
                "card_name",
                "target_index",
                "target_name",
                "enabled",
            )
            if candidate.get(key) not in (None, "", [], {})
        }
        for candidate in list(bundle.get("action_candidates", []) or [])
        if isinstance(candidate, dict)
    ]

    public_state = {
        "schema_version": bundle.get("schema_version"),
        "identity": {
            key: identity.get(key)
            for key in ("run_id", "floor", "turn", "character_id", "screen", "encounter_signature")
            if identity.get(key) not in (None, "", [], {})
        },
        "player": {
            key: player.get(key)
            for key in (
                "current_hp",
                "max_hp",
                "block",
                "energy",
                "max_energy",
                "powers",
                "relics",
                "potions",
            )
            if player.get(key) not in (None, "", [], {})
        },
        "enemies": enemies,
        "hand_cards": hand_cards,
        "piles": {
            key: piles.get(key)
            for key in (
                "draw_count",
                "discard_count",
                "exhaust_count",
                "draw_cards",
                "discard_cards",
                "exhaust_cards",
                "source",
                "exact",
            )
            if piles.get(key) not in (None, "", [], {})
        },
        "action_candidates": action_candidates,
        "readiness": dict(bundle.get("readiness", {}) or {}),
    }
    return public_state


def hash_public_combat_state(
    state: dict[str, Any],
    *,
    query_true_rl_combat_bundle,
) -> dict[str, Any]:
    public_state = build_public_combat_state(
        state,
        query_true_rl_combat_bundle=query_true_rl_combat_bundle,
    )
    canonical = json.dumps(public_state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "hash": hashlib.sha1(canonical.encode("utf-8")).hexdigest(),
        "canonical_json": canonical,
        "public_state": public_state,
    }
