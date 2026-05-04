from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_LINEAR_CANDIDATE_POLICY, COMBAT_RL_DATASET

DEFAULT_INPUT = COMBAT_RL_DATASET
DEFAULT_OUTPUT = COMBAT_LINEAR_CANDIDATE_POLICY


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train a linear candidate ranker for STS2 combat RL samples."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat RL samples JSONL. Defaults to the adapter runtime combat_rl_samples.jsonl file.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Path to output JSON policy. Defaults to the adapter runtime combat_linear_ranker_policy.json file.",
    )
    parser.add_argument("--epochs", type=int, default=400, help="Number of optimization epochs.")
    parser.add_argument("--lr", type=float, default=0.05, help="Learning rate.")
    parser.add_argument("--l2", type=float, default=1e-4, help="L2 regularization strength.")
    parser.add_argument(
        "--smoke-weight",
        type=float,
        default=24.0,
        help="Per-row training weight for fixture_type=smoke_scenario rows.",
    )
    parser.add_argument(
        "--teacher-label-weight",
        type=float,
        default=16.0,
        help="Per-row training weight for fixture_type=teacher_label rows.",
    )
    parser.add_argument(
        "--local-teacher-weight",
        type=float,
        default=0.25,
        help="Per-row training weight for rows whose teacher_source=local_teacher.",
    )
    parser.add_argument(
        "--manual-label-weight",
        type=float,
        default=12.0,
        help="Per-row training weight for rows whose teacher_source=manual_label_queue.",
    )
    parser.add_argument(
        "--teacher-approved-rank-1-weight",
        type=float,
        default=1.0,
        help="Extra multiplier for teacher rows whose approved/chosen rank is 1.",
    )
    parser.add_argument(
        "--teacher-approved-rank-2-weight",
        type=float,
        default=1.0,
        help="Extra multiplier for teacher rows whose approved/chosen rank is 2.",
    )
    parser.add_argument(
        "--teacher-approved-rank-3-weight",
        type=float,
        default=1.0,
        help="Extra multiplier for teacher rows whose approved/chosen rank is 3.",
    )
    parser.add_argument(
        "--focus-encounter",
        action="append",
        default=[],
        help=(
            "Encounter profile id or encounter signature to emphasize during training. "
            "Can be repeated."
        ),
    )
    parser.add_argument(
        "--focus-encounter-weight",
        type=float,
        default=3.0,
        help="Additional multiplier for rows matching --focus-encounter.",
    )
    parser.add_argument(
        "--low-hp-loss-threshold",
        type=float,
        default=0.12,
        help="Rows at or below this normalized HP loss are treated as high-value lines.",
    )
    parser.add_argument(
        "--low-hp-loss-weight",
        type=float,
        default=2.0,
        help="Multiplier for rows whose normalized HP loss is at or below --low-hp-loss-threshold.",
    )
    parser.add_argument(
        "--high-hp-loss-threshold",
        type=float,
        default=0.30,
        help="Rows at or above this normalized HP loss are treated as poor trades.",
    )
    parser.add_argument(
        "--high-hp-loss-weight",
        type=float,
        default=0.6,
        help="Multiplier for rows whose normalized HP loss is at or above --high-hp-loss-threshold.",
    )
    parser.add_argument(
        "--reward-weight-scale",
        type=float,
        default=0.35,
        help=(
            "Scale used to translate per-turn reward into sample weight. "
            "Final multiplier is clamp(1 + reward*scale, 0.4, 2.0)."
        ),
    )
    parser.add_argument(
        "--intent-zero-loss-weight",
        type=float,
        default=1.15,
        help="Extra multiplier for turn_intent_class=output_zero_loss rows.",
    )
    parser.add_argument(
        "--intent-low-loss-weight",
        type=float,
        default=1.05,
        help="Extra multiplier for turn_intent_class=output_low_loss rows.",
    )
    parser.add_argument(
        "--intent-mid-loss-weight",
        type=float,
        default=0.95,
        help="Extra multiplier for turn_intent_class=output_mid_loss rows.",
    )
    parser.add_argument(
        "--intent-all-in-weight",
        type=float,
        default=0.9,
        help="Extra multiplier for turn_intent_class=output_all_in rows.",
    )
    parser.add_argument(
        "--intent-transition-weight",
        type=float,
        default=1.2,
        help="Extra multiplier for turn_intent_class=transition_setup rows.",
    )
    parser.add_argument(
        "--intent-cycle-weight",
        type=float,
        default=1.25,
        help="Extra multiplier for turn_intent_class=cycle_setup rows.",
    )
    parser.add_argument(
        "--intent-finisher-weight",
        type=float,
        default=1.35,
        help="Extra multiplier for turn_intent_class=boss_finisher rows.",
    )
    parser.add_argument(
        "--log-every",
        type=int,
        default=50,
        help="Print one training update every N epochs. Use 0 to disable periodic logs.",
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=128,
        help="Minimum usable training rows required before training proceeds.",
    )
    parser.add_argument(
        "--min-play-card-samples",
        type=int,
        default=64,
        help="Minimum usable rows whose teacher action is play_card.",
    )
    parser.add_argument(
        "--allow-small-dataset",
        action="store_true",
        help="Allow training to continue even when dataset-health floors are not met.",
    )
    return parser.parse_args()


