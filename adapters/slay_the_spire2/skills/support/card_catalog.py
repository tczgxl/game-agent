from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any

from knowledge.reference_knowledge import get_all_card_references, lookup_card_reference


_UPGRADE_VAR_ALIASES = {
    "vulnerable_power": "vulnerable",
    "weak_power": "weak",
    "strength_power": "strength",
    "dexterity_power": "dexterity",
    "plating_power": "plating",
    "doom_power": "doom",
    "doom_threshold": "doom_base",
    "calcify_power": "calcify",
    "countdown_power": "countdown",
    "danse_macabre_power": "danse_macabre",
    "debilitate_power": "debilitate",
    "lethality_power": "lethality",
    "sic_em_power": "sic_em",
    "sleight_of_flesh_power": "sleight_of_flesh",
    "devour_life_power": "devour_life",
    "vigor_power": "vigor",
    "arsenal_power": "arsenal",
    "black_hole_power": "black_hole",
    "parry_power": "parry",
    "furnace_power": "furnace",
    "star_cost": "star_cost",
}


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


def _snake_case(value: str) -> str:
    text = re.sub(r"(?<!^)(?=[A-Z])", "_", str(value or "").strip())
    return re.sub(r"[^a-z0-9_]+", "_", text.lower()).strip("_")


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    match = re.search(r"-?\d+", str(value or ""))
    if not match:
        return None
    return int(match.group(0))


