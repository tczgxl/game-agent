from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from deck_ops import build_runtime_deck
from map_support import build_analysis_map_nodes
from runtime_models import ScenePhase, build_combat_snapshot, build_phase_snapshot, infer_phase


def _serialize_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _serialize_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize_payload(item) for item in value]
    if isinstance(value, tuple):
        return [_serialize_payload(item) for item in value]
    return value


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "_", "-", "/", "\\", ":", ",", ".", "!", "?", "+"):
        text = text.replace(token, "")
    return text


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _common_payload(state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    snapshot = build_phase_snapshot(state).to_dict()
    deck_state = build_runtime_deck(state).to_dict()
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    common = {
        "phase": snapshot.get("phase", ScenePhase.UNKNOWN.value),
        "screen": str(state.get("screen", "UNKNOWN")),
        "floor": _int_or_none(run.get("floor", state.get("floor"))),
        "character_id": str(run.get("character_id", "") or ""),
        "character_name": str(run.get("character_name", "") or ""),
        "available_actions": list(snapshot.get("available_actions", []) or []),
        "pending_choice": snapshot.get("pending_choice"),
        "deck_summary": dict(deck_state.get("summary", {}) or {}),
        "metadata": dict(snapshot.get("metadata", {}) or {}),
    }
    return common, snapshot, deck_state, run


def _selection_kind(prompt: Any) -> str:
    text = _normalize_text(prompt)
    if any(keyword in text for keyword in ("remove", "purge", "删除", "删牌", "移除")):
        return "remove"
    if any(keyword in text for keyword in ("upgrade", "smith", "强化", "升级", "enchant")):
        return "upgrade"
    if any(keyword in text for keyword in ("transform", "变形", "变化", "转换")):
        return "transform"
    if any(keyword in text for keyword in ("duplicate", "copy", "复制")):
        return "duplicate"
    return "choose"


@dataclass(slots=True)
class SceneBaseState:
    phase: str
    screen: str
    floor: int | None = None
    character_id: str = ""
    character_name: str = ""
    available_actions: list[dict[str, Any]] = field(default_factory=list)
    pending_choice: dict[str, Any] | None = None
    deck_summary: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize_payload(asdict(self))


@dataclass(slots=True)
class RewardSceneState(SceneBaseState):
    cards: list[dict[str, Any]] = field(default_factory=list)
    skip_available: bool = False
    reward_count: int = 0
    rewards: list[dict[str, Any]] = field(default_factory=list)
    alternatives: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class SelectionSceneState(SceneBaseState):
    prompt: str = ""
    selection_kind: str = "choose"
    cards: list[dict[str, Any]] = field(default_factory=list)
    allow_skip: bool = False
    min_count: int = 1
    max_count: int = 1


@dataclass(slots=True)
class EventSceneState(SceneBaseState):
    event_name: str = ""
    description: str = ""
    options: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class ShopSceneState(SceneBaseState):
    gold: int | None = None
    entries: list[dict[str, Any]] = field(default_factory=list)
    cards: list[dict[str, Any]] = field(default_factory=list)
    relics: list[dict[str, Any]] = field(default_factory=list)
    potions: list[dict[str, Any]] = field(default_factory=list)
    removal: dict[str, Any] | None = None
    affordable_entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class MapSceneState(SceneBaseState):
    available_nodes: list[dict[str, Any]] = field(default_factory=list)
    analysis_nodes: list[dict[str, Any]] = field(default_factory=list)
    node_count: int = 0


@dataclass(slots=True)
class CombatSceneState(SceneBaseState):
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


def build_reward_scene_state(state: dict[str, Any]) -> RewardSceneState:
    common, snapshot, _, _ = _common_payload(state)
    reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
    actions = {str(item.get("action_name", "")).strip() for item in list(common["available_actions"]) if isinstance(item, dict)}
    return RewardSceneState(
        **common,
        cards=list(snapshot.get("cards", []) or []),
        skip_available="skip_reward_cards" in actions,
        reward_count=len(list(snapshot.get("cards", []) or [])),
        rewards=list(reward.get("rewards", []) or []),
        alternatives=list(reward.get("alternatives", []) or []),
    )


def build_selection_scene_state(state: dict[str, Any]) -> SelectionSceneState:
    common, snapshot, _, _ = _common_payload(state)
    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    prompt = str(selection.get("prompt", "") or "")
    pending_choice = common.get("pending_choice") if isinstance(common.get("pending_choice"), dict) else {}
    return SelectionSceneState(
        **common,
        prompt=prompt,
        selection_kind=_selection_kind(prompt),
        cards=list(snapshot.get("cards", []) or []),
        allow_skip=bool(pending_choice.get("allow_skip", False)),
        min_count=_int_or_none(pending_choice.get("min_count")) or 1,
        max_count=_int_or_none(pending_choice.get("max_count")) or 1,
    )


def build_event_scene_state(state: dict[str, Any]) -> EventSceneState:
    common, _, _, _ = _common_payload(state)
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    pending_choice = common.get("pending_choice") if isinstance(common.get("pending_choice"), dict) else {}
    options = list(pending_choice.get("options", []) or [])
    return EventSceneState(
        **common,
        event_name=str(event.get("title", "") or ""),
        description=str(event.get("description", "") or ""),
        options=options,
    )


def build_shop_scene_state(state: dict[str, Any]) -> ShopSceneState:
    common, snapshot, _, run = _common_payload(state)
    entries = list(snapshot.get("shop_entries", []) or [])
    cards = [entry for entry in entries if str(entry.get("item_kind", "")) == "card"]
    relics = [entry for entry in entries if str(entry.get("item_kind", "")) == "relic"]
    potions = [entry for entry in entries if str(entry.get("item_kind", "")) == "potion"]
    removal = next((entry for entry in entries if str(entry.get("item_kind", "")) == "card_removal"), None)
    gold = _int_or_none(run.get("gold"))
    affordable_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(gold, int)
        and isinstance(_int_or_none(entry.get("price")), int)
        and _int_or_none(entry.get("price")) <= gold
        and bool(entry.get("available", True))
    ]
    return ShopSceneState(
        **common,
        gold=gold,
        entries=entries,
        cards=cards,
        relics=relics,
        potions=potions,
        removal=removal,
        affordable_entries=affordable_entries,
    )


