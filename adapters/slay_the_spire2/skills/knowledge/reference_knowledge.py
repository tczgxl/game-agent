from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any


GAME_KNOWLEDGE_DIR = Path("docs") / "game-knowledge"
MODERN_DOCS_DIR = Path("docs")
REFERENCE_ENV_VAR = "STS2_REFERENCE_ROOT"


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


def _candidate_roots() -> list[Path]:
    seen: set[Path] = set()
    candidates: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.expanduser().resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        candidates.append(resolved)

    env_path = str(os.getenv(REFERENCE_ENV_VAR, "")).strip()
    if env_path:
        add(Path(env_path))

    project_root = Path(__file__).resolve().parents[4]
    desktop_root = project_root.parent
    add(desktop_root / "sts2-rl-agent-main")
    add(Path.home() / "Desktop" / "sts2-rl-agent-main")
    add(desktop_root / "STS2-Agent-main")
    add(Path.home() / "Desktop" / "STS2-Agent-main")
    return candidates


def _has_reference_docs(root: Path) -> bool:
    modern_paths = (
        root / MODERN_DOCS_DIR / "CARDS_REFERENCE.md",
        root / MODERN_DOCS_DIR / "MONSTERS_REFERENCE.md",
        root / MODERN_DOCS_DIR / "RELICS_REFERENCE.md",
        root / MODERN_DOCS_DIR / "POWERS_REFERENCE.md",
    )
    legacy_paths = (
        root / GAME_KNOWLEDGE_DIR / "cards.md",
        root / GAME_KNOWLEDGE_DIR / "monsters.md",
    )
    return any(path.exists() for path in (*modern_paths, *legacy_paths))


