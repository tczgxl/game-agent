from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_RL_DATASET

DEFAULT_INPUT = COMBAT_RL_DATASET
RICH_FEATURE_NAMES = (
    "relic_count",
    "draw_pile_count",
    "discard_pile_count",
    "exhaust_pile_count",
    "player_power_count",
    "player_buff_count",
    "player_debuff_count",
    "player_strength",
    "player_dexterity",
    "player_artifact",
    "player_vulnerable",
    "player_weak",
    "player_frail",
    "player_poison",
    "enemy_power_count_total",
    "enemy_buff_count_total",
    "enemy_debuff_count_total",
    "enemy_strength_total",
    "enemy_artifact_total",
    "enemy_vulnerable_total",
    "enemy_weak_total",
    "enemy_poison_total",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit exported STS2 combat RL samples for feature coverage and dataset quality."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat RL samples JSONL. Defaults to the adapter runtime combat_rl_samples.jsonl file.",
    )
    parser.add_argument(
        "--max-issues",
        type=int,
        default=12,
        help="Maximum number of issue examples to print per category.",
    )
    return parser.parse_args()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
            else:
                raise ValueError(f"Line {line_number} is not a JSON object.")
    return rows


def is_nonzero(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return abs(float(value)) > 1e-9
    return bool(value)


def format_ratio(count: int, total: int) -> str:
    if total <= 0:
        return "0/0 (0.0%)"
    return f"{count}/{total} ({(100.0 * count / total):.1f}%)"


def short_issue_list(values: list[str], limit: int) -> list[str]:
    return values[: max(0, limit)]


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    rows = load_jsonl(input_path)
    if not rows:
        raise ValueError("No rows found in dataset.")

    source_counts: Counter[str] = Counter()
    teacher_source_counts: Counter[str] = Counter()
    teacher_action_counts: Counter[str] = Counter()
    candidate_action_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    encounter_counts: Counter[str] = Counter()
    rich_encounter_counts: Counter[str] = Counter()
    candidate_count_values: list[int] = []
    feature_presence: Counter[str] = Counter()
    feature_nonzero: Counter[str] = Counter()
    observation_feature_sets: Counter[tuple[str, ...]] = Counter()
    candidate_feature_sets: Counter[tuple[str, ...]] = Counter()
    duplicate_dedupe_keys: Counter[str] = Counter()
    target_source_counts: Counter[str] = Counter()
    ranking_coverage = Counter()
    continuation_coverage = Counter()
    turn_intent_counts: Counter[str] = Counter()
    turn_reward_values: list[float] = []

    issue_examples: dict[str, list[str]] = defaultdict(list)
    scenario_names: list[str] = []

    for row in rows:
        scenario_name = str(row.get("scenario_name", "unnamed"))
        scenario_names.append(scenario_name)
        metadata = dict(row.get("metadata", {}) or {})
        observation = dict(row.get("observation", {}) or {})
        scalars = dict(observation.get("scalars", {}) or {})
        candidates = [candidate for candidate in list(row.get("candidates", []) or []) if isinstance(candidate, dict)]
        teacher = dict(row.get("teacher", {}) or {})
        targets = dict(row.get("targets", {}) or {})
        training_signal = row.get("training_signal", {}) if isinstance(row.get("training_signal"), dict) else {}

        source_counts[str(metadata.get("fixture_type", "unknown") or "unknown")] += 1
        teacher_source_counts[str(teacher.get("source", "unknown") or "unknown")] += 1
        teacher_action_counts[str(teacher.get("action_name", "unknown") or "unknown")] += 1
        candidate_count_values.append(len(candidates))

        for tag in list(metadata.get("capture_tags", []) or []):
            normalized_tag = str(tag).strip()
            if normalized_tag:
                tag_counts[normalized_tag] += 1

        combat_summary = metadata.get("combat_summary")
        if isinstance(combat_summary, dict):
            encounter_signature = str(combat_summary.get("encounter_signature", "") or "").strip()
            if encounter_signature:
                encounter_counts[encounter_signature] += 1

        observation_feature_sets.update(
            [tuple(str(item) for item in list(observation.get("observation_feature_names", []) or []))]
        )
        candidate_feature_sets.update(
            [tuple(str(item) for item in list(row.get("candidate_feature_names", []) or []))]
        )

        dedupe_key = str(metadata.get("dedupe_key", "") or "").strip()
        if dedupe_key:
            duplicate_dedupe_keys[dedupe_key] += 1

        for action_name in (
            str(candidate.get("action_name", "unknown") or "unknown")
            for candidate in candidates
        ):
            candidate_action_counts[action_name] += 1

        for feature_name, value in scalars.items():
            feature_presence[str(feature_name)] += 1
            if is_nonzero(value):
                feature_nonzero[str(feature_name)] += 1

        has_rich_signal = any(is_nonzero(scalars.get(feature_name, 0)) for feature_name in RICH_FEATURE_NAMES)
        if has_rich_signal and isinstance(combat_summary, dict):
            encounter_signature = str(combat_summary.get("encounter_signature", "") or "").strip()
            if encounter_signature:
                rich_encounter_counts[encounter_signature] += 1

        if not candidates:
            issue_examples["rows_without_candidates"].append(scenario_name)

        candidate_ids = [str(candidate.get("candidate_id", "") or "") for candidate in candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            issue_examples["rows_with_duplicate_candidate_ids"].append(scenario_name)

        teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()
        ranked_candidates = [
            item for item in list(teacher.get("ranked_candidates", []) or []) if isinstance(item, dict)
        ]
        if ranked_candidates:
            ranking_coverage["rows_with_ranked_candidates"] += 1
        if list(teacher.get("top_candidate_ids", []) or []):
            ranking_coverage["rows_with_top_candidate_ids"] += 1
        if any(item.get("regret") is not None for item in ranked_candidates):
            ranking_coverage["rows_with_regret"] += 1
        if any(item.get("teacher_score") is not None for item in ranked_candidates):
            ranking_coverage["rows_with_teacher_score"] += 1

        target_source = str(targets.get("target_source", "") or "").strip()
        if target_source:
            target_source_counts[target_source] += 1
        for target_key in ("win_prob_target", "expected_hp_loss_target", "expected_potion_cost_target"):
            if targets.get(target_key) is not None:
                continuation_coverage[target_key] += 1

        turn_intent_class = str(
            training_signal.get("turn_intent_class", metadata.get("turn_intent_class", ""))
            or ""
        ).strip()
        if turn_intent_class:
            turn_intent_counts[turn_intent_class] += 1
        turn_reward = training_signal.get("turn_reward", metadata.get("turn_reward"))
        if isinstance(turn_reward, (int, float)) and not isinstance(turn_reward, bool):
            turn_reward_values.append(float(turn_reward))

        if not teacher_candidate_id:
            issue_examples["rows_without_teacher_candidate"].append(scenario_name)
        elif teacher_candidate_id not in set(candidate_ids):
            issue_examples["teacher_candidate_missing_from_candidates"].append(
                f"{scenario_name} -> {teacher_candidate_id}"
            )

    duplicate_key_count = sum(1 for count in duplicate_dedupe_keys.values() if count > 1)
    unique_scenarios = len(set(scenario_names))
    row_count = len(rows)

    print(f"Dataset: {input_path}")
    print(f"Rows: {row_count}")
    print(f"Unique scenarios: {unique_scenarios}")
    print(
        "Candidates per row: "
        f"min={min(candidate_count_values)} "
        f"avg={mean(candidate_count_values):.2f} "
        f"max={max(candidate_count_values)}"
    )
    print(f"Duplicate dedupe keys: {duplicate_key_count}")

    print("\nSources:")
    for key, count in source_counts.most_common():
        print(f"  - {key}: {count}")

    print("\nTeacher:")
    for key, count in teacher_source_counts.most_common():
        print(f"  - source {key}: {count}")
    for key, count in teacher_action_counts.most_common():
        print(f"  - action {key}: {count}")

    print("\nRanking label coverage:")
    print(f"  - ranked_candidates: {format_ratio(ranking_coverage.get('rows_with_ranked_candidates', 0), row_count)}")
    print(f"  - top_candidate_ids: {format_ratio(ranking_coverage.get('rows_with_top_candidate_ids', 0), row_count)}")
    print(f"  - regret fields: {format_ratio(ranking_coverage.get('rows_with_regret', 0), row_count)}")
    print(f"  - teacher scores: {format_ratio(ranking_coverage.get('rows_with_teacher_score', 0), row_count)}")

    print("\nContinuation target coverage:")
    for target_key in ("win_prob_target", "expected_hp_loss_target", "expected_potion_cost_target"):
        print(f"  - {target_key}: {format_ratio(continuation_coverage.get(target_key, 0), row_count)}")
    if target_source_counts:
        for key, count in target_source_counts.most_common():
            print(f"  - source {key}: {count}")

    print("\nTurn signal coverage:")
    print(f"  - turn_intent_class: {format_ratio(sum(turn_intent_counts.values()), row_count)}")
    print(f"  - turn_reward: {format_ratio(len(turn_reward_values), row_count)}")
    if turn_reward_values:
        print(
            "  - turn_reward stats: "
            f"min={min(turn_reward_values):.4f} "
            f"avg={(sum(turn_reward_values) / len(turn_reward_values)):.4f} "
            f"max={max(turn_reward_values):.4f}"
        )
    if turn_intent_counts:
        print("  - turn_intent distribution:")
        for key, count in turn_intent_counts.most_common():
            print(f"    {key}: {count}")

    print("\nCandidate actions:")
    for key, count in candidate_action_counts.most_common():
        print(f"  - {key}: {count}")

    if tag_counts:
        print("\nCapture tags:")
        for key, count in tag_counts.most_common(15):
            print(f"  - {key}: {count}")

    if encounter_counts:
        print("\nEncounter coverage:")
        for key, count in encounter_counts.most_common(15):
            print(f"  - {key}: {count}")

    print("\nFeature schema:")
    print(f"  - observation feature layouts: {len(observation_feature_sets)}")
    if observation_feature_sets:
        layout, count = observation_feature_sets.most_common(1)[0]
        print(f"  - dominant observation layout: {len(layout)} features across {count} rows")
    print(f"  - candidate feature layouts: {len(candidate_feature_sets)}")
    if candidate_feature_sets:
        layout, count = candidate_feature_sets.most_common(1)[0]
        print(f"  - dominant candidate layout: {len(layout)} features across {count} rows")

    print("\nRich feature coverage:")
    for feature_name in RICH_FEATURE_NAMES:
        present = feature_presence.get(feature_name, 0)
        nonzero = feature_nonzero.get(feature_name, 0)
        if present == 0:
            print(f"  - {feature_name}: missing from dataset")
            continue
        print(
            f"  - {feature_name}: "
            f"present={format_ratio(present, row_count)} "
            f"nonzero={format_ratio(nonzero, row_count)}"
        )

    if rich_encounter_counts:
        print("\nEncounters with non-zero rich features:")
        for key, count in rich_encounter_counts.most_common(15):
            print(f"  - {key}: {count}")
    else:
        print("\nEncounters with non-zero rich features:")
        print("  - none yet")

    print("\nIssue summary:")
    if not issue_examples:
        print("  - no structural issues detected")
    else:
        for issue_key, items in sorted(issue_examples.items()):
            print(f"  - {issue_key}: {len(items)}")
            for item in short_issue_list(items, args.max_issues):
                print(f"    {item}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
