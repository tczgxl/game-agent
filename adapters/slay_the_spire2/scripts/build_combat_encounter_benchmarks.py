from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from build_combat_benchmark_pool import choose_expected_candidate, query_candidate_bundle, slugify


ADAPTER_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ADAPTER_DIR / "fixtures" / "fast_decision_smoke.json"
DEFAULT_OUTPUT_DIR = ADAPTER_DIR / "fixtures" / "combat_encounter_benchmarks"

ENCOUNTER_SCENARIOS = (
    {
        "scenario_name": "combat_guardian_setup_window_prefers_power",
        "benchmark_tag": "power_setup",
        "profile_id": "guardian_setup_window",
        "display_name": "Guardian Setup Window",
        "review_focus": "Prefer setup value over low-impact attacks in Guardian's low-pressure window.",
        "decision_tags": ["play_card", "power_setup", "guardian_setup_window"],
    },
    {
        "scenario_name": "combat_lagavulin_setup_window_prefers_power",
        "benchmark_tag": "power_setup",
        "profile_id": "lagavulin_setup_window",
        "display_name": "Lagavulin Setup Window",
        "review_focus": "Prefer scaling during Lagavulin's sleep/setup turns.",
        "decision_tags": ["play_card", "power_setup", "lagavulin_setup_window"],
    },
    {
        "scenario_name": "combat_champ_setup_window_prefers_power",
        "benchmark_tag": "power_setup",
        "profile_id": "champ_setup_window",
        "display_name": "Champ Setup Window",
        "review_focus": "Prefer durable scaling before Champ applies real pressure.",
        "decision_tags": ["play_card", "power_setup", "champ_setup_window"],
    },
    {
        "scenario_name": "combat_time_eater_prefers_single_card_value_attack",
        "benchmark_tag": "single_card_value",
        "profile_id": "time_eater",
        "display_name": "Time Eater",
        "review_focus": "Prefer higher single-card value instead of low-impact filler under Time Eater.",
        "decision_tags": ["play_card", "single_card_value", "time_eater"],
    },
    {
        "scenario_name": "combat_slime_boss_split_window_prefers_attack",
        "benchmark_tag": "split_window",
        "profile_id": "slime_boss",
        "display_name": "Slime Boss",
        "review_focus": "Reward safe split progress instead of low-impact defense when split timing matters.",
        "decision_tags": ["play_card", "split_window", "slime_boss"],
    },
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build encounter-specific combat benchmark fixtures from fast smoke scenarios."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to fast_decision_smoke.json.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for encounter benchmark fixtures.",
    )
    parser.add_argument(
        "--scenario",
        action="append",
        default=[],
        help="Scenario name to include. Can be repeated.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Encounter profile id to include. Can be repeated.",
    )
    parser.add_argument(
        "--keep-stale",
        action="store_true",
        help="Keep existing encounter benchmark JSON files instead of clearing the output directory first.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def clear_json_dir(path: Path) -> int:
    if not path.exists():
        return 0
    removed = 0
    for item in path.glob("*.json"):
        if item.is_file():
            item.unlink()
            removed += 1
    for child in sorted(path.iterdir(), reverse=True):
        if child.is_dir() and not any(child.iterdir()):
            shutil.rmtree(child)
    return removed


def unique_texts(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def build_identity(state: dict[str, Any], *, scenario_name: str, encounter_signature: str) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    turn = state.get("turn")
    floor = run.get("floor")
    scene_token = f"{scenario_name}__{encounter_signature}__turn_{turn}"
    return {
        "screen": "COMBAT",
        "scene_key": slugify(f"{encounter_signature}__floor_{floor}"),
        "state_id": slugify(scene_token),
        "turn": turn,
        "character_id": run.get("character_id"),
        "player_hp": run.get("current_hp"),
        "player_block": player.get("block"),
        "player_energy": player.get("energy"),
        "enemy_count": len([enemy for enemy in enemies if isinstance(enemy, dict)]),
        "encounter_signature": encounter_signature,
    }


def card_name_from_state(state: dict[str, Any], card_index: Any) -> str:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    if not isinstance(card_index, int):
        return ""
    for card in hand:
        if not isinstance(card, dict):
            continue
        if int(card.get("index", -1) or -1) == card_index:
            return str(card.get("name", "") or "").strip()
    return ""


def target_name_from_state(state: dict[str, Any], target_index: Any) -> str:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    if not isinstance(target_index, int):
        return ""
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if int(enemy.get("index", -1) or -1) == target_index:
            return str(enemy.get("name", "") or "").strip()
    return ""


def resolve_expected_action(
    state: dict[str, Any],
    scenario: dict[str, Any],
    spec: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    builder_expect = scenario.get("builder_expect", {}) if isinstance(scenario.get("builder_expect"), dict) else {}
    if str(builder_expect.get("action_name", "") or "").strip() != "play_card":
        raise ValueError(f"Encounter benchmark scenario is not a play_card case: {scenario.get('name')}")

    expected_action = {
        "action_name": builder_expect.get("action_name"),
        "card_index": builder_expect.get("card_index"),
        "target_index": builder_expect.get("target_index"),
    }
    candidate_bundle = query_candidate_bundle(state)
    candidates = [item for item in list(candidate_bundle.get("candidates", []) or []) if isinstance(item, dict)]
    expected_candidate = choose_expected_candidate(candidates, expected_action)
    if not expected_candidate:
        raise ValueError(f"Could not resolve expected candidate for scenario: {scenario.get('name')}")

    preview = dict(expected_candidate.get("preview", {}) or {})
    decision_tags = unique_texts(
        list(spec.get("decision_tags", []) or [])
        + list(expected_candidate.get("matchup_tags", []) or [])
        + list(preview.get("matchup_tags", []) or [])
    )
    expected_action.update(
        {
            "candidate_id": expected_candidate.get("candidate_id"),
            "card_id": expected_candidate.get("card_id"),
            "card_name": expected_candidate.get("card_name") or card_name_from_state(state, builder_expect.get("card_index")),
            "target_name": expected_candidate.get("target_name") or target_name_from_state(state, builder_expect.get("target_index")),
            "confidence": preview.get("confidence", 1.0),
            "decision_tags": decision_tags,
        }
    )
    return expected_action, expected_candidate


def build_case(
    scenario: dict[str, Any],
    *,
    fixture_path: Path,
    fixture_item_index: int,
    spec: dict[str, Any],
) -> dict[str, Any]:
    state = dict(scenario.get("state", {}) or {})
    if str(state.get("screen", "")).upper() != "COMBAT":
        raise ValueError(f"Scenario is not COMBAT: {scenario.get('name')}")

    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    encounter_signature = "unknown_encounter"
    if enemies:
        first_enemy = enemies[0] if isinstance(enemies[0], dict) else {}
        encounter_signature = str(first_enemy.get("name", "") or "unknown_encounter").strip() or "unknown_encounter"

    identity = build_identity(
        state,
        scenario_name=str(scenario.get("name", "") or "").strip(),
        encounter_signature=encounter_signature,
    )
    expected_action, expected_candidate = resolve_expected_action(state, scenario, spec)
    benchmark_name = (
        f"{spec['profile_id']}__{slugify(encounter_signature)}__turn_{identity.get('turn')}__"
        f"{slugify(scenario.get('name'))}"
    )

    return {
        "schema_version": "combat_benchmark_v1",
        "benchmark_name": benchmark_name,
        "benchmark_tag": spec["benchmark_tag"],
        "source": {
            "source_type": "fast_decision_smoke",
            "fixture_path": str(fixture_path.resolve()),
            "fixture_item_index": fixture_item_index,
            "scenario_name": scenario.get("name"),
            "builder": scenario.get("builder"),
            "user_text": scenario.get("user_text"),
        },
        "identity": identity,
        "encounter_context": {
            "profile_id": spec["profile_id"],
            "display_name": spec["display_name"],
            "active_tags": [spec["profile_id"]],
            "source": "fast_decision_smoke",
            "scenario_name": scenario.get("name"),
            "review_focus": spec["review_focus"],
        },
        "state": state,
        "expected_action": expected_action,
        "expected_candidate": expected_candidate,
        "notes": {
            "label_quality": "scenario_authored",
            "summary": spec["review_focus"],
        },
    }


def selected_specs(args: argparse.Namespace) -> list[dict[str, Any]]:
    scenario_filter = {
        str(item).strip()
        for item in list(args.scenario or [])
        if str(item).strip()
    }
    profile_filter = {
        str(item).strip()
        for item in list(args.encounter_profile or [])
        if str(item).strip()
    }
    selected: list[dict[str, Any]] = []
    for spec in ENCOUNTER_SCENARIOS:
        if scenario_filter and spec["scenario_name"] not in scenario_filter:
            continue
        if profile_filter and spec["profile_id"] not in profile_filter:
            continue
        selected.append(spec)
    return selected


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    output_dir = Path(args.output_dir).resolve()
    payload = load_json(input_path)
    if not isinstance(payload, list):
        raise ValueError(f"Expected JSON array at {input_path}")

    scenario_index: dict[str, tuple[int, dict[str, Any]]] = {}
    for item_index, item in enumerate(payload):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "") or "").strip()
        if name:
            scenario_index[name] = (item_index, item)

    specs = selected_specs(args)
    if not specs:
        raise ValueError("No encounter scenarios matched the requested filters.")

    output_dir.mkdir(parents=True, exist_ok=True)
    removed = 0
    if not args.keep_stale:
        removed = clear_json_dir(output_dir)

    written = 0
    written_profiles: dict[str, int] = {}
    for spec in specs:
        indexed = scenario_index.get(spec["scenario_name"])
        if not indexed:
            raise KeyError(f"Scenario not found in {input_path}: {spec['scenario_name']}")
        fixture_item_index, scenario = indexed
        case = build_case(
            scenario,
            fixture_path=input_path,
            fixture_item_index=fixture_item_index,
            spec=spec,
        )
        output_path = output_dir / f"{slugify(case['benchmark_name'])}.json"
        output_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8-sig")
        written += 1
        written_profiles[spec["profile_id"]] = written_profiles.get(spec["profile_id"], 0) + 1

    print(f"Encounter scenarios scanned: {len(payload)}")
    print(f"Encounter benchmarks written: {written}")
    print(f"Output dir: {output_dir}")
    print(f"Stale files removed: {removed}")
    for profile_id, count in sorted(written_profiles.items()):
        print(f"  - {profile_id}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