def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def _normalize_focus_encounters(values: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    normalized = {
        str(value or "").strip().lower()
        for value in list(values or [])
        if str(value or "").strip()
    }
    return tuple(sorted(normalized))


def _encounter_focus_keys(metadata: dict) -> set[str]:
    keys: set[str] = set()

    def add(value: object) -> None:
        text = str(value or "").strip().lower()
        if text:
            keys.add(text)
            if "__" in text:
                for part in text.split("__"):
                    part = str(part or "").strip().lower()
                    if part:
                        keys.add(part)

    add(metadata.get("teacher_encounter_profile_id"))
    add(metadata.get("encounter_profile_id"))
    add(metadata.get("encounter_signature"))

    combat_summary = metadata.get("combat_summary", {}) if isinstance(metadata.get("combat_summary"), dict) else {}
    add(combat_summary.get("encounter_signature"))
    for name in list(combat_summary.get("enemy_names", []) or []):
        add(name)

    encounter_outcome = metadata.get("encounter_outcome", {}) if isinstance(metadata.get("encounter_outcome"), dict) else {}
    add(encounter_outcome.get("encounter_profile_id"))
    add(encounter_outcome.get("encounter_signature"))
    return keys


def _normalized_hp_loss(row: dict) -> float | None:
    targets = row.get("targets", {}) if isinstance(row.get("targets"), dict) else {}
    value = targets.get("expected_hp_loss_target")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0.0, float(value))

    metadata = dict(row.get("metadata", {}) or {})
    encounter_outcome = metadata.get("encounter_outcome", {}) if isinstance(metadata.get("encounter_outcome"), dict) else {}
    value = encounter_outcome.get("normalized_hp_loss")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0.0, float(value))
    return None


def _matches_focus_encounter(metadata: dict, focus_encounters: tuple[str, ...]) -> bool:
    if not focus_encounters:
        return False
    focus_keys = _encounter_focus_keys(metadata)
    if not focus_keys:
        return False
    return any(item in focus_keys for item in focus_encounters)


def _turn_intent_class(row: dict) -> str:
    training_signal = row.get("training_signal", {}) if isinstance(row.get("training_signal"), dict) else {}
    intent_class = str(training_signal.get("turn_intent_class", "") or "").strip().lower()
    if intent_class:
        return intent_class
    metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
    return str(metadata.get("turn_intent_class", "") or "").strip().lower() or "output_mid_loss"


def _turn_reward(row: dict) -> float | None:
    training_signal = row.get("training_signal", {}) if isinstance(row.get("training_signal"), dict) else {}
    value = training_signal.get("turn_reward")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
    value = metadata.get("turn_reward")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _intent_weight_multiplier(
    intent_class: str,
    *,
    intent_zero_loss_weight: float,
    intent_low_loss_weight: float,
    intent_mid_loss_weight: float,
    intent_all_in_weight: float,
    intent_transition_weight: float,
    intent_cycle_weight: float,
    intent_finisher_weight: float,
) -> float:
    normalized = str(intent_class or "").strip().lower()
    if normalized == "output_zero_loss":
        return max(0.05, float(intent_zero_loss_weight))
    if normalized == "output_low_loss":
        return max(0.05, float(intent_low_loss_weight))
    if normalized == "output_all_in":
        return max(0.05, float(intent_all_in_weight))
    if normalized == "transition_setup":
        return max(0.05, float(intent_transition_weight))
    if normalized == "cycle_setup":
        return max(0.05, float(intent_cycle_weight))
    if normalized == "boss_finisher":
        return max(0.05, float(intent_finisher_weight))
    return max(0.05, float(intent_mid_loss_weight))


def _teacher_approved_rank(row: dict) -> int | None:
    metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
    explicit_rank = metadata.get("approved_rank")
    if isinstance(explicit_rank, int) and explicit_rank > 0:
        return int(explicit_rank)

    teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
    teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()
    ranked_candidates = teacher.get("ranked_candidates", []) if isinstance(teacher.get("ranked_candidates"), list) else []
    if teacher_candidate_id and ranked_candidates:
        for item in ranked_candidates:
            if not isinstance(item, dict):
                continue
            if str(item.get("candidate_id", "") or "").strip() != teacher_candidate_id:
                continue
            rank_value = item.get("rank")
            if isinstance(rank_value, int) and rank_value > 0:
                return int(rank_value)
            break
    return None


