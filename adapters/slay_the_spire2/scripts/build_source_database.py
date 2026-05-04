#!/usr/bin/env python3
"""Build a source-derived STS2 knowledge database."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402


SOURCE_REPO_ENV_VAR = "STS2_SOURCE_ROOT"
DEFAULT_OUTPUT_DB = Path(project_config.get_adapter_runtime_dir(str(ADAPTER_DIR), create=True)) / "source_knowledge.sqlite"


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _slugify(value: str) -> str:
    text = re.sub(r"(?<!^)(?=[A-Z])", "_", str(value or "").strip())
    text = re.sub(r"[^A-Za-z0-9_]+", "_", text)
    return text.strip("_").lower()


def _findall_sorted(pattern: str, text: str) -> list[str]:
    return sorted({match for match in re.findall(pattern, text, flags=re.MULTILINE | re.DOTALL)})


def _extract_base_args(text: str) -> list[str]:
    match = re.search(r"base\(([^)]*)\)", text, flags=re.MULTILINE | re.DOTALL)
    if not match:
        return []
    return [part.strip() for part in match.group(1).split(",") if part.strip()]


def _extract_ctor_enum_arg(text: str, enum_name: str) -> str | None:
    for arg in _extract_base_args(text):
        match = re.search(rf"{re.escape(enum_name)}\.(\w+)", arg)
        if match:
            return match.group(1)
    return None


def _extract_ctor_int_arg(text: str) -> int | None:
    for arg in _extract_base_args(text):
        if re.fullmatch(r"-?\d+", arg):
            return int(arg)
    return None


def _extract_override_expr(text: str, property_name: str) -> str | None:
    match = re.search(
        rf"public\s+override\s+[A-Za-z0-9_<>, ?]+\s+{re.escape(property_name)}\s*=>\s*(.+?);",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    return " ".join(match.group(1).split()) if match else None


def _extract_override_enum(text: str, property_name: str, enum_name: str) -> str | None:
    match = re.search(
        rf"public\s+override\s+{re.escape(enum_name)}\s+{re.escape(property_name)}\s*=>\s*{re.escape(enum_name)}\.(\w+)\s*;",
        text,
        flags=re.MULTILINE,
    )
    return match.group(1) if match else None


def _extract_override_bool(text: str, property_name: str) -> bool | None:
    match = re.search(
        rf"public\s+override\s+bool\s+{re.escape(property_name)}\s*=>\s*(true|false)\s*;",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    return None if not match else match.group(1).lower() == "true"


def _extract_dynamic_var_types(text: str) -> list[str]:
    return _findall_sorted(r"new\s+(\w+Var)(?:<[^>]+>)?\b", text)


def _extract_power_refs(text: str) -> list[str]:
    refs = set()
    for pattern in (
        r"PowerCmd\.Apply<(\w+)>",
        r"PowerCmd\.Stack<(\w+)>",
        r"PowerVar<(\w+)>",
        r"HoverTipFactory\.FromPower<(\w+)>",
        r"ModelDb\.Power<(\w+)>\(\)",
    ):
        refs.update(re.findall(pattern, text))
    return sorted(refs)


def _extract_command_refs(text: str, prefixes: tuple[str, ...]) -> list[str]:
    refs: set[str] = set()
    for prefix in prefixes:
        refs.update(re.findall(rf"{re.escape(prefix)}\.(\w+)", text))
    return sorted(refs)


def _extract_card_payload(text: str) -> dict[str, Any]:
    cost_expr = (
        _extract_override_expr(text, "Cost")
        or _extract_override_expr(text, "BaseCost")
        or _extract_override_expr(text, "EnergyCost")
    )
    cost = int(cost_expr) if cost_expr and re.fullmatch(r"-?\d+", cost_expr) else _extract_ctor_int_arg(text)
    if cost is not None and not cost_expr:
        cost_expr = str(cost)
    return {
        "cost": cost,
        "cost_expr": cost_expr,
        "card_type": _extract_override_enum(text, "Type", "CardType") or _extract_ctor_enum_arg(text, "CardType"),
        "rarity": _extract_override_enum(text, "Rarity", "CardRarity") or _extract_ctor_enum_arg(text, "CardRarity"),
        "target_type": _extract_override_enum(text, "TargetType", "TargetType") or _extract_ctor_enum_arg(text, "TargetType"),
        "base_damage_expr": _extract_override_expr(text, "Damage") or _extract_override_expr(text, "BaseDamage"),
        "base_block_expr": _extract_override_expr(text, "Block") or _extract_override_expr(text, "BaseBlock"),
        "keywords": _findall_sorted(r"CardKeyword\.(\w+)", text),
        "card_tags": _findall_sorted(r"CardTag\.(\w+)", text),
        "powers": _extract_power_refs(text),
        "dynamic_vars": _extract_dynamic_var_types(text),
        "commands": _extract_command_refs(
            text,
            ("DamageCmd", "PowerCmd", "CardPileCmd", "PlayerCmd", "CardCmd", "DrawCmd"),
        ),
    }


@dataclass
class EntityRow:
    entity_id: str
    class_name: str
    file_path: str
    source_sha1: str
    payload: dict[str, Any]


def _iter_model_files(model_dir: Path) -> list[Path]:
    if not model_dir.exists():
        return []
    return sorted(path for path in model_dir.iterdir() if path.is_file() and path.suffix == ".cs")


def _build_rows(repo_root: Path, model_name: str) -> list[EntityRow]:
    model_dir = repo_root / "src" / "Core" / "Models" / model_name
    rows: list[EntityRow] = []
    for path in _iter_model_files(model_dir):
        text = _read_text(path)
        if model_name == "Cards":
            payload = _extract_card_payload(text)
        elif model_name == "Monsters":
            payload = {
                "min_initial_hp_expr": _extract_override_expr(text, "MinInitialHp"),
                "max_initial_hp_expr": _extract_override_expr(text, "MaxInitialHp"),
                "death_sfx_expr": _extract_override_expr(text, "DeathSfx"),
                "intents": _findall_sorted(r"new\s+(\w+Intent)\(", text),
                "move_labels": re.findall(r'new\s+MoveState\("([^"]+)"', text),
                "powers": _extract_power_refs(text),
                "commands": _extract_command_refs(
                    text,
                    ("DamageCmd", "PowerCmd", "CreatureCmd", "Cmd", "SfxCmd", "VfxCmd"),
                ),
            }
        elif model_name == "Relics":
            payload = {
                "rarity": _extract_override_enum(text, "Rarity", "RelicRarity"),
                "dynamic_vars": _extract_dynamic_var_types(text),
                "powers": _extract_power_refs(text),
                "commands": _extract_command_refs(
                    text,
                    ("PowerCmd", "DamageCmd", "PlayerCmd", "CardPileCmd", "RelicCmd"),
                ),
            }
        elif model_name == "Potions":
            payload = {
                "rarity": _extract_override_enum(text, "Rarity", "PotionRarity"),
                "usage": _extract_override_enum(text, "Usage", "PotionUsage"),
                "target_type": _extract_override_enum(text, "TargetType", "TargetType"),
                "powers": _extract_power_refs(text),
                "commands": _extract_command_refs(
                    text,
                    ("PowerCmd", "DamageCmd", "CardPileCmd", "CardSelectCmd", "PlayerCmd"),
                ),
            }
        else:
            payload = {
                "room_type": _extract_override_enum(text, "RoomType", "RoomType"),
                "is_weak": bool(_extract_override_bool(text, "IsWeak")),
                "has_scene": bool(_extract_override_bool(text, "HasScene")),
                "slots": re.findall(r'"([^"]+)"', _extract_override_expr(text, "Slots") or ""),
                "tags": _findall_sorted(r"EncounterTag\.(\w+)", text),
                "possible_monsters": _findall_sorted(r"ModelDb\.Monster<(\w+)>\(\)", text),
            }
        rows.append(
            EntityRow(
                entity_id=_slugify(path.stem),
                class_name=path.stem,
                file_path=str(path),
                source_sha1=_sha1_text(text),
                payload=payload,
            )
        )
    return rows


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cards (
            id TEXT PRIMARY KEY, class_name TEXT NOT NULL, file_path TEXT NOT NULL, source_sha1 TEXT NOT NULL,
            cost INTEGER, cost_expr TEXT, card_type TEXT, rarity TEXT, target_type TEXT,
            base_damage_expr TEXT, base_block_expr TEXT,
            keywords_json TEXT NOT NULL, card_tags_json TEXT NOT NULL, powers_json TEXT NOT NULL,
            dynamic_vars_json TEXT NOT NULL, commands_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS monsters (
            id TEXT PRIMARY KEY, class_name TEXT NOT NULL, file_path TEXT NOT NULL, source_sha1 TEXT NOT NULL,
            min_initial_hp_expr TEXT, max_initial_hp_expr TEXT, death_sfx_expr TEXT,
            intents_json TEXT NOT NULL, move_labels_json TEXT NOT NULL, powers_json TEXT NOT NULL, commands_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS relics (
            id TEXT PRIMARY KEY, class_name TEXT NOT NULL, file_path TEXT NOT NULL, source_sha1 TEXT NOT NULL,
            rarity TEXT, dynamic_vars_json TEXT NOT NULL, powers_json TEXT NOT NULL, commands_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS potions (
            id TEXT PRIMARY KEY, class_name TEXT NOT NULL, file_path TEXT NOT NULL, source_sha1 TEXT NOT NULL,
            rarity TEXT, usage TEXT, target_type TEXT, powers_json TEXT NOT NULL, commands_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS encounters (
            id TEXT PRIMARY KEY, class_name TEXT NOT NULL, file_path TEXT NOT NULL, source_sha1 TEXT NOT NULL,
            room_type TEXT, is_weak INTEGER NOT NULL, has_scene INTEGER NOT NULL,
            slots_json TEXT NOT NULL, tags_json TEXT NOT NULL, possible_monsters_json TEXT NOT NULL
        );
        """
    )


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[EntityRow]) -> None:
    if table == "cards":
        conn.executemany(
            "INSERT OR REPLACE INTO cards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row.entity_id, row.class_name, row.file_path, row.source_sha1,
                    row.payload["cost"], row.payload["cost_expr"], row.payload["card_type"],
                    row.payload["rarity"], row.payload["target_type"], row.payload["base_damage_expr"],
                    row.payload["base_block_expr"], _json(row.payload["keywords"]), _json(row.payload["card_tags"]),
                    _json(row.payload["powers"]), _json(row.payload["dynamic_vars"]), _json(row.payload["commands"]),
                )
                for row in rows
            ],
        )
        return
    if table == "monsters":
        conn.executemany(
            "INSERT OR REPLACE INTO monsters VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row.entity_id, row.class_name, row.file_path, row.source_sha1,
                    row.payload["min_initial_hp_expr"], row.payload["max_initial_hp_expr"], row.payload["death_sfx_expr"],
                    _json(row.payload["intents"]), _json(row.payload["move_labels"]), _json(row.payload["powers"]),
                    _json(row.payload["commands"]),
                )
                for row in rows
            ],
        )
        return
    if table == "relics":
        conn.executemany(
            "INSERT OR REPLACE INTO relics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row.entity_id, row.class_name, row.file_path, row.source_sha1,
                    row.payload["rarity"], _json(row.payload["dynamic_vars"]),
                    _json(row.payload["powers"]), _json(row.payload["commands"]),
                )
                for row in rows
            ],
        )
        return
    if table == "potions":
        conn.executemany(
            "INSERT OR REPLACE INTO potions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row.entity_id, row.class_name, row.file_path, row.source_sha1,
                    row.payload["rarity"], row.payload["usage"], row.payload["target_type"],
                    _json(row.payload["powers"]), _json(row.payload["commands"]),
                )
                for row in rows
            ],
        )
        return
    conn.executemany(
        "INSERT OR REPLACE INTO encounters VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                row.entity_id, row.class_name, row.file_path, row.source_sha1,
                row.payload["room_type"], int(bool(row.payload["is_weak"])), int(bool(row.payload["has_scene"])),
                _json(row.payload["slots"]), _json(row.payload["tags"]), _json(row.payload["possible_monsters"]),
            )
            for row in rows
        ],
    )


