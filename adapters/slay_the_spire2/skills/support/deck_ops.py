from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from card_catalog import RuntimeCard, coerce_runtime_card, create_card


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        ":",
        ",",
        ".",
        "!",
        "?",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "`",
        "'",
        '"',
        "_",
        "-",
        "/",
        "\\",
        "+",
    ):
        text = text.replace(token, "")
    return text


def _state_character_pool(state: dict[str, Any]) -> str | None:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    raw_value = str(run.get("character_id", run.get("character_name", ""))).strip().lower()
    if not raw_value:
        return None
    if "ironclad" in raw_value or "战士" in raw_value or "warrior" in raw_value:
        return "ironclad"
    return raw_value


def _cards_equal(card: RuntimeCard, selector: Any) -> bool:
    if isinstance(selector, int):
        return False

    selector_key = _normalize_text(selector)
    if not selector_key:
        return False

    return selector_key in {
        _normalize_text(card.card_id),
        _normalize_text(card.name),
    }


@dataclass(slots=True)
class RuntimeDeck:
    cards: list[RuntimeCard] = field(default_factory=list)
    character_id: str = ""
    character_name: str = ""

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> RuntimeDeck:
        run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
        raw_cards = run.get("deck", []) if isinstance(run.get("deck"), list) else []
        pool = _state_character_pool(state)
        cards = [coerce_runtime_card(card, default_pool=pool) for card in raw_cards]
        return cls(
            cards=cards,
            character_id=str(run.get("character_id", "")).strip(),
            character_name=str(run.get("character_name", "")).strip(),
        )

    def _resolve_indexes(self, selectors: Any) -> list[int]:
        if selectors is None:
            return []

        if not isinstance(selectors, list):
            selectors = [selectors]

        resolved: list[int] = []
        used_indexes: set[int] = set()

        for selector in selectors:
            if isinstance(selector, int):
                if 0 <= selector < len(self.cards) and selector not in used_indexes:
                    resolved.append(selector)
                    used_indexes.add(selector)
                continue

            for index, card in enumerate(self.cards):
                if index in used_indexes:
                    continue
                if _cards_equal(card, selector):
                    resolved.append(index)
                    used_indexes.add(index)
                    break

        return sorted(resolved)

    def add_card(self, card: Any) -> RuntimeCard:
        runtime_card = coerce_runtime_card(card)
        self.cards.append(runtime_card)
        return runtime_card

    def remove_cards(self, selectors: Any) -> list[RuntimeCard]:
        removed: list[RuntimeCard] = []
        for index in reversed(self._resolve_indexes(selectors)):
            removed.append(self.cards.pop(index))
        removed.reverse()
        return removed

    def upgrade_card(self, selector: Any) -> RuntimeCard | None:
        indexes = self._resolve_indexes(selector)
        if not indexes:
            return None

        index = indexes[0]
        current = self.cards[index]
        if current.upgraded:
            return current

        upgraded = create_card(current.card_id or current.name, upgraded=True, pool=current.pool)
        if upgraded is None:
            upgraded = current.clone()
            upgraded.upgraded = True
        else:
            upgraded.name = current.name or upgraded.name
        self.cards[index] = upgraded
        return upgraded

    def transform_cards(self, selectors: Any, replacements: Any = None) -> dict[str, list[RuntimeCard]]:
        removed = self.remove_cards(selectors)
        added: list[RuntimeCard] = []
        if replacements is not None:
            raw_replacements = replacements if isinstance(replacements, list) else [replacements]
            for replacement in raw_replacements:
                added.append(self.add_card(replacement))
        return {"removed": removed, "added": added}

    def duplicate_card(self, selector: Any) -> RuntimeCard | None:
        indexes = self._resolve_indexes(selector)
        if not indexes:
            return None

        duplicate = self.cards[indexes[0]].clone()
        self.cards.append(duplicate)
        return duplicate

    def get_removable_cards(self) -> list[RuntimeCard]:
        return [card.clone() for card in self.cards if card.is_removable]

    def get_upgradable_cards(self) -> list[RuntimeCard]:
        return [
            card.clone()
            for card in self.cards
            if not card.upgraded and _normalize_text(card.card_type) not in {"status", "curse"}
        ]

    def get_basic_strike_defend_cards(self) -> list[RuntimeCard]:
        basic_names = {"strike", "defend"}
        results: list[RuntimeCard] = []
        for card in self.cards:
            normalized_name = _normalize_text(card.name)
            normalized_tags = {_normalize_text(tag) for tag in card.tags}
            if (
                any(token in normalized_name for token in basic_names)
                or normalized_tags.intersection(basic_names)
            ):
                results.append(card.clone())
        return results

    def summary(self) -> dict[str, Any]:
        counts = Counter(card.name or card.card_id for card in self.cards if card.name or card.card_id)
        return {
            "total_cards": len(self.cards),
            "unique_cards": len(counts),
            "counts": dict(sorted(counts.items())),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "character_id": self.character_id,
            "character_name": self.character_name,
            "cards": [card.to_dict() for card in self.cards],
            "summary": self.summary(),
        }


def build_runtime_deck(state: dict[str, Any]) -> RuntimeDeck:
    return RuntimeDeck.from_state(state)


__all__ = [
    "RuntimeDeck",
    "build_runtime_deck",
]
