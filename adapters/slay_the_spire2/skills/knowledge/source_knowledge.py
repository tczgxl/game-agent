from __future__ import annotations

import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any


SOURCE_DB_ENV_VAR = "STS2_SOURCE_DB"
SOURCE_MANIFEST_ENV_VAR = "STS2_SOURCE_MANIFEST"
SOURCE_TABLES = ("cards", "monsters", "relics", "potions", "encounters")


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


def _candidate_db_paths() -> list[Path]:
    seen: set[Path] = set()
    candidates: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.expanduser().resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        candidates.append(resolved)

    env_path = str(os.getenv(SOURCE_DB_ENV_VAR, "")).strip()
    if env_path:
        add(Path(env_path))

    adapter_root = Path(__file__).resolve().parents[2]
    add(adapter_root / "runtime" / "source_knowledge.sqlite")
    add(adapter_root / "runtime" / "source_knowledge.db")
    return [path for path in candidates if path.exists()]


@lru_cache(maxsize=1)
def get_source_db_path() -> Path | None:
    paths = _candidate_db_paths()
    return paths[0] if paths else None


def has_source_database() -> bool:
    return get_source_db_path() is not None


def _candidate_manifest_paths() -> list[Path]:
    seen: set[Path] = set()
    candidates: list[Path] = []

    def add(path: Path) -> None:
        resolved = path.expanduser().resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        candidates.append(resolved)

    env_path = str(os.getenv(SOURCE_MANIFEST_ENV_VAR, "")).strip()
    if env_path:
        add(Path(env_path))

    db_path = get_source_db_path()
    if db_path:
        add(db_path.with_suffix(".manifest.json"))
    return [path for path in candidates if path.exists()]


@lru_cache(maxsize=1)
def load_source_manifest() -> dict[str, Any] | None:
    paths = _candidate_manifest_paths()
    if not paths:
        return None
    try:
        return json.loads(paths[0].read_text(encoding="utf-8"))
    except Exception:
        return None


def _connect() -> sqlite3.Connection | None:
    db_path = get_source_db_path()
    if not db_path:
        return None
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _decode_row(row: sqlite3.Row) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if key.endswith("_json"):
            try:
                payload[key[:-5]] = json.loads(value) if value else []
            except Exception:
                payload[key[:-5]] = []
        else:
            payload[key] = value
    return payload


@lru_cache(maxsize=1)
def load_source_build_metadata() -> dict[str, Any] | None:
    conn = _connect()
    if not conn:
        return None
    try:
        row = conn.execute("SELECT value_json FROM metadata WHERE key = ?", ("build",)).fetchone()
    except Exception:
        return None
    finally:
        conn.close()
    if not row:
        return None
    try:
        return json.loads(str(row["value_json"]))
    except Exception:
        return None


@lru_cache(maxsize=len(SOURCE_TABLES))
def _table_rows(table: str) -> tuple[dict[str, Any], ...]:
    if table not in SOURCE_TABLES:
        return ()
    conn = _connect()
    if not conn:
        return ()
    try:
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    finally:
        conn.close()
    return tuple(_decode_row(row) for row in rows)


@lru_cache(maxsize=len(SOURCE_TABLES))
def _table_index(table: str) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for row in _table_rows(table):
        for raw_key in (row.get("id"), row.get("class_name")):
            normalized = _normalize_text(raw_key)
            if normalized and normalized not in index:
                index[normalized] = dict(row)
    return index


def get_all_source_rows(table: str) -> tuple[dict[str, Any], ...]:
    return _table_rows(table)


def lookup_source_entity(table: str, entity_id_or_name: Any) -> dict[str, Any] | None:
    if table not in SOURCE_TABLES:
        return None
    key = _normalize_text(entity_id_or_name)
    if not key:
        return None
    entry = _table_index(table).get(key)
    return dict(entry) if entry else None


def lookup_card_source(entity_id_or_name: Any) -> dict[str, Any] | None:
    return lookup_source_entity("cards", entity_id_or_name)


def lookup_monster_source(entity_id_or_name: Any) -> dict[str, Any] | None:
    return lookup_source_entity("monsters", entity_id_or_name)


def lookup_relic_source(entity_id_or_name: Any) -> dict[str, Any] | None:
    return lookup_source_entity("relics", entity_id_or_name)


def lookup_potion_source(entity_id_or_name: Any) -> dict[str, Any] | None:
    return lookup_source_entity("potions", entity_id_or_name)


def lookup_encounter_source(entity_id_or_name: Any) -> dict[str, Any] | None:
    return lookup_source_entity("encounters", entity_id_or_name)


__all__ = [
    "SOURCE_DB_ENV_VAR",
    "SOURCE_MANIFEST_ENV_VAR",
    "SOURCE_TABLES",
    "get_all_source_rows",
    "get_source_db_path",
    "has_source_database",
    "load_source_build_metadata",
    "load_source_manifest",
    "lookup_card_source",
    "lookup_encounter_source",
    "lookup_monster_source",
    "lookup_potion_source",
    "lookup_relic_source",
    "lookup_source_entity",
]
