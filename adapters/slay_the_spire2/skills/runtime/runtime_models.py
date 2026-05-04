from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from card_catalog import coerce_runtime_card


class ScenePhase(str, Enum):
    MAP_CHOICE = "MAP_CHOICE"
    COMBAT = "COMBAT"
    CARD_REWARD = "CARD_REWARD"
    CARD_SELECTION = "CARD_SELECTION"
    SHOP = "SHOP"
    REST_SITE = "REST_SITE"
    EVENT = "EVENT"
    TREASURE = "TREASURE"
    RUN_OVER = "RUN_OVER"
    UNKNOWN = "UNKNOWN"


def _serialize_payload(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _serialize_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize_payload(item) for item in value]
    if isinstance(value, tuple):
        return [_serialize_payload(item) for item in value]
    return value


@dataclass(slots=True)
class ActionSpec:
    action_name: str
    label: str = ""
    enabled: bool = True
    card_index: int | None = None
    option_index: int | None = None
    target_index: int | None = None
    source_phase: ScenePhase = ScenePhase.UNKNOWN
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"action": self.action_name}
        if isinstance(self.card_index, int):
            payload["card_index"] = self.card_index
        if isinstance(self.option_index, int):
            payload["option_index"] = self.option_index
        if isinstance(self.target_index, int):
            payload["target_index"] = self.target_index
        return payload

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class CardInfo:
    card_id: str = ""
    name: str = ""
    cost: int | None = None
    card_type: str = ""
    target_type: str = ""
    rarity: str = ""
    base_damage: int | None = None
    base_block: int | None = None
    upgraded: bool = False
    keywords: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    effect_vars: dict[str, Any] = field(default_factory=dict)
    enchantments: list[str] = field(default_factory=list)
    is_removable: bool | None = None
    can_be_generated_in_combat: bool | None = None
    can_be_generated_by_modifiers: bool | None = None
    index: int | None = None
    action: str = ""

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class ChoiceOption:
    option_id: str
    label: str
    enabled: bool = True
    index: int | None = None
    card: CardInfo | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class PendingChoice:
    prompt: str
    options: list[ChoiceOption] = field(default_factory=list)
    allow_skip: bool = False
    min_count: int = 1
    max_count: int = 1
    resolver_action: str = "choose"
    source_phase: ScenePhase = ScenePhase.UNKNOWN

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class MapNodeInfo:
    index: int | None = None
    row: int | None = None
    col: int | None = None
    room_type: str = ""
    parent_positions: list[tuple[int, int]] = field(default_factory=list)
    child_positions: list[tuple[int, int]] = field(default_factory=list)
    reachable_positions: list[tuple[int, int]] = field(default_factory=list)
    visible_future_nodes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class ShopEntryInfo:
    index: int | None = None
    price: int | None = None
    item_kind: str = ""
    label: str = ""
    available: bool = True
    card: CardInfo | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class PhaseSnapshot:
    phase: ScenePhase
    available_actions: list[ActionSpec] = field(default_factory=list)
    pending_choice: PendingChoice | None = None
    cards: list[CardInfo] = field(default_factory=list)
    map_nodes: list[MapNodeInfo] = field(default_factory=list)
    shop_entries: list[ShopEntryInfo] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class CombatSnapshot:
    cards: list[CardInfo] = field(default_factory=list)
    player: dict[str, Any] = field(default_factory=dict)
    hand: list[dict[str, Any]] = field(default_factory=list)
    playable_cards: list[dict[str, Any]] = field(default_factory=list)
    enemies: list[dict[str, Any]] = field(default_factory=list)
    turn: int | None = None
    current_hp: int | None = None
    max_hp: int | None = None
    energy: int | None = None
    max_energy: int | None = None
    block: int | None = None
    incoming_damage: int = 0
    relics: list[str] = field(default_factory=list)
    piles: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