def _sample_weight(
    row: dict,
    *,
    smoke_weight: float,
    teacher_label_weight: float,
    local_teacher_weight: float,
    manual_label_weight: float,
    focus_encounters: tuple[str, ...],
    focus_encounter_weight: float,
    low_hp_loss_threshold: float,
    low_hp_loss_weight: float,
    high_hp_loss_threshold: float,
    high_hp_loss_weight: float,
    reward_weight_scale: float,
    intent_zero_loss_weight: float,
    intent_low_loss_weight: float,
    intent_mid_loss_weight: float,
    intent_all_in_weight: float,
    intent_transition_weight: float,
    intent_cycle_weight: float,
    intent_finisher_weight: float,
    teacher_approved_rank_1_weight: float,
    teacher_approved_rank_2_weight: float,
    teacher_approved_rank_3_weight: float,
) -> float:
    metadata = dict(row.get("metadata", {}) or {})
    fixture_type = str(metadata.get("fixture_type", "") or "").strip().lower()
    teacher_source = str(metadata.get("teacher_source", "") or "").strip().lower()
    weight = 1.0
    if teacher_source == "local_teacher":
        weight = float(local_teacher_weight)
    elif teacher_source == "manual_label_queue":
        weight = max(weight, float(manual_label_weight))
    elif teacher_source == "teacher_label_asset":
        weight = max(weight, float(teacher_label_weight))
    if fixture_type == "smoke_scenario":
        weight = max(weight, float(smoke_weight))
    if fixture_type == "teacher_label":
        weight = max(weight, float(teacher_label_weight))
    if focus_encounters and _matches_focus_encounter(metadata, focus_encounters):
        weight *= max(0.0, float(focus_encounter_weight))

    hp_loss = _normalized_hp_loss(row)
    if hp_loss is not None:
        if hp_loss <= float(low_hp_loss_threshold):
            weight *= max(0.0, float(low_hp_loss_weight))
        elif hp_loss >= float(high_hp_loss_threshold):
            weight *= max(0.0, float(high_hp_loss_weight))

    intent_class = _turn_intent_class(row)
    weight *= _intent_weight_multiplier(
        intent_class,
        intent_zero_loss_weight=float(intent_zero_loss_weight),
        intent_low_loss_weight=float(intent_low_loss_weight),
        intent_mid_loss_weight=float(intent_mid_loss_weight),
        intent_all_in_weight=float(intent_all_in_weight),
        intent_transition_weight=float(intent_transition_weight),
        intent_cycle_weight=float(intent_cycle_weight),
        intent_finisher_weight=float(intent_finisher_weight),
    )

    turn_reward = _turn_reward(row)
    if turn_reward is not None:
        reward_factor = 1.0 + (float(turn_reward) * float(reward_weight_scale))
        reward_factor = max(0.4, min(2.0, reward_factor))
        weight *= reward_factor

    approved_rank = _teacher_approved_rank(row)
    if approved_rank == 1:
        weight *= max(0.05, float(teacher_approved_rank_1_weight))
    elif approved_rank == 2:
        weight *= max(0.05, float(teacher_approved_rank_2_weight))
    elif approved_rank == 3:
        weight *= max(0.05, float(teacher_approved_rank_3_weight))
    return max(0.05, float(weight))


def _fixture_type(row: dict) -> str:
    metadata = dict(row.get("metadata", {}) or {})
    fixture_type = str(metadata.get("fixture_type", "") or "").strip().lower()
    return fixture_type or "unknown"


def _teacher_source(row: dict) -> str:
    metadata = dict(row.get("metadata", {}) or {})
    teacher_source = str(metadata.get("teacher_source", "") or "").strip().lower()
    return teacher_source or "unknown"


def _teacher_action_name(
    teacher: dict,
    *,
    candidate_action_names: list[str],
    label_index: int | None,
    teacher_candidate_id: str,
) -> str:
    action_name = str(teacher.get("action_name", "") or "").strip()
    if action_name:
        return action_name
    if isinstance(label_index, int) and 0 <= label_index < len(candidate_action_names):
        action_name = str(candidate_action_names[label_index] or "").strip()
        if action_name:
            return action_name
    candidate_prefix = teacher_candidate_id.split("|", 1)[0].strip()
    return candidate_prefix or "unknown"


def _sorted_count_dict(counter: Counter[str]) -> dict[str, int]:
    return {str(key): int(count) for key, count in counter.most_common()}