def build_map_scene_state(state: dict[str, Any]) -> MapSceneState:
    common, snapshot, _, _ = _common_payload(state)
    available_nodes = list(snapshot.get("map_nodes", []) or [])
    analysis_nodes = build_analysis_map_nodes(state)
    return MapSceneState(
        **common,
        available_nodes=available_nodes,
        analysis_nodes=analysis_nodes,
        node_count=len(available_nodes),
    )


def build_combat_scene_state(state: dict[str, Any]) -> CombatSceneState:
    common, _, _, _ = _common_payload(state)
    combat_snapshot = build_combat_snapshot(state).to_dict()
    return CombatSceneState(
        **common,
        player=dict(combat_snapshot.get("player", {}) or {}),
        hand=list(combat_snapshot.get("hand", []) or []),
        playable_cards=list(combat_snapshot.get("playable_cards", []) or []),
        enemies=list(combat_snapshot.get("enemies", []) or []),
        turn=_int_or_none(combat_snapshot.get("turn")),
        current_hp=_int_or_none(combat_snapshot.get("current_hp")),
        max_hp=_int_or_none(combat_snapshot.get("max_hp")),
        energy=_int_or_none(combat_snapshot.get("energy")),
        max_energy=_int_or_none(combat_snapshot.get("max_energy")),
        block=_int_or_none(combat_snapshot.get("block")),
        incoming_damage=int(combat_snapshot.get("incoming_damage", 0) or 0),
        relics=[str(item).strip() for item in list(combat_snapshot.get("relics", []) or []) if str(item).strip()],
        piles={
            key: _int_or_none(value) or 0
            for key, value in dict(combat_snapshot.get("piles", {}) or {}).items()
        },
    )


def build_structured_scene_state(state: dict[str, Any]) -> dict[str, Any]:
    phase = infer_phase(state)
    if phase == ScenePhase.CARD_REWARD:
        return build_reward_scene_state(state).to_dict()
    if phase == ScenePhase.CARD_SELECTION:
        return build_selection_scene_state(state).to_dict()
    if phase == ScenePhase.EVENT:
        return build_event_scene_state(state).to_dict()
    if phase == ScenePhase.SHOP:
        return build_shop_scene_state(state).to_dict()
    if phase == ScenePhase.MAP_CHOICE:
        return build_map_scene_state(state).to_dict()
    if phase == ScenePhase.COMBAT:
        return build_combat_scene_state(state).to_dict()
    common, _, _, _ = _common_payload(state)
    return SceneBaseState(**common).to_dict()


def build_shop_analysis_input(state: dict[str, Any]) -> dict[str, Any]:
    scene = build_shop_scene_state(state).to_dict()
    cards = []
    for entry in list(scene.get("cards", []) or []):
        card = dict(entry.get("card", {}) or {})
        card["name"] = str(entry.get("label", card.get("name", "")) or "")
        card["price"] = entry.get("price")
        card["index"] = entry.get("index")
        cards.append(card)

    relics = []
    potions = []
    for entry in list(scene.get("relics", []) or []):
        relics.append(
            {
                "name": str(entry.get("label", "") or ""),
                "price": entry.get("price"),
                "index": entry.get("index"),
                "rarity": str((entry.get("metadata", {}) or {}).get("rarity", "") or ""),
            }
        )
    for entry in list(scene.get("potions", []) or []):
        potions.append(
            {
                "name": str(entry.get("label", "") or ""),
                "price": entry.get("price"),
                "index": entry.get("index"),
                "rarity": str((entry.get("metadata", {}) or {}).get("rarity", "") or ""),
            }
        )

    removal = dict(scene.get("removal", {}) or {})
    return {
        "cards": cards,
        "relics": relics,
        "potions": potions,
        "card_removal": {
            "available": bool(removal.get("available", False)),
            "price": removal.get("price"),
            "index": removal.get("index"),
        } if removal else {},
    }


def build_reward_analysis_cards(state: dict[str, Any]) -> list[dict[str, Any]]:
    return list(build_reward_scene_state(state).to_dict().get("cards", []) or [])


def build_selection_analysis_cards(state: dict[str, Any]) -> list[dict[str, Any]]:
    return list(build_selection_scene_state(state).to_dict().get("cards", []) or [])


def build_map_analysis_nodes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return list(build_map_scene_state(state).to_dict().get("analysis_nodes", []) or [])


__all__ = [
    "build_combat_scene_state",
    "build_event_scene_state",
    "build_map_analysis_nodes",
    "build_map_scene_state",
    "build_reward_analysis_cards",
    "build_reward_scene_state",
    "build_selection_analysis_cards",
    "build_selection_scene_state",
    "build_shop_analysis_input",
    "build_shop_scene_state",
    "build_structured_scene_state",
]