@lru_cache(maxsize=1)
def get_reference_root() -> Path | None:
    for candidate in _candidate_roots():
        if _has_reference_docs(candidate):
            return candidate
    return None


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _parse_markdown_table(path: Path) -> list[dict[str, str]]:
    text = _read_text(path)
    if not text:
        return []

    rows: list[dict[str, str]] = []
    headers: list[str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or line.count("|") < 2:
            continue

        values = [part.strip() for part in line.strip("|").split("|")]
        if not values:
            continue

        if headers is None:
            headers = values
            continue

        if all(set(value) <= {"-", " "} for value in values):
            continue

        if len(values) != len(headers):
            continue

        rows.append(dict(zip(headers, values)))
    return rows


def _modern_doc_path(filename: str) -> Path | None:
    root = get_reference_root()
    if not root:
        return None
    path = root / MODERN_DOCS_DIR / filename
    return path if path.exists() else None


def _legacy_doc_path(filename: str) -> Path | None:
    root = get_reference_root()
    if not root:
        return None
    path = root / GAME_KNOWLEDGE_DIR / filename
    return path if path.exists() else None


def _split_heading_entries(text: str) -> list[str]:
    if not text:
        return []
    return re.split(r"^### ", text, flags=re.MULTILINE)[1:]


def _parse_bulleted_fields(entry_text: str) -> tuple[str, dict[str, str]]:
    lines = [line.rstrip() for line in entry_text.splitlines() if line.strip()]
    if not lines:
        return "", {}

    name = lines[0].strip()
    fields: dict[str, str] = {}
    for line in lines[1:]:
        match = re.match(r"-\s+\*\*(.+?):\*\*\s*(.*)", line)
        if not match:
            match = re.match(r"-\s+([A-Za-z][A-Za-z0-9 /()_+-]*):\s*(.*)", line)
        if not match:
            continue
        fields[match.group(1).strip()] = match.group(2).strip()
    return name, fields


def _parse_csv_field(text: Any) -> list[str]:
    raw = str(text or "").strip()
    if not raw or raw.lower() == "none":
        return []
    return [item.strip() for item in raw.split(",") if item.strip() and item.strip().lower() != "none"]


def _parse_vars_text(text: Any) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw or raw.lower() == "none":
        return {}

    parsed: dict[str, Any] = {}
    for key, value in re.findall(r"([A-Za-z][A-Za-z0-9]*):\s*([^,}]+)", raw):
        normalized_key = _snake_case(key)
        value_text = value.strip()
        if re.fullmatch(r"-?\d+", value_text):
            parsed[normalized_key] = int(value_text)
        else:
            parsed[normalized_key] = value_text
    return parsed


def _int_value(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    match = re.search(r"-?\d+", str(value or ""))
    if not match:
        return None
    return int(match.group(0))


def _short_name_aliases(name: str) -> list[str]:
    raw = str(name or "").strip()
    if not raw:
        return []

    aliases = {raw}
    lower_name = raw.lower()
    for suffix in ("ironclad", "silent", "defect", "necrobinder", "regent"):
        if lower_name.endswith(suffix):
            aliases.add(raw[: len(raw) - len(suffix)].strip())
    return [alias for alias in aliases if alias]


def _card_reference_keys(entry: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    for raw_key in (entry.get("card_id"), entry.get("name")):
        if not raw_key:
            continue
        keys.append(str(raw_key))
        keys.extend(_short_name_aliases(str(raw_key)))
    return list(dict.fromkeys(key for key in keys if key))


@lru_cache(maxsize=1)
def _legacy_card_entries() -> list[dict[str, Any]]:
    path = _legacy_doc_path("cards.md")
    if not path:
        return []

    entries: list[dict[str, Any]] = []
    for row in _parse_markdown_table(path):
        name = str(row.get("Name", "")).strip()
        if not name:
            continue

        effect_vars = _parse_vars_text(row.get("Vars", ""))
        entries.append(
            {
                "name": name,
                "card_id": str(row.get("Id", "")).strip() or str(row.get("ID", "")).strip(),
                "pool": str(row.get("Pool", "")).strip().lower() or str(row.get("Color", "")).strip().lower(),
                "cost": str(row.get("Cost", "")).strip(),
                "card_type": str(row.get("Type", "")).strip(),
                "rarity": str(row.get("Rarity", "")).strip(),
                "target": str(row.get("Target", "")).strip(),
                "keywords": _parse_csv_field(row.get("Keywords", "")),
                "tags": _parse_csv_field(row.get("Tags", "")),
                "vars_text": str(row.get("Vars", "")).strip(),
                "effect": str(row.get("Effect", "")).strip(),
                "upgrade_text": str(row.get("Upgrade", "")).strip(),
                "effect_vars": effect_vars,
                "base_damage": _int_value(effect_vars.get("damage")),
                "base_block": _int_value(effect_vars.get("block")),
            }
        )
    return entries


@lru_cache(maxsize=1)
def _modern_card_entries() -> list[dict[str, Any]]:
    path = _modern_doc_path("CARDS_REFERENCE.md")
    if not path:
        return []

    text = _read_text(path)
    entries: list[dict[str, Any]] = []
    for entry_text in _split_heading_entries(text):
        name, fields = _parse_bulleted_fields(entry_text)
        card_id = str(fields.get("ID", "")).strip()
        if not name or not card_id:
            continue

        effect_vars = _parse_vars_text(fields.get("Vars", ""))
        entries.append(
            {
                "name": name,
                "card_id": card_id,
                "pool": str(fields.get("Color", "")).strip().lower(),
                "cost": str(fields.get("Cost", "")).strip(),
                "card_type": str(fields.get("Type", "")).strip(),
                "rarity": str(fields.get("Rarity", "")).strip(),
                "target": str(fields.get("Target", "")).strip(),
                "keywords": _parse_csv_field(fields.get("Keywords", "")),
                "tags": _parse_csv_field(fields.get("Tags", "")),
                "vars_text": str(fields.get("Vars", "")).strip(),
                "effect": str(fields.get("Effect", "")).strip(),
                "upgrade_text": str(fields.get("Upgrade", "")).strip(),
                "special": str(fields.get("Special", "")).strip(),
                "effect_vars": effect_vars,
                "base_damage": _int_value(effect_vars.get("damage")),
                "base_block": _int_value(effect_vars.get("block")),
            }
        )
    return entries


def _unique_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        unique_key = _normalize_text(entry.get("card_id") or entry.get("name"))
        if not unique_key or unique_key in seen:
            continue
        seen.add(unique_key)
        deduped.append(dict(entry))
    return deduped


@lru_cache(maxsize=1)
def get_all_card_references() -> tuple[dict[str, Any], ...]:
    modern_entries = _modern_card_entries()
    if modern_entries:
        entries = modern_entries
    else:
        entries = _legacy_card_entries()
    return tuple(_unique_entries(entries))


@lru_cache(maxsize=1)
def _card_index() -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for entry in get_all_card_references():
        for key in _card_reference_keys(entry):
            normalized = _normalize_text(key)
            if normalized and normalized not in index:
                index[normalized] = dict(entry)
    return index


@lru_cache(maxsize=1)
def _legacy_card_behavior_index() -> dict[str, dict[str, Any]]:
    path = _legacy_doc_path("card-behaviors.md")
    if not path:
        return {}

    index: dict[str, dict[str, Any]] = {}
    for row in _parse_markdown_table(path):
        name = str(row.get("Name", "")).strip()
        if not name:
            continue
        entry = {
            "name": name,
            "vars": str(row.get("Vars", "")).strip(),
            "commands": str(row.get("OnPlay", row.get("Commands", ""))).strip(),
            "upgrades": str(row.get("OnUpgrade", row.get("Upgrades", ""))).strip(),
        }
        index[_normalize_text(name)] = entry
    return index


@lru_cache(maxsize=1)
def _card_behavior_index() -> dict[str, dict[str, Any]]:
    index = dict(_legacy_card_behavior_index())
    for entry in get_all_card_references():
        payload = {
            "name": str(entry.get("name", "")).strip(),
            "vars": str(entry.get("vars_text", "")).strip(),
            "commands": str(entry.get("effect", "")).strip(),
            "upgrades": str(entry.get("upgrade_text", "")).strip(),
        }
        for key in _card_reference_keys(entry):
            normalized = _normalize_text(key)
            if normalized and normalized not in index:
                index[normalized] = payload
    return index


def _parse_hp_text(text: Any) -> tuple[int | None, int | None]:
    raw = str(text or "").strip()
    if not raw:
        return None, None

    normal_text = raw.split("(ascension", 1)[0].strip()
    match = re.search(r"(\d+)(?:-(\d+))?", normal_text)
    if not match:
        return None, None
    min_hp = int(match.group(1))
    max_hp = int(match.group(2) or match.group(1))
    return min_hp, max_hp


@lru_cache(maxsize=1)
def _legacy_monster_index() -> dict[str, dict[str, Any]]:
    path = _legacy_doc_path("monsters.md")
    if not path:
        return {}

    index: dict[str, dict[str, Any]] = {}
    for row in _parse_markdown_table(path):
        name = str(row.get("Name", "")).strip()
        if not name:
            continue
        entry = {
            "name": name,
            "monster_id": str(row.get("Id", row.get("ID", ""))).strip(),
            "min_hp": str(row.get("MinHp", "")).strip(),
            "max_hp": str(row.get("MaxHp", "")).strip(),
        }
        index[_normalize_text(name)] = entry
    return index


@lru_cache(maxsize=1)
def _modern_monster_index() -> dict[str, dict[str, Any]]:
    path = _modern_doc_path("MONSTERS_REFERENCE.md")
    if not path:
        return {}

    text = _read_text(path)
    index: dict[str, dict[str, Any]] = {}
    for entry_text in _split_heading_entries(text):
        name, fields = _parse_bulleted_fields(entry_text)
        monster_id = str(fields.get("ID", "")).strip()
        if not name or not monster_id:
            continue

        min_hp, max_hp = _parse_hp_text(fields.get("HP", ""))
        entry = {
            "name": name,
            "monster_id": monster_id,
            "monster_type": str(fields.get("Type", "")).strip(),
            "min_hp": min_hp,
            "max_hp": max_hp,
            "hp_text": str(fields.get("HP", "")).strip(),
            "damage_values": str(fields.get("Damage Values", "")).strip(),
            "block_values": str(fields.get("Block Values", "")).strip(),
        }
        for key in (name, monster_id):
            normalized = _normalize_text(key)
            if normalized and normalized not in index:
                index[normalized] = dict(entry)
    return index


@lru_cache(maxsize=1)
def _monster_index() -> dict[str, dict[str, Any]]:
    if _modern_monster_index():
        return _modern_monster_index()
    return _legacy_monster_index()


@lru_cache(maxsize=1)
def _event_index() -> dict[str, dict[str, Any]]:
    path = _legacy_doc_path("events.md")
    if not path:
        return {}

    index: dict[str, dict[str, Any]] = {}
    for row in _parse_markdown_table(path):
        name = str(row.get("Name", "")).strip()
        if not name:
            continue

        entry = {
            "name": name,
            "base_type": str(row.get("BaseType", "")).strip(),
        }
        index[_normalize_text(name)] = entry
    return index


def lookup_card_reference(card_id_or_name: Any, pool: str | None = None) -> dict[str, Any] | None:
    key = _normalize_text(card_id_or_name)
    if not key:
        return None

    entry = _card_index().get(key)
    if not entry:
        return None
    if pool and _normalize_text(entry.get("pool")) != _normalize_text(pool):
        return None
    return dict(entry)


def lookup_card_behavior_reference(card_id_or_name: Any) -> dict[str, Any] | None:
    key = _normalize_text(card_id_or_name)
    if not key:
        return None
    entry = _card_behavior_index().get(key)
    return dict(entry) if entry else None


def lookup_monster_reference(enemy_id_or_name: Any) -> dict[str, Any] | None:
    key = _normalize_text(enemy_id_or_name)
    if not key:
        return None
    entry = _monster_index().get(key)
    return dict(entry) if entry else None


def lookup_event_reference(event_id_or_name: Any) -> dict[str, Any] | None:
    key = _normalize_text(event_id_or_name)
    if not key:
        return None
    entry = _event_index().get(key)
    return dict(entry) if entry else None


__all__ = [
    "REFERENCE_ENV_VAR",
    "get_all_card_references",
    "get_reference_root",
    "lookup_card_behavior_reference",
    "lookup_card_reference",
    "lookup_event_reference",
    "lookup_monster_reference",
]