def infer_phase(state: dict[str, Any]) -> ScenePhase:
    screen = str(state.get("screen", "UNKNOWN")).upper()
    mapping = {
        "MAP": ScenePhase.MAP_CHOICE,
        "COMBAT": ScenePhase.COMBAT,
        "REWARD": ScenePhase.CARD_REWARD,
        "CARD_SELECTION": ScenePhase.CARD_SELECTION,
        "SHOP": ScenePhase.SHOP,
        "REST": ScenePhase.REST_SITE,
        "EVENT": ScenePhase.EVENT,
        "CHEST": ScenePhase.TREASURE,
        "TREASURE": ScenePhase.TREASURE,
        "GAME_OVER": ScenePhase.RUN_OVER,
        "VICTORY": ScenePhase.RUN_OVER,
        "DEFEAT": ScenePhase.RUN_OVER,
    }
    return mapping.get(screen, ScenePhase.UNKNOWN)


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def build_card_info(
    raw_card: dict[str, Any],
    *,
    default_action: str = "",
    default_pool: str | None = None,
) -> CardInfo:
    if not isinstance(raw_card, dict):
        return CardInfo(action=default_action)

    runtime_card = coerce_runtime_card(raw_card, default_pool=default_pool)
    return CardInfo(
        card_id=str(runtime_card.card_id or raw_card.get("card_id", raw_card.get("id", "")) or ""),
        name=str(runtime_card.name or raw_card.get("name", "") or ""),
        cost=runtime_card.cost if runtime_card.cost is not None else _int_or_none(raw_card.get("cost", raw_card.get("energy_cost"))),
        card_type=str(runtime_card.card_type or raw_card.get("card_type", raw_card.get("type", "")) or ""),
        target_type=str(runtime_card.target_type or raw_card.get("target_type", raw_card.get("target", "")) or ""),
        rarity=str(runtime_card.rarity or raw_card.get("rarity", "") or ""),
        base_damage=runtime_card.base_damage if runtime_card.base_damage is not None else _int_or_none(raw_card.get("base_damage", raw_card.get("damage"))),
        base_block=runtime_card.base_block if runtime_card.base_block is not None else _int_or_none(raw_card.get("base_block", raw_card.get("block"))),
        upgraded=bool(runtime_card.upgraded or raw_card.get("upgraded", False)),
        keywords=list(runtime_card.keywords),
        tags=list(runtime_card.tags),
        effect_vars=dict(runtime_card.effect_vars),
        enchantments=list(runtime_card.enchantments),
        is_removable=runtime_card.is_removable if raw_card.get("is_removable") is None else raw_card.get("is_removable"),
        can_be_generated_in_combat=runtime_card.can_be_generated_in_combat if raw_card.get("can_be_generated_in_combat") is None else raw_card.get("can_be_generated_in_combat"),
        can_be_generated_by_modifiers=runtime_card.can_be_generated_by_modifiers if raw_card.get("can_be_generated_by_modifiers") is None else raw_card.get("can_be_generated_by_modifiers"),
        index=_int_or_none(raw_card.get("index")),
        action=default_action,
    )


def _enemy_intent_damage(enemy: dict[str, Any]) -> int:
    total = 0
    for intent in list(enemy.get("intents", []) or []):
        if isinstance(intent, dict) and isinstance(intent.get("total_damage"), int):
            total += int(intent.get("total_damage"))
    return total


def _copy_effect_collection(value: Any) -> Any:
    if isinstance(value, list):
        return [dict(item) if isinstance(item, dict) else item for item in value]
    if isinstance(value, dict):
        return {
            key: dict(item) if isinstance(item, dict) else item
            for key, item in value.items()
        }
    return value


