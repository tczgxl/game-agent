from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Hash the public combat state for parity comparisons.")
    parser.add_argument("--state-file", default="", help="Optional JSON file containing a combat state or wrapper.")
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def unwrap_state(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("state"), dict):
        return payload["state"]
    return payload if isinstance(payload, dict) else {}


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


def build_public_combat_state(state: dict[str, Any]) -> dict[str, Any]:
    result = skills.query_public_combat_state(request_state=copy.deepcopy(state))
    return dict(result.get("public_state", {}) or {}) if isinstance(result, dict) else {}


def hash_public_combat_state(state: dict[str, Any]) -> dict[str, Any]:
    result = skills.query_public_combat_state(request_state=copy.deepcopy(state))
    if not isinstance(result, dict):
        return {"hash": "", "canonical_json": "{}", "public_state": {}}
    return {
        "hash": str(result.get("hash", "") or ""),
        "canonical_json": str(result.get("canonical_json", "{}") or "{}"),
        "public_state": dict(result.get("public_state", {}) or {}),
    }


def main() -> int:
    args = parse_args()
    if not args.state_file:
        raise ValueError("--state-file is required")
    state = unwrap_state(load_json(Path(args.state_file).resolve()))
    result = hash_public_combat_state(state)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
