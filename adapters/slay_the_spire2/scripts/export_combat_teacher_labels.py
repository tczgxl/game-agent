from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import COMBAT_TEACHER_LABELS, COMBAT_TRANSITION_DATASET


DEFAULT_INPUT = COMBAT_TRANSITION_DATASET
DEFAULT_OUTPUT = COMBAT_TEACHER_LABELS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export one-turn combat teacher labels from combat transition rows."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Path to output combat_teacher_labels.jsonl.",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.6,
        help="Only export rows whose inferred action confidence meets this threshold.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of rows to export.",
    )
    return parser.parse_args()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError(f"Line {line_number} is not a JSON object.")
            rows.append(payload)
    return rows


def teacher_choice_matches(action: dict[str, Any], best_action: dict[str, Any]) -> bool:
    expected_action = str(action.get("action_name", "") or "").strip()
    actual_action = str(best_action.get("action_name", "") or "").strip()
    if not expected_action or expected_action != actual_action:
        return False

    expected_candidate_id = str(action.get("candidate_id", "") or "").strip()
    actual_candidate_id = str(best_action.get("candidate_id", "") or "").strip()
    if expected_candidate_id and actual_candidate_id:
        return expected_candidate_id == actual_candidate_id

    expected_card_index = action.get("card_index")
    actual_card_index = best_action.get("card_index")
    if isinstance(expected_card_index, int) and isinstance(actual_card_index, int):
        if expected_card_index != actual_card_index:
            return False

    expected_target_index = action.get("target_index")
    actual_target_index = best_action.get("target_index")
    if isinstance(expected_target_index, int) and isinstance(actual_target_index, int):
        if expected_target_index != actual_target_index:
            return False

    return True


def build_row(row: dict[str, Any], teacher: dict[str, Any]) -> dict[str, Any]:
    action = dict(row.get("action", {}) or {})
    teacher_best = dict(teacher.get("best_action", {}) or {})
    public_state = dict((teacher.get("public_state", {}) or {}).get("public_state", {}) or {})
    encounter_profile = dict(teacher.get("encounter_profile", {}) or {})
    return {
        "schema_version": "combat_teacher_label_v1",
        "transition_id": row.get("transition_id"),
        "session_id": row.get("session_id"),
        "transition_index": row.get("transition_index"),
        "state_identity": dict(row.get("state_identity", {}) or {}),
        "metadata": {
            "mode": row.get("mode"),
            "benchmark_tag": row.get("benchmark_tag"),
            "teacher_solver": teacher.get("solver"),
            "teacher_method": ((teacher.get("search_metadata") or {}).get("method")),
            "teacher_encounter_profile_id": encounter_profile.get("profile_id"),
            "teacher_encounter_profile_source": encounter_profile.get("source"),
            "encounter_progress": dict(row.get("encounter_progress", {}) or {}),
            "encounter_outcome": dict(row.get("encounter_outcome", {}) or {}),
            "turn_signal": dict(row.get("turn_signal", {}) or {}),
            "turn_intent_class": str(
                (
                    (row.get("turn_signal", {}) if isinstance(row.get("turn_signal"), dict) else {}).get(
                        "turn_intent_class",
                        "",
                    )
                )
                or "",
            ),
            "turn_reward": (
                (row.get("turn_signal", {}) if isinstance(row.get("turn_signal"), dict) else {}).get("turn_reward")
            ),
        },
        "encounter_profile": encounter_profile,
        "expected_action": {
            "action_name": action.get("action_name"),
            "candidate_id": action.get("candidate_id"),
            "card_name": action.get("card_name"),
            "card_index": action.get("card_index"),
            "target_name": action.get("target_name"),
            "target_index": action.get("target_index"),
            "confidence": action.get("confidence"),
            "decision_tags": list(action.get("decision_tags", []) or []),
            "label_quality": action.get("label_quality"),
        },
        "teacher": {
            "best_action": teacher_best,
            "best_line": list(teacher.get("best_line", []) or []),
            "ranked_candidates": list(teacher.get("ranked_candidates", []) or []),
            "encounter_profile": encounter_profile,
            "search_metadata": dict(teacher.get("search_metadata", {}) or {}),
            "matches_expected": teacher_choice_matches(action, teacher_best),
        },
        "public_state": public_state,
        "before_state": dict(row.get("before_state", {}) or {}),
        "candidate_context": dict(row.get("candidate_context", {}) or {}),
        "transition_summary": dict(row.get("transition_summary", {}) or {}),
    }


def main() -> int:
    args = parse_args()
    rows = load_jsonl(Path(args.input).resolve())
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    match_count = 0
    skipped = 0
    by_tag: Counter[str] = Counter()
    by_turn_intent: Counter[str] = Counter()

    with output_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            action = dict(row.get("action", {}) or {})
            confidence = float(action.get("confidence", 0.0) or 0.0)
            state = dict(row.get("before_state", {}) or {})
            if str(row.get("previous_screen", "")).upper() != "COMBAT":
                skipped += 1
                continue
            if confidence < float(args.min_confidence):
                skipped += 1
                continue
            if str(state.get("screen", "")).upper() != "COMBAT":
                skipped += 1
                continue

            teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
            if not isinstance(teacher, dict) or not teacher.get("available"):
                skipped += 1
                continue

            built = build_row(row, teacher)
            handle.write(json.dumps(built, ensure_ascii=False) + "\n")
            written += 1
            if bool((built.get("teacher", {}) or {}).get("matches_expected")):
                match_count += 1
            for tag in list((built.get("expected_action", {}) or {}).get("decision_tags", []) or []):
                by_tag[str(tag)] += 1
            intent_class = str((built.get("metadata", {}) or {}).get("turn_intent_class", "") or "").strip()
            if intent_class:
                by_turn_intent[intent_class] += 1
            if args.limit and args.limit > 0 and written >= int(args.limit):
                break

    print(f"Rows scanned: {len(rows)}")
    print(f"Teacher labels written: {written}")
    print(f"Teacher/expected matches: {match_count}")
    print(f"Match rate: {(match_count / written):.3f}" if written else "Match rate: 0.000")
    print(f"Skipped: {skipped}")
    print(f"Output: {output_path}")
    if by_tag:
        print("Decision tags:")
        for label, count in by_tag.most_common():
            print(f"  - {label}: {count}")
    if by_turn_intent:
        print("Turn intent classes:")
        for label, count in by_turn_intent.most_common():
            print(f"  - {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
