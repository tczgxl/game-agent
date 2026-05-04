from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from build_combat_benchmark_pool import choose_expected_candidate, query_candidate_bundle, slugify


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_FIXTURE = ADAPTER_DIR / "fixtures" / "fast_decision_smoke.json"
DEFAULT_OUTPUT_DIR = ADAPTER_DIR / "fixtures" / "combat_encounter_benchmarks"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from combat_encounter_profile import detect_encounter_profile_from_candidate  # noqa: E402
import skills  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build encounter-specific combat benchmark fixtures from curated smoke cases."
    )
    parser.add_argument(
        "--fixture",
        default=str(DEFAULT_FIXTURE),
        help="Path to fast_decision_smoke.json.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for encounter benchmark fixtures.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Encounter profile id to export. Can be repeated. Defaults to guardian_setup_window.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of fixtures to write.",
    )
    parser.add_argument(
        "--keep-stale",
        action="store_true",
        help="Keep existing benchmark JSON files instead of clearing the output directory first.",
    )
    return parser.parse_args()


def load_scenarios(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, list):
        raise ValueError(f"Expected list fixture at {path}")
    return [item for item in payload if isinstance(item, dict)]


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


def build_identity(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = [item for item in list(combat.get("enemies", []) or []) if isinstance(item, dict)]
    encounter_names = [str(item.get("name", "") or "").strip() for item in enemies if str(item.get("name", "") or "").strip()]
    encounter_signature = " / ".join(encounter_names) if encounter_names else "unknown_encounter"
    return {
        "screen": str(state.get("screen", "")).upper(),
        "scene_key": "",
        "state_id": "",
        "turn": state.get("turn"),
        "character_id": ((state.get("run", {}) or {}).get("character_id") or player.get("character_id")),
        "player_hp": player.get("current_hp", (state.get("run", {}) or {}).get("current_hp")),
        "player_block": player.get("block"),
        "player_energy": player.get("energy"),
        "enemy_count": len(enemies),
        "encounter_signature": encounter_signature,
    }


def build_expected_action(scenario: dict[str, Any], expected_candidate: dict[str, Any], encounter_profile: dict[str, Any]) -> dict[str, Any]:
    builder_expect = scenario.get("builder_expect", {}) if isinstance(scenario.get("builder_expect"), dict) else {}
    fast_meta = (
        ((scenario.get("fast_path_expect", {}) or {}).get("meta", {}))
        if isinstance((scenario.get("fast_path_expect", {}) or {}).get("meta", {}), dict)
        else {}
    )
    action_name = builder_expect.get("action_name") or fast_meta.get("action_name")
    confidence = builder_expect.get("confidence")
    if confidence is None:
        confidence = 1.0
    return {
        "action_name": action_name,
        "candidate_id": expected_candidate.get("candidate_id"),
        "card_id": expected_candidate.get("card_id"),
        "card_name": expected_candidate.get("card_name") or expected_candidate.get("label"),
        "card_index": expected_candidate.get("card_index", builder_expect.get("card_index", fast_meta.get("card_index"))),
        "target_name": expected_candidate.get("target_name"),
        "target_index": expected_candidate.get("target_index", builder_expect.get("target_index", fast_meta.get("target_index"))),
        "confidence": confidence,
        "decision_tags": [
            "encounter_specific",
            str(encounter_profile.get("profile_id", "") or "generic_visible_rollout"),
            "smoke_curated",
        ],
    }


def resolve_encounter_profile(state: dict[str, Any], expected_candidate: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
    teacher_profile = dict(teacher.get("encounter_profile", {}) or {}) if isinstance(teacher, dict) else {}
    candidate_profile = detect_encounter_profile_from_candidate(expected_candidate)
    if str(teacher_profile.get("profile_id", "") or "") not in {"", "generic_visible_rollout"}:
        return teacher_profile, teacher
    return candidate_profile, teacher


def build_case(scenario: dict[str, Any], fixture_path: Path) -> dict[str, Any] | None:
    state = dict(scenario.get("state", {}) or {})
    if str(state.get("screen", "")).upper() != "COMBAT":
        return None

    builder_expect = scenario.get("builder_expect", {}) if isinstance(scenario.get("builder_expect"), dict) else {}
    fast_meta = (
        ((scenario.get("fast_path_expect", {}) or {}).get("meta", {}))
        if isinstance((scenario.get("fast_path_expect", {}) or {}).get("meta", {}), dict)
        else {}
    )
    action_name = str(builder_expect.get("action_name") or fast_meta.get("action_name") or "").strip()
    if not action_name:
        return None

    candidate_bundle = query_candidate_bundle(state)
    candidates = [item for item in list(candidate_bundle.get("candidates", []) or []) if isinstance(item, dict)]
    expected_candidate = choose_expected_candidate(
        candidates,
        {
            "action_name": action_name,
            "card_index": builder_expect.get("card_index", fast_meta.get("card_index")),
            "target_index": builder_expect.get("target_index", fast_meta.get("target_index")),
        },
    )
    if not isinstance(expected_candidate, dict) or not expected_candidate:
        return None

    encounter_profile, teacher = resolve_encounter_profile(state, expected_candidate)
    profile_id = str(encounter_profile.get("profile_id", "") or "generic_visible_rollout")
    scenario_name = str(scenario.get("name", "") or "unnamed_smoke_case").strip() or "unnamed_smoke_case"
    expected_action = build_expected_action(scenario, expected_candidate, encounter_profile)

    return {
        "schema_version": "combat_benchmark_v1",
        "benchmark_name": f"encounter__{profile_id}__{slugify(scenario_name)}",
        "benchmark_tag": profile_id,
        "source": {
            "source_type": "fast_decision_smoke",
            "fixture_path": str(fixture_path.resolve()),
            "scenario_name": scenario_name,
            "builder": scenario.get("builder"),
            "user_text": scenario.get("user_text"),
        },
        "identity": build_identity(state),
        "encounter_profile": encounter_profile,
        "state": state,
        "expected_action": expected_action,
        "expected_candidate": expected_candidate,
        "transition_summary": {
            "source": "fast_decision_smoke",
            "previous_turn": state.get("turn"),
            "next_turn": state.get("turn"),
            "turn_advanced": False,
            "same_turn": True,
            "state_changed": False,
        },
        "notes": {
            "label_quality": "curated_smoke",
            "summary": f"Curated encounter benchmark seeded from smoke scenario `{scenario_name}`.",
            "teacher_profile_id": ((teacher.get("encounter_profile", {}) or {}).get("profile_id")) if isinstance(teacher, dict) else None,
            "teacher_best_action": ((teacher.get("best_action", {}) or {}).get("card_name")) if isinstance(teacher, dict) else None,
        },
    }


def main() -> int:
    args = parse_args()
    fixture_path = Path(args.fixture).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    target_profiles = [str(item).strip() for item in list(args.encounter_profile or []) if str(item).strip()]
    if not target_profiles:
        target_profiles = ["guardian_setup_window"]

    removed = 0
    if not args.keep_stale:
        removed = clear_json_dir(output_dir)

    scenarios = load_scenarios(fixture_path)
    written = 0
    skipped = 0
    by_profile: Counter[str] = Counter()

    for scenario in scenarios:
        case = build_case(scenario, fixture_path)
        if not isinstance(case, dict):
            skipped += 1
            continue
        profile_id = str((case.get("encounter_profile", {}) or {}).get("profile_id", "") or "generic_visible_rollout")
        if profile_id not in target_profiles:
            skipped += 1
            continue
        path = output_dir / f"{slugify(case['benchmark_name'])}.json"
        path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8-sig")
        written += 1
        by_profile[profile_id] += 1
        if args.limit and args.limit > 0 and written >= int(args.limit):
            break

    print(f"Smoke scenarios scanned: {len(scenarios)}")
    print(f"Encounter profiles requested: {', '.join(target_profiles)}")
    print(f"Benchmarks written: {written}")
    print(f"Skipped: {skipped}")
    print(f"Output dir: {output_dir}")
    print(f"Stale files removed: {removed}")
    for profile_id, count in by_profile.items():
        print(f"  - {profile_id}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