def summarize_dataset(rows: list[dict], samples: list[dict]) -> dict:
    fixture_counts: Counter[str] = Counter()
    teacher_source_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    hp_loss_bucket_counts: Counter[str] = Counter()
    turn_intent_counts: Counter[str] = Counter()
    weighted_fixture_counts: dict[str, float] = {}
    weighted_teacher_source_counts: dict[str, float] = {}
    weighted_turn_intent_counts: dict[str, float] = {}
    unique_scenarios: set[str] = set()
    candidate_counts: list[int] = []
    total_weight = 0.0
    encounter_outcome_rows = 0
    focus_encounter_rows = 0
    reward_values: list[float] = []

    for sample in samples:
        fixture_type = str(sample.get("fixture_type", "unknown") or "unknown")
        teacher_source = str(sample.get("teacher_source", "unknown") or "unknown")
        teacher_action_name = str(sample.get("teacher_action_name", "unknown") or "unknown")
        sample_weight = float(sample.get("sample_weight", 1.0) or 1.0)
        turn_intent_class = str(sample.get("turn_intent_class", "output_mid_loss") or "output_mid_loss")
        fixture_counts[fixture_type] += 1
        teacher_source_counts[teacher_source] += 1
        action_counts[teacher_action_name] += 1
        turn_intent_counts[turn_intent_class] += 1
        weighted_fixture_counts[fixture_type] = weighted_fixture_counts.get(fixture_type, 0.0) + sample_weight
        weighted_teacher_source_counts[teacher_source] = (
            weighted_teacher_source_counts.get(teacher_source, 0.0) + sample_weight
        )
        weighted_turn_intent_counts[turn_intent_class] = (
            weighted_turn_intent_counts.get(turn_intent_class, 0.0) + sample_weight
        )
        unique_scenarios.add(str(sample.get("scenario_name", "unnamed") or "unnamed"))
        candidate_counts.append(len(sample.get("candidate_ids", [])))
        total_weight += sample_weight
        if sample.get("normalized_hp_loss") is not None:
            encounter_outcome_rows += 1
        if bool(sample.get("focus_encounter_hit")):
            focus_encounter_rows += 1
        turn_reward = sample.get("turn_reward")
        if isinstance(turn_reward, (int, float)) and not isinstance(turn_reward, bool):
            reward_values.append(float(turn_reward))
        hp_loss_bucket = str(sample.get("hp_loss_bucket", "") or "").strip().lower()
        if hp_loss_bucket:
            hp_loss_bucket_counts[hp_loss_bucket] += 1

    usable_sample_count = len(samples)
    raw_row_count = len(rows)
    return {
        "raw_row_count": raw_row_count,
        "usable_sample_count": usable_sample_count,
        "skipped_row_count": max(0, raw_row_count - usable_sample_count),
        "usable_ratio": round((usable_sample_count / raw_row_count), 6) if raw_row_count else 0.0,
        "unique_scenario_count": len(unique_scenarios),
        "teacher_action_counts": _sorted_count_dict(action_counts),
        "fixture_type_counts": _sorted_count_dict(fixture_counts),
        "teacher_source_counts": _sorted_count_dict(teacher_source_counts),
        "hp_loss_bucket_counts": _sorted_count_dict(hp_loss_bucket_counts),
        "turn_intent_counts": _sorted_count_dict(turn_intent_counts),
        "weighted_fixture_type_counts": {
            key: round(float(weight), 3)
            for key, weight in sorted(weighted_fixture_counts.items(), key=lambda item: (-item[1], item[0]))
        },
        "weighted_teacher_source_counts": {
            key: round(float(weight), 3)
            for key, weight in sorted(weighted_teacher_source_counts.items(), key=lambda item: (-item[1], item[0]))
        },
        "weighted_turn_intent_counts": {
            key: round(float(weight), 3)
            for key, weight in sorted(weighted_turn_intent_counts.items(), key=lambda item: (-item[1], item[0]))
        },
        "total_sample_weight": round(float(total_weight), 3),
        "encounter_outcome_rows": encounter_outcome_rows,
        "focus_encounter_rows": focus_encounter_rows,
        "turn_reward_avg": round(sum(reward_values) / len(reward_values), 6) if reward_values else 0.0,
        "turn_reward_min": round(min(reward_values), 6) if reward_values else 0.0,
        "turn_reward_max": round(max(reward_values), 6) if reward_values else 0.0,
        "candidate_count_min": min(candidate_counts) if candidate_counts else 0,
        "candidate_count_max": max(candidate_counts) if candidate_counts else 0,
        "candidate_count_avg": round(sum(candidate_counts) / len(candidate_counts), 3) if candidate_counts else 0.0,
    }


