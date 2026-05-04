from __future__ import annotations

import re
from typing import Any


COMBAT_STATE_TYPES = {"monster", "elite", "boss", "combat_pending"}
CARD_SELECTION_STATE_TYPES = {"card_select", "hand_select"}
TREASURE_STATE_TYPES = {"treasure", "relic_select"}

ACTION_NAMES_REQUIRING_INDEX = {
    "play_card",
    "choose_map_node",
    "claim_reward",
    "choose_reward_card",
    "choose_rest_option",
    "buy_card",
    "buy_relic",
    "buy_potion",
    "choose_event_option",
    "select_deck_card",
    "choose_treasure_relic",
    "use_potion",
    "select_character",
    "set_ascension",
}

ACTION_NAMES_WITHOUT_INDEX = {
    "end_turn",
    "proceed",
    "skip_reward_cards",
    "confirm_selection",
    "cancel_selection",
    "remove_card_at_shop",
    "wait",
}


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return bool(value)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _text_or(*values: Any, default: str = "") -> str:
    for value in values:
        text = _text(value)
        if text:
            return text
    return default


def _lower(value: Any) -> str:
    return _text(value).lower()


def _normalized_token(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", _lower(value))


def _coalesce_index(*values: Any) -> int | None:
    for value in values:
        if isinstance(value, int):
            return value
    return None


def _unique_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _text(value)
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _upstream_state_type(payload: dict[str, Any]) -> str:
    return _lower(payload.get("state_type"))


def _game_over_screen(payload: dict[str, Any]) -> str:
    outcome = _lower(payload.get("run_outcome"))
    if outcome in {"victory", "win"}:
        return "VICTORY"
    if outcome in {"defeat", "loss", "death"}:
        return "DEFEAT"
    return "GAME_OVER"


def screen_from_upstream_state(payload: dict[str, Any]) -> str:
    state_type = _upstream_state_type(payload)
    if state_type == "map":
        return "MAP"
    if state_type in COMBAT_STATE_TYPES:
        return "COMBAT"
    if state_type in {"card_reward", "combat_rewards", "rewards"}:
        return "REWARD"
    if state_type in CARD_SELECTION_STATE_TYPES:
        return "CARD_SELECTION"
    if state_type == "shop":
        return "SHOP"
    if state_type == "rest_site":
        return "REST"
    if state_type == "event":
        return "EVENT"
    if state_type in TREASURE_STATE_TYPES:
        return "CHEST"
    if state_type == "menu":
        return "MENU"
    if state_type == "game_over":
        return _game_over_screen(payload)
    return str(state_type or "UNKNOWN").upper()


def _enemy_target_lookup(payload: dict[str, Any]) -> dict[int, int]:
    battle = _as_dict(payload.get("battle"))
    enemies = _as_list(battle.get("enemies"))
    lookup: dict[int, int] = {}
    for fallback_index, raw_enemy in enumerate(enemies):
        enemy = _as_dict(raw_enemy)
        enemy_index = _coalesce_index(enemy.get("index"), fallback_index)
        for key in ("target_id", "combat_id"):
            target_id = _int_or_none(enemy.get(key))
            if target_id is not None and enemy_index is not None:
                lookup[target_id] = enemy_index
    return lookup


def _target_id_to_index(payload: dict[str, Any], target_id: Any) -> int | None:
    resolved_target = _int_or_none(target_id)
    if resolved_target is None:
        return None
    return _enemy_target_lookup(payload).get(resolved_target)


def _target_index_to_id(payload: dict[str, Any], target_index: Any) -> int | None:
    resolved_index = _int_or_none(target_index)
    if resolved_index is None:
        return None
    battle = _as_dict(payload.get("battle"))
    enemies = _as_list(battle.get("enemies"))
    for fallback_index, raw_enemy in enumerate(enemies):
        enemy = _as_dict(raw_enemy)
        enemy_index = _coalesce_index(enemy.get("index"), fallback_index)
        if enemy_index != resolved_index:
            continue
        for key in ("target_id", "combat_id"):
            target_id = _int_or_none(enemy.get(key))
            if target_id is not None:
                return target_id
    return None


def _map_power(entry: Any) -> dict[str, Any]:
    raw = _as_dict(entry)
    return {
        "id": _text_or(raw.get("id"), raw.get("power_id"), raw.get("name")),
        "amount": _int_or_none(raw.get("amount")),
        "name": _text_or(raw.get("name"), raw.get("id"), raw.get("power_id")),
    }


def _map_card(entry: Any, *, target_lookup: dict[int, int] | None = None) -> dict[str, Any]:
    raw = _as_dict(entry)
    valid_target_indices: list[int] = []
    if isinstance(target_lookup, dict):
        for target_id in _as_list(raw.get("valid_target_ids")):
            target_index = target_lookup.get(target_id) if isinstance(target_id, int) else None
            if isinstance(target_index, int):
                valid_target_indices.append(target_index)

    upgraded = raw.get("upgraded")
    if upgraded is None:
        upgraded = raw.get("is_upgraded")
    if upgraded is None:
        upgrades = raw.get("upgrades")
        upgraded = bool(upgrades) if upgrades is not None else False

    mapped = {
        "index": _coalesce_index(raw.get("index"), raw.get("option_index"), raw.get("hand_index"), raw.get("card_index")),
        "card_id": _text_or(raw.get("card_id"), raw.get("id"), raw.get("name")),
        "id": _text_or(raw.get("id"), raw.get("card_id"), raw.get("name")),
        "name": _text_or(raw.get("name"), raw.get("card_name"), raw.get("id"), raw.get("card_id")),
        "label": _text_or(raw.get("label"), raw.get("name"), raw.get("card_name"), raw.get("id")),
        "energy_cost": _coalesce_index(raw.get("energy_cost"), raw.get("cost"), raw.get("star_cost")),
        "cost": _coalesce_index(raw.get("cost"), raw.get("energy_cost"), raw.get("star_cost")),
        "card_type": _text_or(raw.get("card_type"), raw.get("type")),
        "type": _text_or(raw.get("type"), raw.get("card_type")),
        "target_type": _text_or(raw.get("target_type"), raw.get("target")),
        "rarity": _text_or(raw.get("rarity")),
        "description": _text_or(raw.get("description"), raw.get("effect")),
        "base_damage": _int_or_none(raw.get("base_damage")),
        "base_block": _int_or_none(raw.get("base_block")),
        "upgraded": _bool(upgraded),
        "is_upgraded": _bool(upgraded),
        "playable": _bool(raw.get("playable", raw.get("can_play")), default=False),
        "can_play": _bool(raw.get("can_play", raw.get("playable")), default=False),
        "requires_target": _bool(raw.get("requires_target"), default=False),
        "valid_target_indices": valid_target_indices,
        "valid_target_ids": [item for item in _as_list(raw.get("valid_target_ids")) if isinstance(item, int)],
        "keywords": [str(item) for item in _as_list(raw.get("keywords")) if _text(item)],
    }
    return mapped


def _map_pile_cards(values: Any) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for index, entry in enumerate(_as_list(values)):
        if isinstance(entry, dict):
            cards.append(_map_card(entry))
            continue
        name = _text(entry)
        if not name:
            continue
        cards.append(
            {
                "index": index,
                "card_id": name,
                "id": name,
                "name": name,
                "label": name,
            }
        )
    return cards


def _first_non_empty_list(*values: Any) -> list[Any]:
    for value in values:
        items = _as_list(value)
        if items:
            return items
    return []


def _menu_character_options(payload: dict[str, Any]) -> list[dict[str, Any]]:
    menu = _as_dict(payload.get("menu"))
    options: list[dict[str, Any]] = []
    selected_character_id = _text(menu.get("selected_character"))
    for fallback_index, raw_option in enumerate(_as_list(menu.get("available_characters"))):
        option = _as_dict(raw_option)
        option_index = _coalesce_index(option.get("index"), fallback_index)
        character_id = _text_or(option.get("character_id"), option.get("id"))
        option_name = _text_or(option.get("name"), option.get("label"), character_id, default=f"character_{fallback_index}")
        options.append(
            {
                "index": option_index,
                "character_id": character_id,
                "id": character_id,
                "name": option_name,
                "label": option_name,
                "is_locked": _bool(option.get("is_locked"), default=False),
                "is_random": _bool(option.get("is_random"), default=False),
                "is_selected": _bool(option.get("is_selected"), default=bool(character_id and character_id == selected_character_id)),
                "is_enabled": _bool(option.get("is_enabled"), default=not _bool(option.get("is_locked"), default=False)),
            }
        )
    return options


def _menu_character_option_by_id(payload: dict[str, Any], character_id: Any) -> dict[str, Any]:
    resolved = _text(character_id)
    if not resolved:
        return {}
    for option in _menu_character_options(payload):
        if _text(option.get("character_id")) == resolved or _text(option.get("id")) == resolved:
            return option
    return {}


def _menu_character_option_by_index(payload: dict[str, Any], option_index: Any) -> dict[str, Any]:
    resolved = _int_or_none(option_index)
    if resolved is None:
        return {}
    for option in _menu_character_options(payload):
        if _int_or_none(option.get("index")) == resolved:
            return option
    return {}


def _map_menu_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_menu = _as_dict(payload.get("menu"))
    characters = _menu_character_options(payload)
    selected_character = _text_or(raw_menu.get("selected_character"))
    selected_option = _menu_character_option_by_id(payload, selected_character)
    max_ascension = _coalesce_index(raw_menu.get("max_ascension"), 0)
    ascension_options = [
        {
            "index": value,
            "label": f"Ascension {value}",
            "ascension": value,
            "is_selected": value == _coalesce_index(raw_menu.get("ascension")),
            "is_enabled": True,
        }
        for value in range(max(0, max_ascension) + 1)
    ]
    return {
        "is_main_menu_visible": _bool(raw_menu.get("is_main_menu_visible"), default=False),
        "has_run_save": _bool(raw_menu.get("has_run_save"), default=False),
        "can_open_singleplayer": _bool(raw_menu.get("can_open_singleplayer"), default=False),
        "singleplayer_submenu_visible": _bool(raw_menu.get("singleplayer_submenu_visible"), default=False),
        "character_select_visible": _bool(raw_menu.get("character_select_visible"), default=bool(characters)),
        "selected_character": selected_character,
        "selected_character_name": _text_or(selected_option.get("name"), selected_option.get("label")),
        "selected_character_index": _int_or_none(selected_option.get("index")),
        "ascension": _coalesce_index(raw_menu.get("ascension"), 0),
        "max_ascension": max_ascension,
        "can_start": _bool(raw_menu.get("can_start"), default=False),
        "available_actions": [item for item in _as_list(raw_menu.get("available_actions")) if _text(item)],
        "available_characters": characters,
        "ascension_options": ascension_options,
    }


def _map_character_select_from_menu(payload: dict[str, Any]) -> dict[str, Any]:
    menu = _map_menu_state(payload)
    characters = list(menu.get("available_characters") or [])
    return {
        "prompt": "Select Character",
        "selected_character_id": _text_or(menu.get("selected_character")),
        "selected_character_name": _text_or(menu.get("selected_character_name")),
        "selected_index": _int_or_none(menu.get("selected_character_index")),
        "characters": characters,
        "available_characters": characters,
    }


def _intent_text_blobs(intent: dict[str, Any]) -> list[str]:
    return [
        text
        for text in (
            _text(intent.get("label")),
            _text(intent.get("description")),
            _text(intent.get("title")),
            _text(intent.get("type")),
            _text(intent.get("intent_type")),
        )
        if text
    ]


def _intent_looks_like_attack(intent: dict[str, Any], texts: list[str]) -> bool:
    normalized_type = _normalized_token(intent.get("intent_type") or intent.get("type"))
    if "attack" in normalized_type:
        return True

    combined = " ".join(texts).lower()
    if "damage" in combined or "deal" in combined or "attack" in combined:
        return True
    return False


def _match_multihit_text(text: str) -> re.Match[str] | None:
    return re.search("(\\d+)\\s*[xX*" + "\u00d7" + "]\\s*(\\d+)", text)


def _infer_intent_hits(intent: dict[str, Any], texts: list[str]) -> int:
    explicit_hits = _coalesce_index(
        intent.get("hits"),
        intent.get("repeats"),
        intent.get("times"),
        intent.get("repeat_count"),
    )
    if isinstance(explicit_hits, int) and explicit_hits > 0:
        return explicit_hits

    for text in texts:
        match = _match_multihit_text(text)
        if match:
            return max(1, int(match.group(2)))

    lowered = " ".join(texts).lower()
    if "three times" in lowered:
        return 3
    if "twice" in lowered:
        return 2
    if "once" in lowered:
        return 1

    for pattern in (
        r"\b(\d+)\s*(?:times|time|hits)\b",
        r"(?:times|time|hits)\s*(\d+)\b",
    ):
        match = re.search(pattern, lowered)
        if match:
            return max(1, int(match.group(1)))
    return 1


def _infer_intent_damage(intent: dict[str, Any], texts: list[str], hits: int) -> tuple[int | None, int | None]:
    explicit_damage = _int_or_none(intent.get("damage"))
    explicit_total_damage = _int_or_none(intent.get("total_damage"))
    if explicit_damage is not None and explicit_total_damage is not None:
        return explicit_damage, explicit_total_damage
    if explicit_damage is not None:
        return explicit_damage, explicit_damage * max(1, hits)
    if explicit_total_damage is not None:
        if hits > 0 and explicit_total_damage % hits == 0:
            return explicit_total_damage // hits, explicit_total_damage
        return explicit_total_damage, explicit_total_damage

    for text in texts:
        match = _match_multihit_text(text)
        if match:
            damage = int(match.group(1))
            parsed_hits = max(1, int(match.group(2)))
            return damage, damage * parsed_hits

    if not _intent_looks_like_attack(intent, texts):
        return None, None

    for text in texts:
        match = re.search(r"\b(?:deal|attack(?:s|ing)?\s+for)\s*(\d+)\b", text, flags=re.IGNORECASE)
        if match:
            damage = int(match.group(1))
            return damage, damage * max(1, hits)

    for text in texts:
        match = re.search(r"\d+", text)
        if match:
            damage = int(match.group(0))
            return damage, damage * max(1, hits)
    return None, None


def _requires_target_from_target_type(value: Any) -> bool:
    normalized = _normalized_token(value)
    if not normalized:
        return False
    if normalized.startswith("all"):
        return False
    return normalized in {
        "enemy",
        "monster",
        "singleenemy",
        "singlemonster",
        "singlecreature",
        "creature",
    }


def _combat_card_target_metadata(payload: dict[str, Any], legal_actions: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    metadata: dict[int, dict[str, Any]] = {}
    for raw_action in legal_actions:
        action = _as_dict(raw_action)
        action_name = _lower(action.get("action") or action.get("type"))
        if action_name != "play_card":
            continue
        if action.get("is_enabled") is False or action.get("enabled") is False:
            continue
        card_index = _int_or_none(action.get("card_index"))
        if card_index is None:
            continue

        slot = metadata.setdefault(
            card_index,
            {
                "playable": True,
                "requires_target": False,
                "valid_target_indices": [],
            },
        )
        target_index = _target_id_to_index(payload, action.get("target_id"))
        if isinstance(target_index, int):
            slot["requires_target"] = True
            slot["valid_target_indices"].append(target_index)

    for entry in metadata.values():
        entry["valid_target_indices"] = sorted({item for item in entry["valid_target_indices"] if isinstance(item, int)})
    return metadata


def _map_enemy(entry: Any, *, fallback_index: int = 0) -> dict[str, Any]:
    raw = _as_dict(entry)
    intents: list[dict[str, Any]] = []
    for raw_intent in _as_list(raw.get("intents")):
        intent = _as_dict(raw_intent)
        texts = _intent_text_blobs(intent)
        hits = _infer_intent_hits(intent, texts)
        damage, total_damage = _infer_intent_damage(intent, texts, hits)
        mapped_intent = {
            "intent_type": _text_or(intent.get("intent_type"), intent.get("type"), default="unknown"),
            "label": _text_or(intent.get("label"), intent.get("title"), intent.get("description"), intent.get("type")),
            "description": _text_or(intent.get("description"), intent.get("label"), intent.get("title"), intent.get("type")),
            "damage": damage,
            "total_damage": total_damage,
            "hits": hits,
        }
        intents.append(mapped_intent)

    powers = [_map_power(item) for item in _as_list(raw.get("powers") or raw.get("status")) if isinstance(item, dict)]
    first_intent = intents[0] if intents else {}
    return {
        "index": _coalesce_index(raw.get("index"), fallback_index),
        "enemy_id": _text_or(raw.get("enemy_id"), raw.get("entity_id"), raw.get("id"), raw.get("monster_id"), raw.get("name")),
        "entity_id": _text_or(raw.get("entity_id"), raw.get("enemy_id"), raw.get("id"), raw.get("monster_id"), raw.get("name")),
        "target_id": _coalesce_index(raw.get("target_id"), raw.get("combat_id")),
        "combat_id": _coalesce_index(raw.get("combat_id"), raw.get("target_id")),
        "name": _text_or(raw.get("name"), raw.get("entity_id"), raw.get("enemy_id"), raw.get("id"), default=f"enemy_{fallback_index}"),
        "current_hp": _coalesce_index(raw.get("current_hp"), raw.get("hp")),
        "hp": _coalesce_index(raw.get("hp"), raw.get("current_hp")),
        "max_hp": _int_or_none(raw.get("max_hp")),
        "block": _int_or_none(raw.get("block")),
        "is_alive": _bool(raw.get("is_alive"), default=True),
        "is_hittable": _bool(raw.get("is_hittable"), default=True),
        "intends_to_attack": _bool(
            raw.get("intends_to_attack"),
            default=any(isinstance(intent.get("total_damage"), int) and int(intent["total_damage"]) > 0 for intent in intents),
        ),
        "next_move_id": _text_or(raw.get("next_move_id")),
        "powers": powers,
        "status": powers,
        "intents": intents,
        "intent": _text_or(first_intent.get("label"), first_intent.get("intent_type"), raw.get("intent")),
    }


def _map_map_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_map = _as_dict(payload.get("map"))
    node_lookup: dict[tuple[int, int], dict[str, Any]] = {}
    nodes: list[dict[str, Any]] = []
    for raw_node in _as_list(raw_map.get("nodes")):
        node = _as_dict(raw_node)
        children: list[dict[str, Any]] = []
        for child in _as_list(node.get("children")):
            if isinstance(child, dict):
                children.append({"col": _int_or_none(child.get("col")), "row": _int_or_none(child.get("row"))})
            elif isinstance(child, (list, tuple)) and len(child) >= 2:
                children.append({"col": _int_or_none(child[0]), "row": _int_or_none(child[1])})
        mapped_node = {
            "col": _int_or_none(node.get("col")),
            "row": _int_or_none(node.get("row")),
            "type": _text_or(node.get("type"), node.get("point_type")),
            "node_type": _text_or(node.get("node_type"), node.get("type"), node.get("point_type")),
            "children": children,
        }
        node_key = (mapped_node["row"], mapped_node["col"])
        if isinstance(mapped_node["row"], int) and isinstance(mapped_node["col"], int):
            node_lookup[node_key] = mapped_node
        nodes.append(mapped_node)

    available_nodes: list[dict[str, Any]] = []
    for raw_option in _as_list(raw_map.get("next_options")):
        option = _as_dict(raw_option)
        row = _int_or_none(option.get("row"))
        col = _int_or_none(option.get("col"))
        merged = dict(node_lookup.get((row, col), {}))
        merged.update(
            {
                "index": _coalesce_index(option.get("index")),
                "row": row,
                "col": col,
                "type": _text_or(option.get("type"), option.get("point_type")),
                "node_type": _text_or(option.get("node_type"), option.get("type"), option.get("point_type")),
                "point_type": _text_or(option.get("point_type"), option.get("type")),
                "label": _text_or(option.get("label"), option.get("leads_to"), option.get("type"), option.get("point_type")),
            }
        )
        available_nodes.append(merged)

    boss = _as_dict(raw_map.get("boss"))
    return {
        "current_position": _as_dict(raw_map.get("current_position")),
        "visited": [item for item in _as_list(raw_map.get("visited"))],
        "available_nodes": available_nodes,
        "nodes": nodes,
        "boss": {"col": _int_or_none(boss.get("col")), "row": _int_or_none(boss.get("row"))},
    }


def _map_event_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_event = _as_dict(payload.get("event"))
    options: list[dict[str, Any]] = []
    for fallback_index, raw_option in enumerate(_as_list(raw_event.get("options"))):
        option = _as_dict(raw_option)
        title = _text_or(option.get("title"), option.get("label"), option.get("text"), default=f"option_{fallback_index}")
        description = _text_or(option.get("description"), option.get("text"), option.get("title"), option.get("label"))
        options.append(
            {
                "index": _coalesce_index(option.get("index"), fallback_index),
                "title": title,
                "label": title,
                "description": description,
                "is_locked": _bool(option.get("is_locked"), default=False),
                "is_chosen": _bool(option.get("is_chosen", option.get("was_chosen")), default=False),
                "is_proceed": _bool(option.get("is_proceed"), default=False),
                "text_key": _text_or(option.get("text_key")),
            }
        )
    return {
        "event_id": _text_or(raw_event.get("event_id")),
        "title": _text_or(raw_event.get("event_name"), raw_event.get("title"), raw_event.get("event_id"), default="Event"),
        "description": _text_or(raw_event.get("body"), raw_event.get("description")),
        "body": _text_or(raw_event.get("body"), raw_event.get("description")),
        "is_ancient": _bool(raw_event.get("is_ancient"), default=False),
        "in_dialogue": _bool(raw_event.get("in_dialogue"), default=False),
        "is_finished": _bool(raw_event.get("is_finished"), default=False),
        "options": options,
    }


def _map_overlay_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_overlay = _as_dict(payload.get("overlay"))
    buttons: list[dict[str, Any]] = []
    for fallback_index, raw_button in enumerate(_as_list(raw_overlay.get("buttons"))):
        button = _as_dict(raw_button)
        buttons.append(
            {
                "index": _coalesce_index(button.get("index"), fallback_index),
                "name": _text_or(button.get("name")),
                "text": _text_or(button.get("text"), button.get("name"), default=f"button_{fallback_index}"),
                "is_enabled": _bool(button.get("is_enabled"), default=True),
                "is_visible": _bool(button.get("is_visible"), default=True),
                "is_confirm": _bool(button.get("is_confirm"), default=False),
                "is_cancel": _bool(button.get("is_cancel"), default=False),
            }
        )

    actions: list[dict[str, Any]] = []
    for raw_action in _as_list(raw_overlay.get("available_actions")):
        action = _as_dict(raw_action)
        actions.append(
            {
                "action": _text_or(action.get("action"), default="overlay_press"),
                "index": _int_or_none(action.get("index")),
                "name": _text_or(action.get("name")),
                "text": _text_or(action.get("text"), action.get("name")),
                "is_confirm": _bool(action.get("is_confirm"), default=False),
                "is_cancel": _bool(action.get("is_cancel"), default=False),
            }
        )

    return {
        "screen_type": _text_or(raw_overlay.get("screen_type")),
        "kind": _text_or(raw_overlay.get("kind"), default="generic_overlay"),
        "terminal": _bool(raw_overlay.get("terminal"), default=False),
        "message": _text_or(raw_overlay.get("message")),
        "primary_text": _text_or(raw_overlay.get("primary_text")),
        "can_confirm": _bool(raw_overlay.get("can_confirm"), default=False),
        "can_cancel": _bool(raw_overlay.get("can_cancel"), default=False),
        "buttons": buttons,
        "available_actions": actions,
    }


def _map_rest_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_rest = _as_dict(payload.get("rest_site"))
    options: list[dict[str, Any]] = []
    for fallback_index, raw_option in enumerate(_as_list(raw_rest.get("options"))):
        option = _as_dict(raw_option)
        option_id = _text_or(option.get("option_id"), option.get("id"), option.get("name"), default=f"rest_{fallback_index}")
        title = _text_or(option.get("title"), option.get("name"), option.get("id"), default=option_id)
        options.append(
            {
                "index": _coalesce_index(option.get("index"), fallback_index),
                "option_id": option_id,
                "title": title,
                "name": title,
                "description": _text_or(option.get("description"), option.get("name"), option.get("id")),
                "is_enabled": _bool(option.get("is_enabled"), default=True),
            }
        )
    return {
        "options": options,
        "can_proceed": _bool(raw_rest.get("can_proceed"), default=False),
    }


def _map_shop_item(entry: dict[str, Any]) -> dict[str, Any]:
    category = _lower(entry.get("category"))
    mapped = {
        "index": _int_or_none(entry.get("index")),
        "category": category,
        "price": _coalesce_index(entry.get("price"), entry.get("cost")),
        "cost": _coalesce_index(entry.get("cost"), entry.get("price")),
        "available": _bool(entry.get("is_stocked"), default=True),
        "is_stocked": _bool(entry.get("is_stocked"), default=True),
        "can_afford": _bool(entry.get("can_afford"), default=True),
        "on_sale": _bool(entry.get("on_sale"), default=False),
        "name": _text_or(entry.get("name"), entry.get("card_name"), entry.get("relic_name"), entry.get("potion_name"), entry.get("id"), default=category),
        "id": _text_or(entry.get("id"), entry.get("card_id"), entry.get("relic_id"), entry.get("potion_id"), entry.get("name")),
        "description": _text_or(entry.get("description")),
        "rarity": _text_or(entry.get("rarity")),
    }
    if category == "card":
        mapped["card_id"] = _text_or(entry.get("card_id"), entry.get("id"), entry.get("name"))
    if category == "relic":
        mapped["relic_id"] = _text_or(entry.get("relic_id"), entry.get("id"), entry.get("name"))
    if category == "potion":
        mapped["potion_id"] = _text_or(entry.get("potion_id"), entry.get("id"), entry.get("name"))
    return mapped


def _map_shop_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_shop = _as_dict(payload.get("shop"))
    cards: list[dict[str, Any]] = []
    relics: list[dict[str, Any]] = []
    potions: list[dict[str, Any]] = []
    removal: dict[str, Any] = {}
    for raw_item in _as_list(raw_shop.get("items")):
        item = _map_shop_item(_as_dict(raw_item))
        category = _lower(item.get("category"))
        if category == "card":
            cards.append(item)
        elif category == "relic":
            relics.append(item)
        elif category == "potion":
            potions.append(item)
        elif category == "remove_card":
            removal = {
                "index": item.get("index"),
                "price": item.get("price"),
                "available": _bool(item.get("available"), default=False),
                "can_afford": _bool(item.get("can_afford"), default=False),
            }
    return {
        "is_open": _bool(raw_shop.get("is_open"), default=True),
        "can_proceed": _bool(raw_shop.get("can_proceed"), default=False),
        "cards": cards,
        "relics": relics,
        "potions": potions,
        "card_removal": removal,
    }


def _map_rewards_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_rewards = _as_dict(payload.get("rewards") or payload.get("combat_rewards"))
    rewards: list[dict[str, Any]] = []
    for fallback_index, raw_item in enumerate(_as_list(raw_rewards.get("items"))):
        item = _as_dict(raw_item)
        reward_type = _text_or(item.get("reward_type"), item.get("type"), default="unknown")
        label = _text_or(item.get("label"), item.get("description"), item.get("name"), item.get("id"), default=reward_type)
        rewards.append(
            {
                "index": _coalesce_index(item.get("index"), fallback_index),
                "reward_type": reward_type,
                "name": label,
                "label": label,
                "description": _text_or(item.get("description"), item.get("label"), item.get("reward_key"), default=label),
                "claimable": _bool(item.get("claimable"), default=True),
                "claim_block_reason": _text_or(item.get("claim_block_reason")),
                "reward_key": _text_or(item.get("reward_key")),
                "reward_source": _text_or(item.get("reward_source"), raw_rewards.get("reward_source")),
                "reward_id": _text_or(item.get("reward_id"), item.get("id")),
            }
        )
    return {
        "pending_card_choice": False,
        "can_proceed": _bool(raw_rewards.get("can_proceed"), default=False),
        "reward_source": _text_or(raw_rewards.get("reward_source")),
        "rewards": rewards,
        "alternatives": [],
    }


def _map_card_reward_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_reward = _as_dict(payload.get("card_reward"))
    cards = [_map_card(item) for item in _as_list(raw_reward.get("cards")) if isinstance(item, dict)]
    alternatives: list[dict[str, Any]] = []
    if _bool(raw_reward.get("can_skip"), default=False):
        alternatives.append({"label": "Skip", "action": "skip_reward_cards"})
    return {
        "pending_card_choice": True,
        "card_options": cards,
        "rewards": [],
        "alternatives": alternatives,
        "can_skip": _bool(raw_reward.get("can_skip"), default=False),
    }


def _selection_prompt(screen_type: str, is_combat_context: bool, payload: dict[str, Any]) -> str:
    if _text(payload.get("prompt")):
        return _text(payload.get("prompt"))
    if is_combat_context:
        return "Choose combat cards"
    if screen_type:
        return f"Choose cards ({screen_type})"
    return "Choose cards"


def _map_selection_state(payload: dict[str, Any]) -> dict[str, Any]:
    state_type = _upstream_state_type(payload)
    is_combat_context = state_type == "hand_select"
    raw_selection = _as_dict(payload.get("hand_select") if is_combat_context else payload.get("card_select"))
    cards = [_map_card(item) for item in _as_list(raw_selection.get("cards")) if isinstance(item, dict)]
    selected_cards = [_map_card(item) for item in _as_list(raw_selection.get("selected_cards")) if isinstance(item, dict)]
    selected_indexes = {
        item.get("index")
        for item in selected_cards
        if isinstance(item, dict) and isinstance(item.get("index"), int)
    }
    for card in cards:
        if isinstance(card.get("index"), int):
            card["is_selected"] = card["index"] in selected_indexes
    screen_type = _text_or(raw_selection.get("screen_type"), raw_selection.get("mode"))
    return {
        "context": "combat" if is_combat_context else "deck",
        "screen_type": screen_type,
        "prompt": _selection_prompt(screen_type, is_combat_context, raw_selection),
        "cards": cards,
        "selected_cards": selected_cards,
        "selected_count": _coalesce_index(raw_selection.get("selected_count"), len(selected_cards), 0),
        "min_count": _coalesce_index(raw_selection.get("min_select"), 1),
        "max_count": _coalesce_index(raw_selection.get("max_select"), len(cards), 1),
        "remaining_picks": _int_or_none(raw_selection.get("remaining_picks")),
        "allow_skip": _bool(raw_selection.get("can_cancel"), default=False),
        "can_confirm": _bool(raw_selection.get("can_confirm"), default=False),
        "can_cancel": _bool(raw_selection.get("can_cancel"), default=False),
        "requires_manual_confirmation": _bool(raw_selection.get("requires_manual_confirmation"), default=False),
        "preview_showing": _bool(raw_selection.get("preview_showing"), default=False),
    }


def _map_chest_state(payload: dict[str, Any]) -> dict[str, Any]:
    state_type = _upstream_state_type(payload)
    source = _as_dict(payload.get("treasure") if state_type == "treasure" else payload.get("relic_select"))
    raw_relics = _as_list(source.get("relics"))
    relic_options: list[dict[str, Any]] = []
    for fallback_index, raw_relic in enumerate(raw_relics):
        relic = _as_dict(raw_relic)
        relic_options.append(
            {
                "index": _coalesce_index(relic.get("index"), fallback_index),
                "relic_id": _text_or(relic.get("relic_id"), relic.get("id"), relic.get("name")),
                "id": _text_or(relic.get("id"), relic.get("relic_id"), relic.get("name")),
                "name": _text_or(relic.get("name"), relic.get("relic_id"), relic.get("id"), default=f"relic_{fallback_index}"),
                "rarity": _text_or(relic.get("rarity")),
                "description": _text_or(relic.get("description")),
            }
        )
    return {
        "is_opened": bool(relic_options),
        "prompt": _text_or(source.get("prompt"), default="Choose a relic"),
        "can_proceed": _bool(source.get("can_proceed"), default=False),
        "can_skip": _bool(source.get("can_skip"), default=False),
        "relic_options": relic_options,
    }


def _map_potions(payload: dict[str, Any], legal_actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    player = _as_dict(payload.get("player"))
    raw_potions = _as_list(player.get("potions"))
    slot_metadata: dict[int, dict[str, Any]] = {}
    for raw_action in legal_actions:
        action = _as_dict(raw_action)
        action_name = _lower(action.get("action"))
        if action_name not in {"use_potion", "drink_potion"}:
            continue
        slot = _int_or_none(action.get("slot"))
        if slot is None:
            continue
        slot_payload = slot_metadata.setdefault(
            slot,
            {
                "can_use": True,
                "requires_target": False,
                "target_indices": [],
            },
        )
        target_index = _target_id_to_index(payload, action.get("target_id"))
        if isinstance(target_index, int):
            slot_payload["requires_target"] = True
            slot_payload["target_indices"].append(target_index)

    mapped: list[dict[str, Any]] = []
    for fallback_slot, raw_potion in enumerate(raw_potions):
        potion = _as_dict(raw_potion)
        slot = _coalesce_index(potion.get("slot"), potion.get("index"), fallback_slot)
        metadata = slot_metadata.get(slot, {})
        mapped.append(
            {
                "slot": slot,
                "index": slot,
                "potion_id": _text_or(potion.get("potion_id"), potion.get("id"), potion.get("name")),
                "id": _text_or(potion.get("id"), potion.get("potion_id"), potion.get("name")),
                "name": _text_or(potion.get("name"), potion.get("potion_id"), potion.get("id"), default=f"potion_{fallback_slot}"),
                "can_use": _bool(metadata.get("can_use"), default=False),
                "requires_target": _bool(metadata.get("requires_target"), default=False),
                "target_indices": [item for item in _as_list(metadata.get("target_indices")) if isinstance(item, int)],
                "target_type": _text_or(potion.get("target_type"), potion.get("target")),
                "description": _text_or(potion.get("description")),
            }
        )
    return mapped


def _map_run_state(payload: dict[str, Any], legal_actions: list[dict[str, Any]]) -> dict[str, Any]:
    upstream_run = _as_dict(payload.get("run"))
    player = _as_dict(payload.get("player"))
    battle = _as_dict(payload.get("battle"))
    battle_player = _as_dict(battle.get("player"))
    potions = _map_potions(payload, legal_actions)
    return {
        "character_id": _text_or(upstream_run.get("character_id"), player.get("character"), battle_player.get("character")),
        "character_name": _text_or(upstream_run.get("character_name"), player.get("character_name"), player.get("character")),
        "seed": _text_or(upstream_run.get("seed")),
        "ascension_level": _coalesce_index(upstream_run.get("ascension_level"), upstream_run.get("ascension")),
        "ascension": _coalesce_index(upstream_run.get("ascension"), upstream_run.get("ascension_level")),
        "act": _int_or_none(upstream_run.get("act")),
        "floor": _int_or_none(upstream_run.get("floor")),
        "room_type": _text_or(upstream_run.get("room_type")),
        "room_model_id": _text_or(upstream_run.get("room_model_id")),
        "boss_id": _text_or(upstream_run.get("boss_id"), upstream_run.get("next_boss_id")),
        "boss_name": _text_or(upstream_run.get("boss_name"), upstream_run.get("next_boss_name")),
        "next_boss": _text_or(upstream_run.get("next_boss"), upstream_run.get("boss_name"), upstream_run.get("boss_id")),
        "next_boss_id": _text_or(upstream_run.get("next_boss_id"), upstream_run.get("boss_id")),
        "next_boss_name": _text_or(upstream_run.get("next_boss_name"), upstream_run.get("boss_name")),
        "next_boss_archetype": _text_or(upstream_run.get("next_boss_archetype")),
        "current_hp": _coalesce_index(player.get("current_hp"), player.get("hp"), battle_player.get("current_hp"), battle_player.get("hp")),
        "max_hp": _coalesce_index(player.get("max_hp"), battle_player.get("max_hp")),
        "gold": _coalesce_index(player.get("gold"), battle_player.get("gold")),
        "energy": _coalesce_index(player.get("energy"), battle_player.get("energy")),
        "max_energy": _coalesce_index(player.get("max_energy"), battle_player.get("max_energy")),
        "block": _coalesce_index(player.get("block"), battle_player.get("block")),
        "draw_pile_count": _coalesce_index(player.get("draw_pile_count"), battle_player.get("draw_pile_count")),
        "discard_pile_count": _coalesce_index(player.get("discard_pile_count"), battle_player.get("discard_pile_count")),
        "exhaust_pile_count": _coalesce_index(player.get("exhaust_pile_count"), battle_player.get("exhaust_pile_count")),
        "play_pile_count": _coalesce_index(player.get("play_pile_count"), battle_player.get("play_pile_count")),
        "open_potion_slots": _coalesce_index(player.get("open_potion_slots"), battle_player.get("open_potion_slots")),
        "deck": [_map_card(item) for item in _first_non_empty_list(player.get("deck"), battle_player.get("deck")) if isinstance(item, dict)],
        "relics": [
            {
                "index": _coalesce_index(relic.get("index"), fallback_index),
                "relic_id": _text_or(relic.get("relic_id"), relic.get("id"), relic.get("name")),
                "id": _text_or(relic.get("id"), relic.get("relic_id"), relic.get("name")),
                "name": _text_or(relic.get("name"), relic.get("relic_id"), relic.get("id"), default=f"relic_{fallback_index}"),
                "rarity": _text_or(relic.get("rarity")),
                "description": _text_or(relic.get("description")),
            }
            for fallback_index, raw_relic in enumerate(_as_list(player.get("relics")))
            for relic in [_as_dict(raw_relic)]
        ],
        "potions": potions,
    }


def _map_player_state(payload: dict[str, Any], legal_actions: list[dict[str, Any]]) -> dict[str, Any]:
    upstream_player = _as_dict(payload.get("player"))
    run_state = _map_run_state(payload, legal_actions)
    battle = _as_dict(payload.get("battle"))
    battle_player = _as_dict(battle.get("player"))
    powers = [_map_power(item) for item in _as_list(upstream_player.get("powers") or upstream_player.get("status")) if isinstance(item, dict)]
    battle_powers = [_map_power(item) for item in _as_list(battle_player.get("powers") or battle_player.get("status")) if isinstance(item, dict)]
    return {
        "character": _text_or(upstream_player.get("character"), run_state.get("character_id")),
        "current_hp": run_state.get("current_hp"),
        "hp": run_state.get("current_hp"),
        "max_hp": run_state.get("max_hp"),
        "gold": run_state.get("gold"),
        "energy": run_state.get("energy"),
        "max_energy": run_state.get("max_energy"),
        "block": run_state.get("block"),
        "draw_pile_count": run_state.get("draw_pile_count"),
        "discard_pile_count": run_state.get("discard_pile_count"),
        "exhaust_pile_count": run_state.get("exhaust_pile_count"),
        "play_pile_count": run_state.get("play_pile_count"),
        "open_potion_slots": run_state.get("open_potion_slots"),
        "deck": run_state.get("deck"),
        "relics": run_state.get("relics"),
        "potions": run_state.get("potions"),
        "powers": battle_powers or powers,
        "status": battle_powers or powers,
    }


def _map_combat_state(payload: dict[str, Any], legal_actions: list[dict[str, Any]]) -> dict[str, Any]:
    battle = _as_dict(payload.get("battle"))
    upstream_player = _as_dict(payload.get("player"))
    battle_player = _as_dict(battle.get("player"))
    target_lookup = _enemy_target_lookup(payload)
    hand_source = _first_non_empty_list(
        battle.get("hand"),
        battle_player.get("hand"),
        upstream_player.get("hand"),
    )
    card_target_metadata = _combat_card_target_metadata(payload, legal_actions)
    hand: list[dict[str, Any]] = []
    for item in hand_source:
        if not isinstance(item, dict):
            continue
        mapped_card = _map_card(item, target_lookup=target_lookup)
        card_index = _int_or_none(mapped_card.get("index"))
        if isinstance(card_index, int):
            metadata = card_target_metadata.get(card_index, {})
            if metadata:
                mapped_card["playable"] = _bool(mapped_card.get("playable"), default=False) or _bool(metadata.get("playable"), default=False)
                mapped_card["can_play"] = _bool(mapped_card.get("can_play"), default=False) or _bool(metadata.get("playable"), default=False)
                mapped_card["requires_target"] = _bool(metadata.get("requires_target"), default=_bool(mapped_card.get("requires_target"), default=False))
                if metadata.get("valid_target_indices"):
                    mapped_card["valid_target_indices"] = list(metadata.get("valid_target_indices") or [])
            elif _requires_target_from_target_type(mapped_card.get("target_type")):
                mapped_card["requires_target"] = True
        hand.append(mapped_card)
    enemies = [_map_enemy(item, fallback_index=index) for index, item in enumerate(_as_list(battle.get("enemies"))) if isinstance(item, dict)]
    player_powers = [_map_power(item) for item in _as_list(battle_player.get("powers") or battle_player.get("status") or upstream_player.get("powers") or upstream_player.get("status")) if isinstance(item, dict)]
    draw_pile_cards = _map_pile_cards(
        _first_non_empty_list(
            battle.get("draw_pile_cards"),
            battle.get("draw_pile"),
            battle_player.get("draw_pile_cards"),
            battle_player.get("draw_pile"),
            upstream_player.get("draw_pile_cards"),
            upstream_player.get("draw_pile"),
        )
    )
    discard_pile_cards = _map_pile_cards(
        _first_non_empty_list(
            battle.get("discard_pile_cards"),
            battle.get("discard_pile"),
            battle_player.get("discard_pile_cards"),
            battle_player.get("discard_pile"),
            upstream_player.get("discard_pile_cards"),
            upstream_player.get("discard_pile"),
        )
    )
    exhaust_pile_cards = _map_pile_cards(
        _first_non_empty_list(
            battle.get("exhaust_pile_cards"),
            battle.get("exhaust_pile"),
            battle_player.get("exhaust_pile_cards"),
            battle_player.get("exhaust_pile"),
            upstream_player.get("exhaust_pile_cards"),
            upstream_player.get("exhaust_pile"),
        )
    )
    return {
        "round": _coalesce_index(battle.get("round"), battle.get("round_number"), battle.get("round_number_raw")),
        "player_turn": _lower(battle.get("turn")) == "player",
        "turn_side": _text_or(battle.get("turn"), battle.get("turn_side")),
        "is_play_phase": _bool(battle.get("is_play_phase"), default=False),
        "can_end_turn": _bool(battle.get("can_end_turn"), default=False),
        "player": {
            "current_hp": _coalesce_index(battle_player.get("current_hp"), battle_player.get("hp"), upstream_player.get("current_hp"), upstream_player.get("hp")),
            "hp": _coalesce_index(battle_player.get("hp"), battle_player.get("current_hp"), upstream_player.get("hp"), upstream_player.get("current_hp")),
            "max_hp": _coalesce_index(battle_player.get("max_hp"), upstream_player.get("max_hp")),
            "block": _coalesce_index(battle_player.get("block"), upstream_player.get("block")),
            "energy": _coalesce_index(battle_player.get("energy"), upstream_player.get("energy")),
            "max_energy": _coalesce_index(battle_player.get("max_energy"), upstream_player.get("max_energy")),
            "stars": _int_or_none(battle_player.get("stars")),
            "powers": player_powers,
            "status": player_powers,
        },
        "hand": hand,
        "enemies": enemies,
        "draw_pile": draw_pile_cards,
        "discard_pile": discard_pile_cards,
        "exhaust_pile": exhaust_pile_cards,
        "draw_pile_cards": draw_pile_cards,
        "discard_pile_cards": discard_pile_cards,
        "exhaust_pile_cards": exhaust_pile_cards,
        "available_actions": map_upstream_legal_actions_to_available_actions(legal_actions, payload),
    }


def _shop_category_for_index(payload: dict[str, Any], item_index: Any) -> str:
    resolved_index = _int_or_none(item_index)
    if resolved_index is None:
        return ""
    shop = _as_dict(payload.get("shop"))
    for raw_item in _as_list(shop.get("items")):
        item = _as_dict(raw_item)
        if _int_or_none(item.get("index")) != resolved_index:
            continue
        return _lower(item.get("category"))
    return ""


def map_upstream_action_to_adapter_payload(action: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    raw_action = _as_dict(action)
    action_name = _lower(raw_action.get("action") or raw_action.get("type"))
    mapped: dict[str, Any] = {}

    if action_name == "play_card":
        mapped["action"] = "play_card"
        card_index = _int_or_none(raw_action.get("card_index"))
        if card_index is not None:
            mapped["card_index"] = card_index
        target_index = _target_id_to_index(payload, raw_action.get("target_id"))
        if target_index is not None:
            mapped["target_index"] = target_index
        return mapped

    if action_name in {"use_potion", "drink_potion"}:
        mapped["action"] = "use_potion"
        option_index = _coalesce_index(raw_action.get("slot"), raw_action.get("index"))
        if option_index is not None:
            mapped["option_index"] = option_index
        target_index = _target_id_to_index(payload, raw_action.get("target_id"))
        if target_index is not None:
            mapped["target_index"] = target_index
        return mapped

    if action_name == "choose_map_node":
        return {"action": "choose_map_node", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name == "overlay_press":
        return {"action": "overlay_press", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name == "select_character":
        character_id = _text_or(raw_action.get("character_id"))
        selected_option = _menu_character_option_by_id(payload, character_id)
        mapped = {"action": "select_character", "character_id": character_id}
        if isinstance(selected_option.get("index"), int):
            mapped["option_index"] = selected_option["index"]
        return mapped
    if action_name == "set_ascension":
        ascension = _int_or_none(raw_action.get("ascension"))
        mapped = {"action": "set_ascension"}
        if ascension is not None:
            mapped["ascension"] = ascension
            mapped["option_index"] = ascension
        return mapped
    if action_name == "start_run":
        return {"action": "start_run"}
    if action_name == "claim_reward":
        return {"action": "claim_reward", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name == "select_card_reward":
        return {"action": "choose_reward_card", "option_index": _coalesce_index(raw_action.get("index"), raw_action.get("card_index"))}
    if action_name == "skip_card_reward":
        return {"action": "skip_reward_cards"}
    if action_name == "choose_rest_option":
        return {"action": "choose_rest_option", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name == "choose_event_option":
        return {"action": "choose_event_option", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name in {"proceed", "advance_dialogue", "shop_exit", "skip", "skip_relic_selection"}:
        return {"action": "proceed"}
    if action_name in {"confirm_selection", "combat_confirm_selection"}:
        return {"action": "confirm_selection"}
    if action_name == "cancel_selection":
        return {"action": "cancel_selection"}
    if action_name in {"select_card", "combat_select_card", "select_card_option"}:
        return {"action": "select_deck_card", "option_index": _coalesce_index(raw_action.get("index"), raw_action.get("card_index"))}
    if action_name in {"claim_treasure_relic", "select_relic"}:
        return {"action": "choose_treasure_relic", "option_index": _int_or_none(raw_action.get("index"))}
    if action_name == "shop_purchase":
        category = _shop_category_for_index(payload, raw_action.get("index"))
        if category == "card":
            return {"action": "buy_card", "option_index": _int_or_none(raw_action.get("index"))}
        if category == "relic":
            return {"action": "buy_relic", "option_index": _int_or_none(raw_action.get("index"))}
        if category == "potion":
            return {"action": "buy_potion", "option_index": _int_or_none(raw_action.get("index"))}
        if category == "remove_card":
            return {"action": "remove_card_at_shop", "shop_index": _int_or_none(raw_action.get("index"))}
    if action_name == "end_turn":
        return {"action": "end_turn"}
    if action_name == "wait":
        return {"action": "wait"}

    mapped["action"] = action_name or "other"
    option_index = _int_or_none(raw_action.get("index"))
    card_index = _int_or_none(raw_action.get("card_index"))
    target_index = _target_id_to_index(payload, raw_action.get("target_id"))
    if option_index is not None:
        mapped["option_index"] = option_index
    if card_index is not None:
        mapped["card_index"] = card_index
    if target_index is not None:
        mapped["target_index"] = target_index
    return mapped


def _select_upstream_legal_name(payload: dict[str, Any], preferred_names: tuple[str, ...]) -> str | None:
    available = {
        _lower(item.get("action") or item.get("type"))
        for item in _as_list(payload.get("legal_actions"))
        if isinstance(item, dict)
    }
    for name in preferred_names:
        if name in available:
            return name
    return None


def map_adapter_action_payload_to_upstream(action: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    adapter_action = _as_dict(action)
    action_name = _lower(adapter_action.get("action"))
    option_index = _int_or_none(adapter_action.get("option_index"))
    card_index = _int_or_none(adapter_action.get("card_index"))
    target_index = _int_or_none(adapter_action.get("target_index"))
    target_id = _target_index_to_id(payload, target_index)

    if action_name == "play_card":
        result = {"action": "play_card"}
        if card_index is not None:
            result["card_index"] = card_index
        if target_id is not None:
            result["target_id"] = target_id
        return result

    if action_name == "use_potion":
        result = {
            "action": _select_upstream_legal_name(payload, ("use_potion", "drink_potion")) or "use_potion",
        }
        if option_index is not None:
            result["slot"] = option_index
        if target_id is not None:
            result["target_id"] = target_id
        return result

    if action_name == "end_turn":
        return {"action": "end_turn"}
    if action_name == "overlay_press":
        return {"action": "overlay_press", "index": option_index}
    if action_name == "select_character":
        option = _menu_character_option_by_index(payload, option_index)
        character_id = _text_or(adapter_action.get("character_id"), option.get("character_id"), option.get("id"))
        result = {"action": "select_character"}
        if character_id:
            result["character_id"] = character_id
        return result
    if action_name == "set_ascension":
        ascension = _coalesce_index(adapter_action.get("ascension"), option_index)
        result = {"action": "set_ascension"}
        if ascension is not None:
            result["ascension"] = ascension
        return result
    if action_name == "start_run":
        menu = _as_dict(payload.get("menu"))
        result = {"action": "start_run"}
        character_id = _text_or(menu.get("selected_character"))
        ascension = _int_or_none(menu.get("ascension"))
        if character_id:
            result["character_id"] = character_id
        if ascension is not None:
            result["ascension"] = ascension
        return result
    if action_name == "choose_map_node":
        return {"action": "choose_map_node", "index": option_index}
    if action_name == "claim_reward":
        return {"action": "claim_reward", "index": option_index}
    if action_name == "choose_reward_card":
        resolved_index = option_index if option_index is not None else card_index
        return {"action": "select_card_reward", "index": resolved_index, "card_index": resolved_index}
    if action_name == "skip_reward_cards":
        return {"action": "skip_card_reward"}
    if action_name == "choose_rest_option":
        return {"action": "choose_rest_option", "index": option_index}
    if action_name == "choose_event_option":
        return {"action": "choose_event_option", "index": option_index}
    if action_name == "buy_card":
        return {"action": "shop_purchase", "index": option_index}
    if action_name == "buy_relic":
        return {"action": "shop_purchase", "index": option_index}
    if action_name == "buy_potion":
        return {"action": "shop_purchase", "index": option_index}
    if action_name == "remove_card_at_shop":
        shop_index = _int_or_none(adapter_action.get("shop_index"))
        if shop_index is None:
            shop = _as_dict(payload.get("shop"))
            for raw_item in _as_list(shop.get("items")):
                item = _as_dict(raw_item)
                if _lower(item.get("category")) == "remove_card":
                    shop_index = _int_or_none(item.get("index"))
                    break
        return {"action": "shop_purchase", "index": shop_index}
    if action_name == "proceed":
        upstream_name = _select_upstream_legal_name(
            payload,
            ("advance_dialogue", "shop_exit", "skip_relic_selection", "skip", "proceed"),
        )
        return {"action": upstream_name or "proceed"}
    if action_name == "select_deck_card":
        upstream_name = _select_upstream_legal_name(payload, ("combat_select_card", "select_card_option", "select_card")) or "select_card"
        return {"action": upstream_name, "index": option_index, "card_index": option_index}
    if action_name == "confirm_selection":
        upstream_name = _select_upstream_legal_name(payload, ("combat_confirm_selection", "confirm_selection")) or "confirm_selection"
        return {"action": upstream_name}
    if action_name == "cancel_selection":
        return {"action": "cancel_selection"}
    if action_name == "choose_treasure_relic":
        upstream_name = _select_upstream_legal_name(payload, ("claim_treasure_relic", "select_relic")) or "claim_treasure_relic"
        return {"action": upstream_name, "index": option_index}
    if action_name == "wait":
        return {"action": "wait"}

    result = {"action": action_name or "other"}
    if option_index is not None:
        result["index"] = option_index
    if card_index is not None:
        result["card_index"] = card_index
    if target_id is not None:
        result["target_id"] = target_id
    return result


def map_upstream_legal_actions_to_action_details(
    legal_actions: list[dict[str, Any]],
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    for raw_action in legal_actions:
        if not isinstance(raw_action, dict):
            continue
        if raw_action.get("is_enabled") is False or raw_action.get("enabled") is False:
            continue
        concrete = map_upstream_action_to_adapter_payload(raw_action, payload)
        action_name = _text(concrete.get("action"))
        if not action_name:
            continue
        detail = by_name.get(action_name)
        if detail is None:
            detail = {
                "name": action_name,
                "requires_target": False,
                "requires_index": False,
                "option_indices": [],
                "card_indices": [],
                "target_indices": [],
                "raw_actions": [],
            }
            by_name[action_name] = detail
            details.append(detail)

        if action_name in ACTION_NAMES_REQUIRING_INDEX:
            detail["requires_index"] = True
        if action_name in ACTION_NAMES_WITHOUT_INDEX:
            detail["requires_index"] = False

        option_index = _int_or_none(concrete.get("option_index"))
        card_index = _int_or_none(concrete.get("card_index"))
        target_index = _int_or_none(concrete.get("target_index"))

        if option_index is not None and action_name not in ACTION_NAMES_WITHOUT_INDEX:
            detail["requires_index"] = True
            detail["option_indices"].append(option_index)
        if card_index is not None:
            detail["requires_index"] = True
            detail["card_indices"].append(card_index)
        if target_index is not None:
            detail["requires_target"] = True
            detail["target_indices"].append(target_index)
        detail["raw_actions"].append(_lower(raw_action.get("action") or raw_action.get("type")))

    normalized_details: list[dict[str, Any]] = []
    for detail in details:
        normalized_details.append(
            {
                "name": detail["name"],
                "requires_target": bool(detail["requires_target"]),
                "requires_index": bool(detail["requires_index"]),
                "option_indices": sorted({item for item in detail["option_indices"] if isinstance(item, int)}),
                "card_indices": sorted({item for item in detail["card_indices"] if isinstance(item, int)}),
                "target_indices": sorted({item for item in detail["target_indices"] if isinstance(item, int)}),
                "raw_actions": _unique_strings(detail["raw_actions"]),
            }
        )
    return normalized_details


def map_upstream_legal_actions_to_available_actions(
    legal_actions: list[dict[str, Any]],
    payload: dict[str, Any],
) -> list[str]:
    details = map_upstream_legal_actions_to_action_details(legal_actions, payload)
    return [str(item.get("name")) for item in details if _text(item.get("name"))]


def _filter_menu_action_details(
    action_details: list[dict[str, Any]],
    menu_state: dict[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(menu_state, dict):
        return action_details

    allowed_names: set[str] = set()
    if _bool(menu_state.get("can_open_singleplayer"), default=False):
        allowed_names.add("select_character")
    if _bool(menu_state.get("character_select_visible"), default=False):
        allowed_names.update({"select_character", "set_ascension"})
        if _bool(menu_state.get("can_start"), default=False):
            allowed_names.add("start_run")

    if not allowed_names:
        return []
    return [
        item
        for item in action_details
        if isinstance(item, dict) and _text(item.get("name")) in allowed_names
    ]


def map_upstream_state_to_adapter_state(payload: dict[str, Any]) -> dict[str, Any]:
    source = _as_dict(payload)
    legal_actions = [item for item in _as_list(source.get("legal_actions")) if isinstance(item, dict)]
    screen = screen_from_upstream_state(source)
    run_state = _map_run_state(source, legal_actions)
    action_details = map_upstream_legal_actions_to_action_details(legal_actions, source)
    available_actions = [str(item.get("name")) for item in action_details if _text(item.get("name"))]

    mapped: dict[str, Any] = {
        "screen": screen,
        "terminal": _bool(source.get("terminal"), default=False),
        "run_outcome": _text_or(source.get("run_outcome")),
        "state_type": _text_or(source.get("state_type")),
        "floor": run_state.get("floor"),
        "turn": None,
        "run": run_state,
        "player": _map_player_state(source, legal_actions),
        "available_actions": available_actions,
        "available_action_details": action_details,
        "backend_source": "godot_upstream",
        "backend_contract_version": "godot_upstream_compat_v1",
        "upstream": {
            "state_type": _text_or(source.get("state_type")),
            "terminal": _bool(source.get("terminal"), default=False),
            "run_outcome": _text_or(source.get("run_outcome")),
            "backend_kind": _text_or(source.get("backend_kind")),
            "coverage_tier": _text_or(source.get("coverage_tier")),
            "is_pure_simulator": _bool(source.get("is_pure_simulator"), default=False),
        },
    }

    state_type = _upstream_state_type(source)
    if state_type == "map":
        mapped["map"] = _map_map_state(source)
    elif state_type in COMBAT_STATE_TYPES:
        combat = _map_combat_state(source, legal_actions)
        mapped["combat"] = combat
        mapped["turn"] = combat.get("round")
    elif state_type in {"combat_rewards", "rewards"}:
        mapped["reward"] = _map_rewards_state(source)
    elif state_type == "card_reward":
        mapped["reward"] = _map_card_reward_state(source)
    elif state_type == "shop":
        mapped["shop"] = _map_shop_state(source)
    elif state_type == "rest_site":
        mapped["rest"] = _map_rest_state(source)
    elif state_type == "event":
        mapped["event"] = _map_event_state(source)
    elif state_type == "overlay":
        mapped["overlay"] = _map_overlay_state(source)
    elif state_type in CARD_SELECTION_STATE_TYPES:
        mapped["selection"] = _map_selection_state(source)
        if state_type == "hand_select":
            combat = _map_combat_state(source, legal_actions)
            mapped["combat"] = combat
            mapped["turn"] = combat.get("round")
    elif state_type in TREASURE_STATE_TYPES:
        mapped["chest"] = _map_chest_state(source)
    elif state_type == "menu":
        mapped["menu"] = _map_menu_state(source)
        if list(mapped["menu"].get("available_characters") or []):
            mapped["character_select"] = _map_character_select_from_menu(source)
        action_details = _filter_menu_action_details(action_details, mapped["menu"])
        mapped["available_action_details"] = action_details
        mapped["available_actions"] = [str(item.get("name")) for item in action_details if _text(item.get("name"))]
    elif state_type == "game_over":
        mapped["game_over"] = _as_dict(source.get("game_over"))

    if mapped.get("turn") is None and isinstance(source.get("battle"), dict):
        battle = _as_dict(source.get("battle"))
        mapped["turn"] = _coalesce_index(battle.get("round"), battle.get("round_number"), battle.get("round_number_raw"))
    return mapped


__all__ = [
    "map_adapter_action_payload_to_upstream",
    "map_upstream_action_to_adapter_payload",
    "map_upstream_legal_actions_to_action_details",
    "map_upstream_legal_actions_to_available_actions",
    "map_upstream_state_to_adapter_state",
    "screen_from_upstream_state",
]