def _coerce_str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _copy_effect_vars(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _parse_cost(cost_text: Any) -> tuple[int | None, bool]:
    raw = str(cost_text or "").strip()
    if not raw:
        return None, False
    if raw.upper() == "X":
        return None, True
    return _int_or_none(raw), False


def _infer_is_removable(pool: str, keywords: list[str]) -> bool:
    normalized_pool = _normalize_text(pool)
    normalized_keywords = {_normalize_text(keyword) for keyword in keywords}
    if "eternal" in normalized_keywords:
        return False
    return normalized_pool != "token"


def _infer_can_be_generated_in_combat(pool: str, rarity: str) -> bool:
    normalized_pool = _normalize_text(pool)
    normalized_rarity = _normalize_text(rarity)
    return normalized_pool not in {"curse", "quest"} and normalized_rarity != "quest"


def _infer_can_be_generated_by_modifiers(pool: str, rarity: str) -> bool:
    normalized_pool = _normalize_text(pool)
    normalized_rarity = _normalize_text(rarity)
    return normalized_pool not in {"curse", "quest", "token"} and normalized_rarity != "quest"


@dataclass(slots=True)
class RuntimeCard:
    card_id: str = ""
    name: str = ""
    pool: str = ""
    cost: int | None = None
    has_x_cost: bool = False
    card_type: str = ""
    target_type: str = ""
    rarity: str = ""
    base_damage: int | None = None
    base_block: int | None = None
    upgraded: bool = False
    keywords: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    effect_vars: dict[str, Any] = field(default_factory=dict)
    effect_text: str = ""
    upgrade_text: str = ""
    enchantments: list[str] = field(default_factory=list)
    is_removable: bool = True
    can_be_generated_in_combat: bool = True
    can_be_generated_by_modifiers: bool = True

    def clone(self) -> RuntimeCard:
        return RuntimeCard(
            card_id=self.card_id,
            name=self.name,
            pool=self.pool,
            cost=self.cost,
            has_x_cost=self.has_x_cost,
            card_type=self.card_type,
            target_type=self.target_type,
            rarity=self.rarity,
            base_damage=self.base_damage,
            base_block=self.base_block,
            upgraded=self.upgraded,
            keywords=list(self.keywords),
            tags=list(self.tags),
            effect_vars=dict(self.effect_vars),
            effect_text=self.effect_text,
            upgrade_text=self.upgrade_text,
            enchantments=list(self.enchantments),
            is_removable=self.is_removable,
            can_be_generated_in_combat=self.can_be_generated_in_combat,
            can_be_generated_by_modifiers=self.can_be_generated_by_modifiers,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _build_base_card(reference: dict[str, Any]) -> RuntimeCard:
    cost, has_x_cost = _parse_cost(reference.get("cost"))
    pool = str(reference.get("pool", "")).strip()
    keywords = _coerce_str_list(reference.get("keywords"))
    rarity = str(reference.get("rarity", "")).strip()
    return RuntimeCard(
        card_id=str(reference.get("card_id", "")).strip(),
        name=str(reference.get("name", "")).strip(),
        pool=pool,
        cost=cost,
        has_x_cost=has_x_cost,
        card_type=str(reference.get("card_type", "")).strip(),
        target_type=str(reference.get("target", reference.get("target_type", ""))).strip(),
        rarity=rarity,
        base_damage=_int_or_none(reference.get("base_damage")),
        base_block=_int_or_none(reference.get("base_block")),
        upgraded=False,
        keywords=keywords,
        tags=_coerce_str_list(reference.get("tags")),
        effect_vars=_copy_effect_vars(reference.get("effect_vars")),
        effect_text=str(reference.get("effect", "")).strip(),
        upgrade_text=str(reference.get("upgrade_text", "")).strip(),
        is_removable=bool(reference.get("is_removable", _infer_is_removable(pool, keywords))),
        can_be_generated_in_combat=bool(
            reference.get(
                "can_be_generated_in_combat",
                _infer_can_be_generated_in_combat(pool, rarity),
            )
        ),
        can_be_generated_by_modifiers=bool(
            reference.get(
                "can_be_generated_by_modifiers",
                _infer_can_be_generated_by_modifiers(pool, rarity),
            )
        ),
    )


def _apply_upgrade(card: RuntimeCard) -> None:
    upgrade_text = str(card.upgrade_text or "").strip()
    if not upgrade_text or upgrade_text == "No upgrade changes":
        card.upgraded = True
        return

    for part in [item.strip() for item in upgrade_text.split(";") if item.strip()]:
        if part.startswith("Add "):
            keyword = _snake_case(part[4:])
            if keyword and keyword not in {_snake_case(item) for item in card.keywords}:
                card.keywords.append(keyword)
            continue

        if part.startswith("Remove "):
            keyword = _snake_case(part[7:])
            card.keywords = [item for item in card.keywords if _snake_case(item) != keyword]
            continue

        match = re.fullmatch(r"([A-Za-z][A-Za-z0-9]*)([+-]\d+)", part)
        if not match:
            continue

        field_name = _snake_case(match.group(1))
        field_name = _UPGRADE_VAR_ALIASES.get(field_name, field_name)
        delta = int(match.group(2))

        if field_name == "damage":
            card.base_damage = (card.base_damage or 0) + delta
        elif field_name == "block":
            card.base_block = (card.base_block or 0) + delta
        elif field_name == "cost":
            current_cost = 0 if card.cost is None else card.cost
            card.cost = current_cost + delta
        else:
            current_value = _int_or_none(card.effect_vars.get(field_name)) or 0
            card.effect_vars[field_name] = current_value + delta

    card.upgraded = True


def _build_placeholder_card(raw_card: Any) -> RuntimeCard:
    if isinstance(raw_card, dict):
        name = str(raw_card.get("name", raw_card.get("card_id", raw_card.get("id", "")))).strip()
        effect_text = str(
            raw_card.get(
                "effect_text",
                raw_card.get("effect", raw_card.get("description", raw_card.get("text", ""))),
            )
            or ""
        ).strip()
        return RuntimeCard(
            card_id=str(raw_card.get("card_id", raw_card.get("id", name))).strip(),
            name=name.rstrip("+").strip(),
            pool=str(raw_card.get("pool", "")).strip(),
            cost=_int_or_none(raw_card.get("cost", raw_card.get("energy_cost"))),
            has_x_cost=str(raw_card.get("cost", raw_card.get("energy_cost", ""))).strip().upper() == "X",
            card_type=str(raw_card.get("card_type", raw_card.get("type", ""))).strip(),
            target_type=str(raw_card.get("target_type", raw_card.get("target", ""))).strip(),
            rarity=str(raw_card.get("rarity", "")).strip(),
            base_damage=_int_or_none(raw_card.get("base_damage", raw_card.get("damage"))),
            base_block=_int_or_none(raw_card.get("base_block", raw_card.get("block"))),
            upgraded=bool(raw_card.get("upgraded", False)) or name.endswith("+"),
            keywords=_coerce_str_list(raw_card.get("keywords")),
            tags=_coerce_str_list(raw_card.get("tags")),
            effect_vars=_copy_effect_vars(raw_card.get("effect_vars")),
            effect_text=effect_text,
            enchantments=_coerce_str_list(raw_card.get("enchantments")),
            is_removable=bool(raw_card.get("is_removable", True)),
            can_be_generated_in_combat=bool(raw_card.get("can_be_generated_in_combat", True)),
            can_be_generated_by_modifiers=bool(raw_card.get("can_be_generated_by_modifiers", True)),
        )

    text = str(raw_card or "").strip()
    return RuntimeCard(card_id=text.rstrip("+").strip(), name=text.rstrip("+").strip(), upgraded=text.endswith("+"))


def create_card(card_id_or_name: Any, upgraded: bool = False, pool: str | None = None) -> RuntimeCard | None:
    reference = lookup_card_reference(card_id_or_name, pool=pool)
    if not reference:
        return None

    card = _build_base_card(reference)
    if upgraded:
        _apply_upgrade(card)
    return card


def coerce_runtime_card(raw_card: Any, default_pool: str | None = None) -> RuntimeCard:
    if isinstance(raw_card, RuntimeCard):
        return raw_card.clone()

    upgraded = False
    pool = default_pool
    identifier = raw_card
    if isinstance(raw_card, dict):
        name = str(raw_card.get("name", "")).strip()
        identifier = raw_card.get("card_id") or raw_card.get("id") or name
        upgraded = bool(raw_card.get("upgraded", False)) or name.endswith("+")
        pool = str(raw_card.get("pool", default_pool or "")).strip() or default_pool
    elif isinstance(raw_card, str):
        upgraded = raw_card.strip().endswith("+")
        identifier = raw_card.strip().rstrip("+").strip()

    card = create_card(identifier, upgraded=upgraded, pool=pool)
    if card is None:
        card = _build_placeholder_card(raw_card)

    if not isinstance(raw_card, dict):
        return card

    name = str(raw_card.get("name", "")).strip()
    if name:
        card.name = name.rstrip("+").strip()
    if raw_card.get("card_id"):
        card.card_id = str(raw_card.get("card_id")).strip()
    elif raw_card.get("id"):
        card.card_id = str(raw_card.get("id")).strip()

    raw_cost = raw_card.get("cost", raw_card.get("energy_cost"))
    if raw_cost is not None:
        card.cost = _int_or_none(raw_cost)
        card.has_x_cost = str(raw_cost).strip().upper() == "X"

    if raw_card.get("card_type") or raw_card.get("type"):
        card.card_type = str(raw_card.get("card_type", raw_card.get("type", ""))).strip()
    if raw_card.get("target_type") or raw_card.get("target"):
        card.target_type = str(raw_card.get("target_type", raw_card.get("target", ""))).strip()
    if raw_card.get("rarity"):
        card.rarity = str(raw_card.get("rarity", "")).strip()

    raw_damage = raw_card.get("base_damage", raw_card.get("damage"))
    if raw_damage is not None:
        card.base_damage = _int_or_none(raw_damage)
    raw_block = raw_card.get("base_block", raw_card.get("block"))
    if raw_block is not None:
        card.base_block = _int_or_none(raw_block)

    if isinstance(raw_card.get("keywords"), list):
        card.keywords = _coerce_str_list(raw_card.get("keywords"))
    if isinstance(raw_card.get("tags"), list):
        card.tags = _coerce_str_list(raw_card.get("tags"))
    if isinstance(raw_card.get("effect_vars"), dict):
        card.effect_vars.update(_copy_effect_vars(raw_card.get("effect_vars")))
    if isinstance(raw_card.get("enchantments"), list):
        card.enchantments = _coerce_str_list(raw_card.get("enchantments"))
    raw_effect_text = str(
        raw_card.get(
            "effect_text",
            raw_card.get("effect", raw_card.get("description", raw_card.get("text", ""))),
        )
        or ""
    ).strip()
    if raw_effect_text:
        card.effect_text = raw_effect_text

    for field_name in (
        "is_removable",
        "can_be_generated_in_combat",
        "can_be_generated_by_modifiers",
    ):
        if isinstance(raw_card.get(field_name), bool):
            setattr(card, field_name, bool(raw_card.get(field_name)))

    card.upgraded = upgraded or card.upgraded
    return card


def get_card_catalog(pool: str | None = None) -> dict[str, RuntimeCard]:
    catalog: dict[str, RuntimeCard] = {}
    for reference in get_all_card_references():
        if pool and _normalize_text(reference.get("pool")) != _normalize_text(pool):
            continue
        card = create_card(reference.get("card_id") or reference.get("name"), pool=pool)
        if not card:
            continue
        key = card.card_id or card.name
        if key:
            catalog[key] = card
    return catalog


def query_card_catalog(
    *,
    pool: str | None = None,
    rarity: str | None = None,
    card_type: str | None = None,
    keyword: str | None = None,
    removable: bool | None = None,
    upgradable: bool | None = None,
) -> list[RuntimeCard]:
    results: list[RuntimeCard] = []
    keyword_key = _normalize_text(keyword)
    rarity_key = _normalize_text(rarity)
    card_type_key = _normalize_text(card_type)

    for card in get_card_catalog(pool).values():
        if rarity and _normalize_text(card.rarity) != rarity_key:
            continue
        if card_type and _normalize_text(card.card_type) != card_type_key:
            continue
        if keyword and keyword_key not in {_normalize_text(item) for item in card.keywords}:
            continue
        if removable is not None and bool(card.is_removable) != removable:
            continue
        if upgradable is not None:
            is_upgradable = bool(card.upgrade_text) and card.upgrade_text != "No upgrade changes"
            if is_upgradable != upgradable:
                continue
        results.append(card.clone())
    return results


__all__ = [
    "RuntimeCard",
    "coerce_runtime_card",
    "create_card",
    "get_card_catalog",
    "query_card_catalog",
]