def _is_source_repo_root(path: Path) -> bool:
    return (path / "src" / "Core" / "Models").exists()


def _resolve_repo_root(repo_root: str | None) -> Path:
    if repo_root:
        path = Path(repo_root).expanduser().resolve()
        if not _is_source_repo_root(path):
            raise FileNotFoundError(f"Not a valid STS2 source repo root: {path}")
        return path
    env_path = str(os.getenv(SOURCE_REPO_ENV_VAR, "")).strip()
    if env_path:
        return _resolve_repo_root(env_path)
    raise FileNotFoundError(f"Pass --repo-root or set {SOURCE_REPO_ENV_VAR}.")


def build_source_database(repo_root: str | None, *, output_db: str | Path, manifest_path: str | Path | None = None) -> dict[str, Any]:
    resolved_repo_root = _resolve_repo_root(repo_root)
    output_db_path = Path(output_db).expanduser().resolve()
    output_db_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path_obj = Path(manifest_path).expanduser().resolve() if manifest_path else output_db_path.with_suffix(".manifest.json")

    cards = _build_rows(resolved_repo_root, "Cards")
    monsters = _build_rows(resolved_repo_root, "Monsters")
    relics = _build_rows(resolved_repo_root, "Relics")
    potions = _build_rows(resolved_repo_root, "Potions")
    encounters = _build_rows(resolved_repo_root, "Encounters")

    conn = sqlite3.connect(output_db_path)
    try:
        _create_schema(conn)
        _insert_rows(conn, "cards", cards)
        _insert_rows(conn, "monsters", monsters)
        _insert_rows(conn, "relics", relics)
        _insert_rows(conn, "potions", potions)
        _insert_rows(conn, "encounters", encounters)
        metadata = {
            "schema_version": 1,
            "repo_root": str(resolved_repo_root),
            "counts": {
                "cards": len(cards),
                "monsters": len(monsters),
                "relics": len(relics),
                "potions": len(potions),
                "encounters": len(encounters),
            },
        }
        conn.execute("INSERT OR REPLACE INTO metadata (key, value_json) VALUES (?, ?)", ("build", _json(metadata)))
        conn.commit()
    finally:
        conn.close()

    manifest = {
        "schema_version": 1,
        "database_path": str(output_db_path),
        "manifest_path": str(manifest_path_obj),
        "repo_root": str(resolved_repo_root),
        "counts": metadata["counts"],
    }
    manifest_path_obj.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a SQLite STS2 source knowledge database")
    parser.add_argument("--repo-root", type=str, default=None, help=f"Path to source repo root or set {SOURCE_REPO_ENV_VAR}")
    parser.add_argument(
        "--output-db",
        type=str,
        default=str(DEFAULT_OUTPUT_DB),
        help="Output SQLite database path",
    )
    parser.add_argument("--manifest", type=str, default=None, help="Optional JSON manifest path")
    args = parser.parse_args()
    print(json.dumps(build_source_database(args.repo_root, output_db=args.output_db, manifest_path=args.manifest), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