def apply_dataset_health_checks(
    dataset_summary: dict,
    *,
    min_samples: int,
    min_play_card_samples: int,
    allow_small_dataset: bool,
) -> dict:
    usable_sample_count = int(dataset_summary.get("usable_sample_count", 0) or 0)
    teacher_action_counts = dict(dataset_summary.get("teacher_action_counts", {}) or {})
    play_card_count = int(teacher_action_counts.get("play_card", 0) or 0)
    end_turn_count = int(teacher_action_counts.get("end_turn", 0) or 0)

    errors: list[str] = []
    warnings: list[str] = []
    if usable_sample_count < max(1, int(min_samples)):
        errors.append(
            f"usable training rows below minimum floor ({usable_sample_count} < {max(1, int(min_samples))})"
        )
    if play_card_count < max(1, int(min_play_card_samples)):
        errors.append(
            f"play_card supervision rows below minimum floor ({play_card_count} < {max(1, int(min_play_card_samples))})"
        )
    if end_turn_count == 0:
        warnings.append("dataset has no end_turn teacher rows; end-turn ranking will rely entirely on non-end-turn negatives")

    if errors and not allow_small_dataset:
        joined = "; ".join(errors)
        raise ValueError(f"Dataset health check failed: {joined}. Pass --allow-small-dataset to override.")

    return {
        "status": "override" if errors else "ok",
        "errors": errors,
        "warnings": warnings,
        "min_samples": max(1, int(min_samples)),
        "min_play_card_samples": max(1, int(min_play_card_samples)),
        "allow_small_dataset": bool(allow_small_dataset),
    }


def extract_samples(
    rows: list[dict],
    *,
    smoke_weight: float,
    teacher_label_weight: float,
    local_teacher_weight: float,
    manual_label_weight: float,
    focus_encounters: tuple[str, ...],
    focus_encounter_weight: float,
    low_hp_loss_threshold: float,
    low_hp_loss_weight: float,
    high_hp_loss_threshold: float,
    high_hp_loss_weight: float,
    reward_weight_scale: float,
    intent_zero_loss_weight: float,
    intent_low_loss_weight: float,
    intent_mid_loss_weight: float,
    intent_all_in_weight: float,
    intent_transition_weight: float,
    intent_cycle_weight: float,
    intent_finisher_weight: float,
    teacher_approved_rank_1_weight: float,
    teacher_approved_rank_2_weight: float,
    teacher_approved_rank_3_weight: float,
) -> tuple[list[str], list[str], list[dict]]:
    candidate_feature_names: list[str] | None = None
    observation_feature_names: list[str] | None = None
    samples: list[dict] = []

    for row in rows:
        candidates = list(row.get("candidates", []) or [])
        teacher = dict(row.get("teacher", {}) or {})
        observation = dict(row.get("observation", {}) or {})
        observation_scalars = dict(observation.get("scalars", {}) or {})
        metadata = dict(row.get("metadata", {}) or {})
        teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()
        if not candidates or not teacher_candidate_id:
            continue

        if candidate_feature_names is None:
            candidate_feature_names = list(row.get("candidate_feature_names", []) or [])
            if not candidate_feature_names and isinstance(candidates[0], dict):
                candidate_feature_names = list(dict(candidates[0].get("features", {}) or {}).keys())
        if observation_feature_names is None:
            observation_feature_names = list(observation.get("observation_feature_names", []) or [])
            if not observation_feature_names:
                observation_feature_names = list(observation_scalars.keys())
        if not candidate_feature_names or not observation_feature_names:
            raise ValueError("Missing feature names in dataset.")

        label_index = None
        candidate_matrix: list[list[float]] = []
        candidate_ids: list[str] = []
        candidate_action_names: list[str] = []
        labels: list[str] = []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            features = dict(candidate.get("features", {}) or {})
            candidate_matrix.append(
                [float(features.get(name, 0.0) or 0.0) for name in candidate_feature_names]
            )
            candidate_id = str(candidate.get("candidate_id", "") or "")
            candidate_ids.append(candidate_id)
            candidate_action_names.append(str(candidate.get("action_name", "") or "").strip())
            labels.append(str(candidate.get("label", "")))
            if candidate_id.strip() == teacher_candidate_id:
                label_index = len(candidate_matrix) - 1

        if label_index is None:
            continue

        observation_vector = np.asarray(
            [float(observation_scalars.get(name, 0.0) or 0.0) for name in observation_feature_names],
            dtype=np.float64,
        )
        hp_loss = _normalized_hp_loss(row)
        focus_hit = _matches_focus_encounter(metadata, focus_encounters)
        turn_intent_class = _turn_intent_class(row)
        turn_reward = _turn_reward(row)
        if hp_loss is None:
            hp_loss_bucket = "unknown"
        elif hp_loss <= float(low_hp_loss_threshold):
            hp_loss_bucket = "low"
        elif hp_loss >= float(high_hp_loss_threshold):
            hp_loss_bucket = "high"
        else:
            hp_loss_bucket = "mid"
        samples.append(
            {
                "scenario_name": str(row.get("scenario_name", "unnamed")),
                "X_candidate": np.asarray(candidate_matrix, dtype=np.float64),
                "X_observation": observation_vector,
                "y": int(label_index),
                "candidate_ids": candidate_ids,
                "labels": labels,
                "sample_weight": _sample_weight(
                    row,
                    smoke_weight=smoke_weight,
                    teacher_label_weight=teacher_label_weight,
                    local_teacher_weight=local_teacher_weight,
                    manual_label_weight=manual_label_weight,
                    focus_encounters=focus_encounters,
                    focus_encounter_weight=focus_encounter_weight,
                    low_hp_loss_threshold=low_hp_loss_threshold,
                    low_hp_loss_weight=low_hp_loss_weight,
                    high_hp_loss_threshold=high_hp_loss_threshold,
                    high_hp_loss_weight=high_hp_loss_weight,
                    reward_weight_scale=reward_weight_scale,
                    intent_zero_loss_weight=intent_zero_loss_weight,
                    intent_low_loss_weight=intent_low_loss_weight,
                    intent_mid_loss_weight=intent_mid_loss_weight,
                    intent_all_in_weight=intent_all_in_weight,
                    intent_transition_weight=intent_transition_weight,
                    intent_cycle_weight=intent_cycle_weight,
                    intent_finisher_weight=intent_finisher_weight,
                    teacher_approved_rank_1_weight=teacher_approved_rank_1_weight,
                    teacher_approved_rank_2_weight=teacher_approved_rank_2_weight,
                    teacher_approved_rank_3_weight=teacher_approved_rank_3_weight,
                ),
                "fixture_type": _fixture_type(row),
                "teacher_source": _teacher_source(row),
                "normalized_hp_loss": hp_loss,
                "focus_encounter_hit": focus_hit,
                "hp_loss_bucket": hp_loss_bucket,
                "turn_intent_class": turn_intent_class,
                "turn_reward": turn_reward,
                "teacher_action_name": _teacher_action_name(
                    teacher,
                    candidate_action_names=candidate_action_names,
                    label_index=label_index,
                    teacher_candidate_id=teacher_candidate_id,
                ),
            }
        )

    if candidate_feature_names is None or observation_feature_names is None:
        raise ValueError("No usable training rows found.")
    return candidate_feature_names, observation_feature_names, samples