def _copy_entity_effects(entity: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key in ("powers", "power_list", "status_effects", "statuses", "buffs", "debuffs"):
        value = entity.get(key)
        if value is None:
            continue
        payload[key] = _copy_effect_collection(value)
    return payload


def _extract_list_count(value: Any) -> int | None:
    if isinstance(value, list):
        return len(value)
    if isinstance(value, dict):
        nested_cards = value.get("cards")
        if isinstance(nested_cards, list):
            return len(nested_cards)
        for key in ("count", "size", "total"):
            nested_value = value.get(key)
            if isinstance(nested_value, int):
                return nested_value
    return None


def _extract_pile_count(state: dict[str, Any], combat: dict[str, Any], player: dict[str, Any], pile_name: str) -> int:
    count_key = f"{pile_name}_pile_count"
    pile_key = f"{pile_name}_pile"

    for container in (combat, player, state):
        count = _int_or_none(container.get(count_key))
        if isinstance(count, int):
            return max(0, count)

    for container in (combat, player, state):
        nested_count = _extract_list_count(container.get(pile_key))
        if isinstance(nested_count, int):
            return max(0, nested_count)

    return 0


def _normalize_relic_name(relic: Any) -> str:
    if isinstance(relic, dict):
        for key in ("name", "id", "relic_id", "label", "key"):
            value = str(relic.get(key, "") or "").strip()
            if value:
                return value
        return ""
    return str(relic or "").strip()


def _extract_relic_names(state: dict[str, Any], run: dict[str, Any], player: dict[str, Any]) -> list[str]:
    for raw_value in (run.get("relics"), player.get("relics"), state.get("relics")):
        if not isinstance(raw_value, list):
            continue
        names = [_normalize_relic_name(item) for item in raw_value]
        return [name for name in names if name]
    return []


def _build_combat_card_payload(raw_card: dict[str, Any], *, default_pool: str | None = None) -> tuple[CardInfo, dict[str, Any]]:
    runtime_card = coerce_runtime_card(raw_card, default_pool=default_pool)
    card_info = build_card_info(raw_card, default_action="play_card", default_pool=default_pool)
    payload = card_info.to_dict()
    payload.update(
        {
            "energy_cost": runtime_card.cost
            if runtime_card.cost is not None
            else _int_or_none(raw_card.get("energy_cost", raw_card.get("cost"))),
            "has_x_cost": bool(runtime_card.has_x_cost),
            "effect_text": str(
                runtime_card.effect_text
                or raw_card.get("effect_text", raw_card.get("effect", raw_card.get("description", raw_card.get("text", ""))))
                or ""
            ),
            "playable": bool(raw_card.get("playable", False)),
            "requires_target": bool(raw_card.get("requires_target", False)),
            "valid_target_indices": [
                item
                for item in list(raw_card.get("valid_target_indices", []) or [])
                if isinstance(item, int)
            ],
        }
    )
    return card_info, payload


def build_combat_snapshot(state: dict[str, Any]) -> CombatSnapshot:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    default_pool = str(run.get("character_id", "") or "").strip() or None
    turn = _int_or_none(state.get("turn"))
    max_energy = _int_or_none(player.get("max_energy", player.get("energy_cap")))
    relics = _extract_relic_names(state, run, player)
    piles = {
        "draw": _extract_pile_count(state, combat, player, "draw"),
        "discard": _extract_pile_count(state, combat, player, "discard"),
        "exhaust": _extract_pile_count(state, combat, player, "exhaust"),
    }
    player_payload = {
        "current_hp": _int_or_none(player.get("current_hp", run.get("current_hp"))),
        "max_hp": _int_or_none(player.get("max_hp", run.get("max_hp"))),
        "energy": _int_or_none(player.get("energy")),
        "block": _int_or_none(player.get("block")),
        "max_energy": max_energy,
    }
    player_payload.update(_copy_entity_effects(player))

    cards: list[CardInfo] = []
    hand: list[dict[str, Any]] = []
    playable_cards: list[dict[str, Any]] = []
    for raw_card in list(combat.get("hand", []) or []):
        if not isinstance(raw_card, dict):
            continue
        card_info, card_payload = _build_combat_card_payload(raw_card, default_pool=default_pool)
        cards.append(card_info)
        hand.append(card_payload)
        if card_payload.get("playable", False):
            playable_cards.append(dict(card_payload))

    enemies: list[dict[str, Any]] = []
    incoming_damage = 0
    for enemy in list(combat.get("enemies", []) or []):
        if not isinstance(enemy, dict) or not enemy.get("is_alive", True):
            continue
        enemy_payload = {
            "index": _int_or_none(enemy.get("index")),
            "name": str(enemy.get("name", "") or ""),
            "enemy_id": str(enemy.get("enemy_id", enemy.get("id", "")) or ""),
            "current_hp": _int_or_none(enemy.get("current_hp")),
            "max_hp": _int_or_none(enemy.get("max_hp")),
            "is_alive": bool(enemy.get("is_alive", True)),
            "is_hittable": bool(enemy.get("is_hittable", True)),
            "intents": list(enemy.get("intents", []) or []),
        }
        enemy_payload.update(_copy_entity_effects(enemy))
        enemies.append(enemy_payload)
        incoming_damage += _enemy_intent_damage(enemy_payload)

    return CombatSnapshot(
        cards=cards,
        player=player_payload,
        hand=hand,
        playable_cards=playable_cards,
        enemies=enemies,
        turn=turn,
        current_hp=_int_or_none(player_payload.get("current_hp")),
        max_hp=_int_or_none(player_payload.get("max_hp")),
        energy=_int_or_none(player_payload.get("energy")),
        max_energy=max_energy,
        block=_int_or_none(player_payload.get("block")),
        incoming_damage=incoming_damage,
        relics=relics,
        piles=piles,
    )


def build_available_actions(state: dict[str, Any]) -> list[ActionSpec]:
    phase = infer_phase(state)
    raw_actions = state.get("available_actions", [])
    if not isinstance(raw_actions, list):
        return []

    actions: list[ActionSpec] = []
    for item in raw_actions:
        action_name = str(item or "").strip()
        if not action_name:
            continue
        actions.append(ActionSpec(action_name=action_name, source_phase=phase))
    return actions


def build_pending_choice(state: dict[str, Any]) -> PendingChoice | None:
    phase = infer_phase(state)
    raw_actions = {
        str(item).strip()
        for item in list(state.get("available_actions", []) or [])
        if str(item).strip()
    }

    if phase == ScenePhase.CARD_REWARD:
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        card_options = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
        if reward.get("pending_card_choice") and card_options:
            options = [
                ChoiceOption(
                    option_id=str(card.get("card_id", card.get("id", card.get("name", f"reward_{index}"))) or f"reward_{index}"),
                    label=str(card.get("name", f"选项 {index}")),
                    enabled=True,
                    index=_int_or_none(card.get("index", index)),
                    card=build_card_info(card, default_action="choose_reward_card"),
                )
                for index, card in enumerate(card_options)
                if isinstance(card, dict)
            ]
            return PendingChoice(
                prompt="选择一张奖励牌",
                options=options,
                allow_skip="skip_reward_cards" in raw_actions,
                min_count=1,
                max_count=1,
                resolver_action="choose_reward_card",
                source_phase=phase,
            )

    if phase == ScenePhase.EVENT:
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        raw_options = event.get("options", []) if isinstance(event.get("options"), list) else []
        if raw_options and "choose_event_option" in raw_actions:
            options = []
            for index, option in enumerate(raw_options):
                if not isinstance(option, dict):
                    continue
                options.append(
                    ChoiceOption(
                        option_id=str(option.get("option_id", option.get("title", f"event_{index}"))) or f"event_{index}",
                        label=str(option.get("title", option.get("description", f"选项 {index}")) or f"选项 {index}"),
                        enabled=not bool(option.get("is_locked", False)),
                        index=_int_or_none(option.get("index", index)),
                        metadata={"description": str(option.get("description", "") or "")},
                    )
                )
            return PendingChoice(
                prompt=str(event.get("title", "事件选择") or "事件选择"),
                options=options,
                allow_skip=False,
                min_count=1,
                max_count=1,
                resolver_action="choose_event_option",
                source_phase=phase,
            )

    if phase == ScenePhase.REST_SITE:
        rest = state.get("rest", {}) if isinstance(state.get("rest"), dict) else {}
        raw_options = rest.get("options", []) if isinstance(rest.get("options"), list) else []
        if raw_options:
            options = []
            for index, option in enumerate(raw_options):
                if not isinstance(option, dict):
                    continue
                options.append(
                    ChoiceOption(
                        option_id=str(option.get("option_id", f"rest_{index}")),
                        label=str(option.get("title", option.get("description", f"选项 {index}")) or f"选项 {index}"),
                        enabled=bool(option.get("is_enabled", True)),
                        index=_int_or_none(option.get("index", index)),
                        metadata={"description": str(option.get("description", "") or "")},
                    )
                )
            return PendingChoice(
                prompt="篝火选择",
                options=options,
                allow_skip=False,
                min_count=1,
                max_count=1,
                resolver_action="choose_rest_option",
                source_phase=phase,
            )

    if str(state.get("screen", "")).upper() == "CARD_SELECTION":
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        raw_cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
        if raw_cards and "select_deck_card" in raw_actions:
            min_count = _int_or_none(selection.get("min_count")) or 1
            max_count = _int_or_none(selection.get("max_count")) or 1
            options = [
                ChoiceOption(
                    option_id=str(card.get("card_id", card.get("id", card.get("name", f"deck_{index}"))) or f"deck_{index}"),
                    label=str(card.get("name", f"卡牌 {index}") or f"卡牌 {index}"),
                    enabled=True,
                    index=_int_or_none(card.get("index", index)),
                    card=build_card_info(card, default_action="select_deck_card"),
                )
                for index, card in enumerate(raw_cards)
                if isinstance(card, dict)
            ]
            return PendingChoice(
                prompt=str(selection.get("prompt", "请选择卡牌") or "请选择卡牌"),
                options=options,
                allow_skip=bool(selection.get("allow_skip", False)),
                min_count=min_count,
                max_count=max_count,
                resolver_action="select_deck_card",
                source_phase=phase,
            )

    if "select_character" in raw_actions:
        character_select = state.get("character_select", {}) if isinstance(state.get("character_select"), dict) else {}
        raw_characters: list[dict[str, Any]] = []
        for key in ("characters", "options", "available_characters", "items"):
            value = character_select.get(key)
            if isinstance(value, list) and value:
                raw_characters = [item for item in value if isinstance(item, dict)]
                break
        if raw_characters:
            options = [
                ChoiceOption(
                    option_id=str(item.get("character_id", item.get("id", item.get("name", f"character_{index}"))) or f"character_{index}"),
                    label=str(item.get("name", item.get("label", item.get("title", f"角色 {index}"))) or f"角色 {index}"),
                    enabled=bool(item.get("is_enabled", item.get("enabled", not item.get("is_locked", False)))),
                    index=_int_or_none(item.get("index", item.get("option_index", index))),
                    metadata={"character_id": str(item.get("character_id", item.get("id", "")) or "")},
                )
                for index, item in enumerate(raw_characters)
            ]
            return PendingChoice(
                prompt=str(character_select.get("prompt", "选择角色") or "选择角色"),
                options=options,
                allow_skip=False,
                min_count=1,
                max_count=1,
                resolver_action="select_character",
                source_phase=phase,
            )

    if "choose_timeline_epoch" in raw_actions:
        timeline = state.get("timeline", {}) if isinstance(state.get("timeline"), dict) else {}
        raw_epochs: list[dict[str, Any]] = []
        for key in ("options", "epochs", "epoch_options", "items"):
            value = timeline.get(key)
            if isinstance(value, list) and value:
                raw_epochs = [item for item in value if isinstance(item, dict)]
                break
        if raw_epochs:
            options = [
                ChoiceOption(
                    option_id=str(item.get("epoch_id", item.get("id", item.get("name", f"epoch_{index}"))) or f"epoch_{index}"),
                    label=str(item.get("name", item.get("label", item.get("title", f"时间线 {index}"))) or f"时间线 {index}"),
                    enabled=bool(item.get("is_enabled", item.get("enabled", not item.get("is_locked", False)))),
                    index=_int_or_none(item.get("index", item.get("option_index", index))),
                    metadata={"description": str(item.get("description", "") or "")},
                )
                for index, item in enumerate(raw_epochs)
            ]
            return PendingChoice(
                prompt=str(timeline.get("prompt", "选择时间线") or "选择时间线"),
                options=options,
                allow_skip=False,
                min_count=1,
                max_count=1,
                resolver_action="choose_timeline_epoch",
                source_phase=phase,
            )

    return None


def build_map_nodes(state: dict[str, Any], *, future_depth: int = 3) -> list[MapNodeInfo]:
    map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
    all_nodes = map_data.get("nodes", []) if isinstance(map_data.get("nodes"), list) else []
    raw_nodes = map_data.get("available_nodes", []) if isinstance(map_data.get("available_nodes"), list) else []
    node_lookup: dict[tuple[int, int], dict[str, Any]] = {}
    parent_lookup: dict[tuple[int, int], list[tuple[int, int]]] = {}

    for node in all_nodes:
        if not isinstance(node, dict):
            continue
        row = _int_or_none(node.get("row"))
        col = _int_or_none(node.get("col"))
        if row is None or col is None:
            continue
        node_lookup[(row, col)] = node
        for child in list(node.get("children", []) or []):
            if not isinstance(child, dict):
                continue
            child_row = _int_or_none(child.get("row"))
            child_col = _int_or_none(child.get("col"))
            if child_row is None or child_col is None:
                continue
            parent_lookup.setdefault((child_row, child_col), []).append((row, col))

    nodes: list[MapNodeInfo] = []
    for raw_node in raw_nodes:
        if not isinstance(raw_node, dict):
            continue

        row = _int_or_none(raw_node.get("row"))
        col = _int_or_none(raw_node.get("col"))
        node_key = (row, col) if row is not None and col is not None else None
        merged_node = dict(node_lookup.get(node_key, {})) if node_key in node_lookup else {}
        merged_node.update(raw_node)

        visible_future_nodes: list[dict[str, Any]] = []
        reachable_positions: list[tuple[int, int]] = []
        initial_children = list(merged_node.get("children", []) or [])
        frontier = [
            (_int_or_none(child.get("row")), _int_or_none(child.get("col")))
            for child in initial_children
            if isinstance(child, dict)
        ]
        frontier = [(child_row, child_col) for child_row, child_col in frontier if child_row is not None and child_col is not None]
        visited: set[tuple[int, int]] = set()
        depth = 0
        while frontier and depth < future_depth:
            depth += 1
            labels = []
            positions: list[dict[str, Any]] = []
            next_frontier: list[tuple[int, int]] = []
            for child_key in frontier:
                if child_key in visited:
                    continue
                visited.add(child_key)
                reachable_positions.append(child_key)
                child_node = node_lookup.get(child_key, {})
                room_type = str(child_node.get("node_type", child_node.get("type", "")) or "")
                if room_type and room_type not in labels:
                    labels.append(room_type)
                positions.append({"row": child_key[0], "col": child_key[1], "room_type": room_type})
                for grandchild in list(child_node.get("children", []) or []):
                    if not isinstance(grandchild, dict):
                        continue
                    grandchild_row = _int_or_none(grandchild.get("row"))
                    grandchild_col = _int_or_none(grandchild.get("col"))
                    if grandchild_row is None or grandchild_col is None:
                        continue
                    next_frontier.append((grandchild_row, grandchild_col))
            visible_future_nodes.append({"depth": depth, "room_types": labels, "positions": positions})
            frontier = next_frontier

        nodes.append(
            MapNodeInfo(
                index=_int_or_none(merged_node.get("index")),
                row=row,
                col=col,
                room_type=str(merged_node.get("node_type", merged_node.get("type", "")) or ""),
                parent_positions=list(parent_lookup.get(node_key, [])) if node_key else [],
                child_positions=[
                    (_int_or_none(child.get("row")), _int_or_none(child.get("col")))
                    for child in list(merged_node.get("children", []) or [])
                    if isinstance(child, dict)
                    and _int_or_none(child.get("row")) is not None
                    and _int_or_none(child.get("col")) is not None
                ],
                reachable_positions=reachable_positions,
                visible_future_nodes=visible_future_nodes,
            )
        )
    return nodes


def build_shop_entries(state: dict[str, Any]) -> list[ShopEntryInfo]:
    shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
    if not shop.get("is_open"):
        return []

    entries: list[ShopEntryInfo] = []
    for item_kind, key in (("card", "cards"), ("relic", "relics"), ("potion", "potions")):
        raw_items = shop.get(key, []) if isinstance(shop.get(key), list) else []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            card = build_card_info(raw_item, default_action="buy_shop_item") if item_kind == "card" else None
            entries.append(
                ShopEntryInfo(
                    index=_int_or_none(raw_item.get("index")),
                    price=_int_or_none(raw_item.get("price")),
                    item_kind=item_kind,
                    label=str(raw_item.get("name", raw_item.get("label", item_kind)) or item_kind),
                    available=bool(raw_item.get("available", True)),
                    card=card,
                    metadata={"rarity": str(raw_item.get("rarity", "") or "")},
                )
            )

    removal = shop.get("card_removal", {}) if isinstance(shop.get("card_removal"), dict) else {}
    if removal:
        entries.append(
            ShopEntryInfo(
                index=_int_or_none(removal.get("index")),
                price=_int_or_none(removal.get("price")),
                item_kind="card_removal",
                label="删牌服务",
                available=bool(removal.get("available", False)),
                metadata={"action": "remove_card_at_shop"},
            )
        )
    return entries


def build_phase_snapshot(state: dict[str, Any]) -> PhaseSnapshot:
    phase = infer_phase(state)
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    deck = run.get("deck", []) if isinstance(run.get("deck"), list) else []
    snapshot = PhaseSnapshot(
        phase=phase,
        available_actions=build_available_actions(state),
        pending_choice=build_pending_choice(state),
        map_nodes=build_map_nodes(state) if phase == ScenePhase.MAP_CHOICE else [],
        shop_entries=build_shop_entries(state) if phase == ScenePhase.SHOP else [],
        metadata={
            "screen": str(state.get("screen", "UNKNOWN")),
            "floor": run.get("floor", state.get("floor")),
            "character_id": run.get("character_id"),
            "character_name": run.get("character_name"),
            "deck_size": len(deck),
        },
    )

    if phase == ScenePhase.CARD_REWARD:
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        raw_cards = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
        snapshot.cards = [build_card_info(card, default_action="choose_reward_card") for card in raw_cards if isinstance(card, dict)]
    elif phase == ScenePhase.COMBAT:
        snapshot.cards = build_combat_snapshot(state).cards
    elif phase == ScenePhase.CARD_SELECTION:
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        raw_cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
        snapshot.cards = [build_card_info(card, default_action="select_deck_card") for card in raw_cards if isinstance(card, dict)]

    return snapshot


__all__ = [
    "ActionSpec",
    "CardInfo",
    "ChoiceOption",
    "CombatSnapshot",
    "MapNodeInfo",
    "PendingChoice",
    "PhaseSnapshot",
    "ScenePhase",
    "ShopEntryInfo",
    "build_available_actions",
    "build_card_info",
    "build_combat_snapshot",
    "build_map_nodes",
    "build_pending_choice",
    "build_phase_snapshot",
    "build_shop_entries",
    "infer_phase",
]
