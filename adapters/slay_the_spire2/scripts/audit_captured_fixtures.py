from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CAPTURED_DIR = ADAPTER_DIR / "fixtures" / "captured"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Audit captured STS2 fixtures before export/training. "
            "Summarizes encounter/tag/source coverage and richer combat-state signals."
        )
    )
    parser.add_argument(
        "--captured-dir",
        default=str(DEFAULT_CAPTURED_DIR),
        help="Captured fixture directory. Defaults to adapters/slay_the_spire2/fixtures/captured.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="Top-N items to print for grouped counters.",
    )
    parser.add_argument(
        "--max-warnings",
        type=int,
        default=20,
        help="Maximum parse/format warnings to print.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def format_ratio(count: int, total: int) -> str:
    if total <= 0:
        return "0/0 (0.0%)"
    return f"{count}/{total} ({(100.0 * count / total):.1f}%)"


def is_nonzero(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return abs(float(value)) > 1e-9
    return bool(value)


def normalize_fixture_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def infer_combat_summary_from_state(state: dict[str, Any]) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = [enemy for enemy in list(combat.get("enemies", []) or []) if isinstance(enemy, dict)]
    alive_enemies = [enemy for enemy in enemies if enemy.get("is_alive", True)]

    incoming_damage = 0
    enemy_names: list[str] = []
    enemy_power_count_total = 0
    for enemy in alive_enemies:
        enemy_names.append(str(enemy.get("name", "") or "").strip())
        powers = enemy.get("powers", [])
        if isinstance(powers, list):
            enemy_power_count_total += len(powers)
        for intent in list(enemy.get("intents", []) or []):
            if isinstance(intent, dict) and isinstance(intent.get("total_damage"), int):
                incoming_damage += int(intent.get("total_damage"))

    def pressure_bucket(damage: int) -> str:
        if damage <= 0:
            return "none"
        if damage <= 6:
            return "low"
        if damage <= 14:
            return "medium"
        return "high"

    player_powers = player.get("powers", [])
    player_power_count = len(player_powers) if isinstance(player_powers, list) else 0
    relic_count = len(run.get("relics", [])) if isinstance(run.get("relics"), list) else 0
    draw_pile_count = int(combat.get("draw_pile_count", 0) or 0)
    discard_pile_count = int(combat.get("discard_pile_count", 0) or 0)
    exhaust_pile_count = int(combat.get("exhaust_pile_count", 0) or 0)
    encounter_signature = "__".join(sorted(name.replace(" ", "_").lower() for name in enemy_names if name)) or ""

    return {
        "floor": run.get("floor", state.get("floor")),
        "turn": state.get("turn"),
        "enemy_count": len(alive_enemies),
        "enemy_names": [name for name in enemy_names if name],
        "encounter_signature": encounter_signature,
        "incoming_damage": incoming_damage,
        "pressure_bucket": pressure_bucket(incoming_damage),
        "player_power_count": player_power_count,
        "enemy_power_count_total": enemy_power_count_total,
        "draw_pile_count": draw_pile_count,
        "discard_pile_count": discard_pile_count,
        "exhaust_pile_count": exhaust_pile_count,
        "relic_count": relic_count,
    }


def main() -> int:
    args = parse_args()
    captured_dir = Path(args.captured_dir).resolve()
    if not captured_dir.exists():
        print(f"Captured directory not found: {captured_dir}")
        return 0

    json_files = sorted(path for path in captured_dir.rglob("*.json") if path.is_file())
    if not json_files:
        print(f"No captured JSON files found under: {captured_dir}")
        return 0

    source_counts: Counter[str] = Counter()
    screen_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    encounter_counts: Counter[str] = Counter()
    pressure_counts: Counter[str] = Counter()
    files_with_combat_summary = 0
    files_without_combat_summary = 0
    rich_presence: Counter[str] = Counter()
    rich_nonzero: Counter[str] = Counter()
    fixture_name_counts: Counter[str] = Counter()
    turn_values: list[float] = []
    floor_values: list[float] = []

    rich_keys = (
        "player_power_count",
        "enemy_power_count_total",
        "draw_pile_count",
        "discard_pile_count",
        "exhaust_pile_count",
        "relic_count",
    )
    warnings: list[str] = []
    issue_examples: dict[str, list[str]] = defaultdict(list)
    fixture_rows = 0
    combat_rows = 0

    for file_path in json_files:
        try:
            payload = load_json(file_path)
        except Exception as exc:
            warnings.append(f"Failed to parse {file_path}: {exc}")
            continue

        items = normalize_fixture_items(payload)
        if not items:
            warnings.append(f"No dict fixture items found in {file_path}")
            continue

        for item_index, fixture in enumerate(items):
            fixture_rows += 1
            screen = str(fixture.get("screen", "") or "").upper() or "UNKNOWN"
            source = str(fixture.get("source", "") or "unknown")
            fixture_name = str(fixture.get("name", "") or f"{file_path.stem}_{item_index}")
            fixture_name_counts[fixture_name] += 1
            source_counts[source] += 1
            screen_counts[screen] += 1
            for tag in list(fixture.get("tags", []) or []):
                normalized = str(tag).strip()
                if normalized:
                    tag_counts[normalized] += 1

            if screen != "COMBAT":
                continue
            combat_rows += 1

            combat_summary = fixture.get("combat_summary")
            if isinstance(combat_summary, dict):
                files_with_combat_summary += 1
            else:
                files_without_combat_summary += 1
                state = fixture.get("state")
                if isinstance(state, dict):
                    combat_summary = infer_combat_summary_from_state(state)
                else:
                    combat_summary = {}
                    issue_examples["combat_without_state"].append(f"{fixture_name} ({file_path.name})")

            encounter = str(combat_summary.get("encounter_signature", "") or "").strip()
            if encounter:
                encounter_counts[encounter] += 1
            else:
                issue_examples["combat_without_encounter_signature"].append(f"{fixture_name} ({file_path.name})")

            pressure = str(combat_summary.get("pressure_bucket", "") or "").strip().lower()
            if pressure:
                pressure_counts[pressure] += 1

            floor = combat_summary.get("floor")
            turn = combat_summary.get("turn")
            if isinstance(floor, (int, float)):
                floor_values.append(float(floor))
            if isinstance(turn, (int, float)):
                turn_values.append(float(turn))

            for key in rich_keys:
                value = combat_summary.get(key)
                if value is None:
                    continue
                rich_presence[key] += 1
                if is_nonzero(value):
                    rich_nonzero[key] += 1

    duplicate_fixture_names = sum(1 for count in fixture_name_counts.values() if count > 1)

    print(f"Captured dir: {captured_dir}")
    print(f"JSON files: {len(json_files)}")
    print(f"Fixture rows: {fixture_rows}")
    print(f"Combat rows: {combat_rows}")
    print(f"Duplicate fixture names: {duplicate_fixture_names}")

    if floor_values:
        print(
            "Floor stats (combat): "
            f"min={min(floor_values):.0f} avg={mean(floor_values):.2f} max={max(floor_values):.0f}"
        )
    if turn_values:
        print(
            "Turn stats (combat): "
            f"min={min(turn_values):.0f} avg={mean(turn_values):.2f} max={max(turn_values):.0f}"
        )

    print("\nBy source:")
    for key, count in source_counts.most_common(max(1, args.top)):
        print(f"  - {key}: {count}")

    print("\nBy screen:")
    for key, count in screen_counts.most_common(max(1, args.top)):
        print(f"  - {key}: {count}")

    if tag_counts:
        print("\nTop tags:")
        for key, count in tag_counts.most_common(max(1, args.top)):
            print(f"  - {key}: {count}")

    if encounter_counts:
        print("\nTop encounters:")
        for key, count in encounter_counts.most_common(max(1, args.top)):
            print(f"  - {key}: {count}")

    if pressure_counts:
        print("\nPressure buckets:")
        for key, count in pressure_counts.most_common(max(1, args.top)):
            print(f"  - {key}: {count}")

    print("\nCombat summary coverage:")
    print(f"  - with combat_summary: {files_with_combat_summary}")
    print(f"  - fallback inferred: {files_without_combat_summary}")

    print("\nRicher-state coverage (combat):")
    for key in rich_keys:
        present = rich_presence.get(key, 0)
        nonzero = rich_nonzero.get(key, 0)
        if combat_rows <= 0:
            print(f"  - {key}: no combat fixtures")
            continue
        if present <= 0:
            print(f"  - {key}: missing ({format_ratio(0, combat_rows)})")
            continue
        print(
            f"  - {key}: "
            f"present={format_ratio(present, combat_rows)} "
            f"nonzero={format_ratio(nonzero, combat_rows)}"
        )

    print("\nIssues:")
    if not issue_examples and not warnings:
        print("  - no issues detected")
    else:
        for issue_key, rows in sorted(issue_examples.items()):
            print(f"  - {issue_key}: {len(rows)}")
            for sample in rows[: max(0, args.top)]:
                print(f"    {sample}")
        if warnings:
            print(f"  - parse_warnings: {len(warnings)}")
            for item in warnings[: max(0, args.max_warnings)]:
                print(f"    {item}")
            if len(warnings) > args.max_warnings:
                print(f"    ... {len(warnings) - args.max_warnings} more")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