def compute_standardization(samples: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    candidate_rows = np.vstack([sample["X_candidate"] for sample in samples if sample["X_candidate"].size])
    observation_rows = np.vstack([sample["X_observation"][None, :] for sample in samples])

    candidate_mean = candidate_rows.mean(axis=0)
    candidate_std = candidate_rows.std(axis=0)
    candidate_std = np.where(candidate_std < 1e-8, 1.0, candidate_std)

    observation_mean = observation_rows.mean(axis=0)
    observation_std = observation_rows.std(axis=0)
    observation_std = np.where(observation_std < 1e-8, 1.0, observation_std)
    return candidate_mean, candidate_std, observation_mean, observation_std


def softmax(scores: np.ndarray) -> np.ndarray:
    shifted = scores - np.max(scores)
    exp_scores = np.exp(shifted)
    return exp_scores / np.sum(exp_scores)


def evaluate_samples(samples: list[dict], weights: np.ndarray) -> dict:
    correct = 0
    total = len(samples)
    losses: list[float] = []
    mistakes: list[dict] = []

    for sample in samples:
        scores = sample["X_std"] @ weights
        probs = softmax(scores)
        label_index = int(sample["y"])
        prediction = int(np.argmax(scores))
        losses.append(float(-math.log(max(float(probs[label_index]), 1e-12))))
        if prediction == label_index:
            correct += 1
        else:
            mistakes.append(
                {
                    "scenario_name": sample["scenario_name"],
                    "expected_candidate_id": sample["candidate_ids"][label_index],
                    "predicted_candidate_id": sample["candidate_ids"][prediction],
                    "expected_label": sample["labels"][label_index],
                    "predicted_label": sample["labels"][prediction],
                }
            )

    return {
        "accuracy": (correct / total) if total else 0.0,
        "avg_loss": (sum(losses) / len(losses)) if losses else 0.0,
        "mistakes": mistakes,
    }


def train_linear_ranker(
    samples: list[dict],
    epochs: int,
    lr: float,
    l2: float,
    log_every: int,
) -> np.ndarray:
    feature_count = int(samples[0]["X_std"].shape[1])
    weights = np.zeros(feature_count, dtype=np.float64)

    for epoch in range(1, epochs + 1):
        gradient = np.zeros_like(weights)
        total_loss = 0.0
        total_weight = 0.0

        for sample in samples:
            X = sample["X_std"]
            y = int(sample["y"])
            sample_weight = float(sample.get("sample_weight", 1.0) or 1.0)
            scores = X @ weights
            probs = softmax(scores)
            total_loss += sample_weight * -math.log(max(float(probs[y]), 1e-12))
            probs[y] -= 1.0
            gradient += sample_weight * (X.T @ probs)
            total_weight += sample_weight

        normalizer = max(total_weight, 1e-6)
        gradient = (gradient / normalizer) + (l2 * weights)
        total_loss = (total_loss / normalizer) + (0.5 * l2 * float(np.dot(weights, weights)))
        weights -= lr * gradient

        if log_every and (epoch == 1 or epoch % log_every == 0 or epoch == epochs):
            metrics = evaluate_samples(samples, weights)
            print(
                f"epoch={epoch:04d} loss={total_loss:.4f} "
                f"train_acc={metrics['accuracy']:.3f}"
            )

    return weights


def build_policy_payload(
    candidate_feature_names: list[str],
    observation_feature_names: list[str],
    weights_std: np.ndarray,
    candidate_mean: np.ndarray,
    candidate_std: np.ndarray,
    observation_mean: np.ndarray,
    observation_std: np.ndarray,
    metrics: dict,
    input_path: Path,
    dataset_summary: dict,
    training_config: dict,
) -> dict:
    candidate_count = len(candidate_feature_names)
    candidate_weights_std = np.asarray(weights_std[:candidate_count], dtype=np.float64)
    observation_weights_std = np.asarray(weights_std[candidate_count:], dtype=np.float64)

    raw_candidate_weights = candidate_weights_std / candidate_std
    raw_observation_weights = observation_weights_std / observation_std
    bias = float(
        -np.sum(candidate_weights_std * candidate_mean / candidate_std)
        - np.sum(observation_weights_std * observation_mean / observation_std)
    )

    candidate_weights = {
        feature_name: round(float(raw_candidate_weights[index]), 8)
        for index, feature_name in enumerate(candidate_feature_names)
        if abs(float(raw_candidate_weights[index])) > 1e-9
    }
    observation_weights = {
        feature_name: round(float(raw_observation_weights[index]), 8)
        for index, feature_name in enumerate(observation_feature_names)
        if abs(float(raw_observation_weights[index])) > 1e-9
    }

    sorted_features = sorted(
        [
            {
                "feature": f"candidate.{feature_name}",
                "weight": round(float(raw_candidate_weights[index]), 6),
            }
            for index, feature_name in enumerate(candidate_feature_names)
        ]
        + [
            {
                "feature": f"observation.{feature_name}",
                "weight": round(float(raw_observation_weights[index]), 6),
            }
            for index, feature_name in enumerate(observation_feature_names)
        ],
        key=lambda item: abs(item["weight"]),
        reverse=True,
    )

    return {
        "type": "linear_candidate_ranker",
        "name": "combat_linear_ranker_v2",
        "bias": round(bias, 8),
        "candidate_weights": candidate_weights,
        "observation_weights": observation_weights,
        "metadata": {
            "trained_from": str(input_path),
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "sample_count": 0,
            "train_accuracy": round(float(metrics.get("accuracy", 0.0)), 6),
            "avg_loss": round(float(metrics.get("avg_loss", 0.0)), 6),
            "dataset_summary": dataset_summary,
            "training_config": training_config,
            "top_features": sorted_features[:12],
            "mistakes": list(metrics.get("mistakes", [])),
        },
    }


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve()
    focus_encounters = _normalize_focus_encounters(args.focus_encounter)

    rows = load_jsonl(input_path)
    candidate_feature_names, observation_feature_names, samples = extract_samples(
        rows,
        smoke_weight=float(args.smoke_weight),
        teacher_label_weight=float(args.teacher_label_weight),
        local_teacher_weight=float(args.local_teacher_weight),
        manual_label_weight=float(args.manual_label_weight),
        focus_encounters=focus_encounters,
        focus_encounter_weight=float(args.focus_encounter_weight),
        low_hp_loss_threshold=float(args.low_hp_loss_threshold),
        low_hp_loss_weight=float(args.low_hp_loss_weight),
        high_hp_loss_threshold=float(args.high_hp_loss_threshold),
        high_hp_loss_weight=float(args.high_hp_loss_weight),
        reward_weight_scale=float(args.reward_weight_scale),
        intent_zero_loss_weight=float(args.intent_zero_loss_weight),
        intent_low_loss_weight=float(args.intent_low_loss_weight),
        intent_mid_loss_weight=float(args.intent_mid_loss_weight),
        intent_all_in_weight=float(args.intent_all_in_weight),
        intent_transition_weight=float(args.intent_transition_weight),
        intent_cycle_weight=float(args.intent_cycle_weight),
        intent_finisher_weight=float(args.intent_finisher_weight),
        teacher_approved_rank_1_weight=float(args.teacher_approved_rank_1_weight),
        teacher_approved_rank_2_weight=float(args.teacher_approved_rank_2_weight),
        teacher_approved_rank_3_weight=float(args.teacher_approved_rank_3_weight),
    )
    dataset_summary = summarize_dataset(rows, samples)
    dataset_summary["health"] = apply_dataset_health_checks(
        dataset_summary,
        min_samples=max(1, int(args.min_samples)),
        min_play_card_samples=max(1, int(args.min_play_card_samples)),
        allow_small_dataset=bool(args.allow_small_dataset),
    )
    candidate_mean, candidate_std, observation_mean, observation_std = compute_standardization(samples)

    for sample in samples:
        candidate_matrix = (sample["X_candidate"] - candidate_mean) / candidate_std
        observation_vector = (sample["X_observation"] - observation_mean) / observation_std
        observation_matrix = np.repeat(observation_vector[None, :], candidate_matrix.shape[0], axis=0)
        sample["X_std"] = np.concatenate([candidate_matrix, observation_matrix], axis=1)

    weights = train_linear_ranker(
        samples=samples,
        epochs=max(1, int(args.epochs)),
        lr=float(args.lr),
        l2=float(args.l2),
        log_every=max(0, int(args.log_every)),
    )
    metrics = evaluate_samples(samples, weights)
    training_config = {
        "epochs": max(1, int(args.epochs)),
        "lr": float(args.lr),
        "l2": float(args.l2),
        "log_every": max(0, int(args.log_every)),
        "smoke_weight": float(args.smoke_weight),
        "teacher_label_weight": float(args.teacher_label_weight),
        "local_teacher_weight": float(args.local_teacher_weight),
        "manual_label_weight": float(args.manual_label_weight),
        "focus_encounters": list(focus_encounters),
        "focus_encounter_weight": float(args.focus_encounter_weight),
        "low_hp_loss_threshold": float(args.low_hp_loss_threshold),
        "low_hp_loss_weight": float(args.low_hp_loss_weight),
        "high_hp_loss_threshold": float(args.high_hp_loss_threshold),
        "high_hp_loss_weight": float(args.high_hp_loss_weight),
        "reward_weight_scale": float(args.reward_weight_scale),
        "intent_zero_loss_weight": float(args.intent_zero_loss_weight),
        "intent_low_loss_weight": float(args.intent_low_loss_weight),
        "intent_mid_loss_weight": float(args.intent_mid_loss_weight),
        "intent_all_in_weight": float(args.intent_all_in_weight),
        "intent_transition_weight": float(args.intent_transition_weight),
        "intent_cycle_weight": float(args.intent_cycle_weight),
        "intent_finisher_weight": float(args.intent_finisher_weight),
        "teacher_approved_rank_1_weight": float(args.teacher_approved_rank_1_weight),
        "teacher_approved_rank_2_weight": float(args.teacher_approved_rank_2_weight),
        "teacher_approved_rank_3_weight": float(args.teacher_approved_rank_3_weight),
        "min_samples": max(1, int(args.min_samples)),
        "min_play_card_samples": max(1, int(args.min_play_card_samples)),
        "allow_small_dataset": bool(args.allow_small_dataset),
    }
    policy = build_policy_payload(
        candidate_feature_names=candidate_feature_names,
        observation_feature_names=observation_feature_names,
        weights_std=weights,
        candidate_mean=candidate_mean,
        candidate_std=candidate_std,
        observation_mean=observation_mean,
        observation_std=observation_std,
        metrics=metrics,
        input_path=input_path,
        dataset_summary=dataset_summary,
        training_config=training_config,
    )
    policy["metadata"]["sample_count"] = len(samples)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(policy, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"input={input_path}")
    print(f"samples={len(samples)}")
    print(f"dataset_health={dataset_summary.get('health', {}).get('status', 'unknown')}")
    print(f"teacher_actions={dataset_summary.get('teacher_action_counts', {})}")
    print(f"fixture_mix={dataset_summary.get('fixture_type_counts', {})}")
    print(f"teacher_sources={dataset_summary.get('teacher_source_counts', {})}")
    print(f"weighted_teacher_sources={dataset_summary.get('weighted_teacher_source_counts', {})}")
    print(f"hp_loss_buckets={dataset_summary.get('hp_loss_bucket_counts', {})}")
    print(f"turn_intents={dataset_summary.get('turn_intent_counts', {})}")
    print(
        "turn_reward="
        f"avg={dataset_summary.get('turn_reward_avg', 0.0)} "
        f"min={dataset_summary.get('turn_reward_min', 0.0)} "
        f"max={dataset_summary.get('turn_reward_max', 0.0)}"
    )
    print(f"encounter_outcome_rows={dataset_summary.get('encounter_outcome_rows', 0)}")
    if focus_encounters:
        print(f"focus_encounter_rows={dataset_summary.get('focus_encounter_rows', 0)}")
    print(f"train_accuracy={metrics['accuracy']:.3f}")
    print(f"avg_loss={metrics['avg_loss']:.4f}")
    print(f"output={output_path}")
    health = dict(dataset_summary.get("health", {}) or {})
    for warning in list(health.get("warnings", []) or []):
        print(f"warning={warning}")
    for error in list(health.get("errors", []) or []):
        print(f"override={error}")
    if metrics["mistakes"]:
        print("mistakes:")
        for item in metrics["mistakes"][:10]:
            print(
                "  "
                f"{item['scenario_name']}: expected={item['expected_label']} "
                f"predicted={item['predicted_label']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
