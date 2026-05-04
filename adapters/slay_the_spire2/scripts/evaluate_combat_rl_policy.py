from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

from runtime_layout import COMBAT_MLP_POLICY, COMBAT_RL_DATASET

DEFAULT_INPUT = COMBAT_RL_DATASET
DEFAULT_POLICY = COMBAT_MLP_POLICY

from combat_rl import LinearCandidateRanker, MlpCandidateRanker  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate a combat RL policy against exported combat RL dataset rows."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat RL samples JSONL.",
    )
    parser.add_argument(
        "--policy",
        default=str(DEFAULT_POLICY),
        help="Path to policy file (.json or .py).",
    )
    parser.add_argument(
        "--top-mistakes",
        type=int,
        default=15,
        help="Number of mistake examples to print.",
    )
    parser.add_argument(
        "--min-group-size",
        type=int,
        default=1,
        help="Only print group breakdown rows with at least this many samples.",
    )
    parser.add_argument(
        "--output-json",
        default="",
        help="Optional path to write a machine-readable evaluation report JSON.",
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
            if not isinstance(payload, dict):
                raise ValueError(f"Line {line_number} is not a JSON object.")
            rows.append(payload)
    return rows


def _coerce_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return default


def _safe_policy_name(policy: Any) -> str:
    for attr in ("name", "policy_name"):
        value = getattr(policy, attr, None)
        if str(value or "").strip():
            return str(value).strip()
    return policy.__class__.__name__


def _safe_policy_type(policy: Any) -> str:
    for attr in ("policy_type", "type"):
        value = getattr(policy, attr, None)
        if str(value or "").strip():
            return str(value).strip()
    return policy.__class__.__name__


def load_python_policy(path: Path) -> tuple[Any, dict[str, Any]]:
    module_name = f"sts2_eval_policy_{abs(hash(str(path)))}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import policy module from {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    policy = getattr(module, "POLICY", None)
    if policy is None:
        for builder_name in ("load_policy", "build_policy"):
            builder = getattr(module, builder_name, None)
            if callable(builder):
                policy = builder()
                break
    if policy is None and callable(getattr(module, "score_candidates", None)):
        policy = module
    if policy is None:
        raise RuntimeError(
            "Python policy must expose POLICY, load_policy(), build_policy(), or score_candidates()."
        )
    return policy, {
        "format": "python_module",
        "policy_name": _safe_policy_name(policy),
        "policy_type": _safe_policy_type(policy),
    }


def load_json_policy(path: Path) -> tuple[Any, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("Policy JSON root must be an object.")

    policy_type = str(payload.get("type", "linear_candidate_ranker") or "linear_candidate_ranker").strip()
    if policy_type == "linear_candidate_ranker":
        policy = LinearCandidateRanker(payload)
    elif policy_type == "mlp_candidate_ranker":
        policy = MlpCandidateRanker(payload)
    else:
        raise RuntimeError(
            "Unsupported JSON policy type. Use linear_candidate_ranker or mlp_candidate_ranker."
        )
    return policy, policy.describe()


def load_policy(path: Path) -> tuple[Any, dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".py":
        return load_python_policy(path)
    if suffix == ".json":
        return load_json_policy(path)
    raise RuntimeError(f"Unsupported policy format `{path.suffix}`.")


def normalize_policy_scores(
    policy_result: Any,
    candidates: list[dict[str, Any]],
) -> tuple[list[float] | None, dict[str, Any]]:
    meta: dict[str, Any] = {}
    if isinstance(policy_result, dict):
        meta = {
            key: value
            for key, value in policy_result.items()
            if key not in {"scores", "candidate_scores", "candidate_id", "chosen_candidate_id"}
        }
        raw_scores = policy_result.get("scores", policy_result.get("candidate_scores"))
        if raw_scores is not None:
            policy_result = raw_scores
        else:
            candidate_id = str(
                policy_result.get("candidate_id", policy_result.get("chosen_candidate_id", "")) or ""
            ).strip()
            if candidate_id:
                scores = [1.0 if candidate.get("candidate_id") == candidate_id else 0.0 for candidate in candidates]
                return scores, meta

    if isinstance(policy_result, list) and len(policy_result) == len(candidates):
        return [_coerce_float(item) for item in policy_result], meta
    if isinstance(policy_result, tuple) and len(policy_result) == len(candidates):
        return [_coerce_float(item) for item in policy_result], meta
    if isinstance(policy_result, dict):
        scores: list[float] = []
        for candidate in candidates:
            candidate_id = candidate.get("candidate_id")
            if candidate_id not in policy_result:
                return None, meta
            scores.append(_coerce_float(policy_result.get(candidate_id)))
        return scores, meta
    return None, meta


def run_policy(
    policy: Any,
    observation: dict[str, Any],
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
) -> tuple[list[float] | None, dict[str, Any]]:
    if hasattr(policy, "score_candidates") and callable(policy.score_candidates):
        result = policy.score_candidates(observation, candidates, context)
    elif hasattr(policy, "predict") and callable(policy.predict):
        result = policy.predict(observation, candidates, context)
    elif hasattr(policy, "choose_candidate") and callable(policy.choose_candidate):
        result = policy.choose_candidate(observation, candidates, context)
    elif callable(policy):
        result = policy(observation, candidates, context)
    else:
        return None, {"error": "policy_not_callable"}
    return normalize_policy_scores(result, candidates)


def as_label(candidate: dict[str, Any]) -> str:
    action_name = str(candidate.get("action_name", "") or "")
    card_index = candidate.get("card_index")
    target_index = candidate.get("target_index")
    return f"{action_name}|{card_index}|{target_index}"


def update_breakdown(
    bucket: dict[str, list[int]],
    key: str,
    correct: bool,
) -> None:
    key_norm = key or "unknown"
    counts = bucket.setdefault(key_norm, [0, 0])
    counts[1] += 1
    if correct:
        counts[0] += 1


def print_breakdown(
    title: str,
    bucket: dict[str, list[int]],
    *,
    min_group_size: int,
    limit: int = 25,
) -> None:
    print(f"\n{title}:")
    rows: list[tuple[str, int, int, float]] = []
    for key, (correct, total) in bucket.items():
        if total < min_group_size:
            continue
        acc = (correct / total) if total else 0.0
        rows.append((key, correct, total, acc))
    if not rows:
        print("  (no groups)")
        return
    rows.sort(key=lambda item: (item[2], item[3], item[0]), reverse=True)
    for key, correct, total, acc in rows[:limit]:
        print(f"  {key}: {correct}/{total} ({acc:.3f})")


def serialize_breakdown(
    bucket: dict[str, list[int]],
    *,
    min_group_size: int,
    limit: int = 25,
) -> list[dict[str, Any]]:
    rows: list[tuple[str, int, int, float]] = []
    for key, (correct, total) in bucket.items():
        if total < min_group_size:
            continue
        acc = (correct / total) if total else 0.0
        rows.append((key, correct, total, acc))
    rows.sort(key=lambda item: (item[2], item[3], item[0]), reverse=True)
    return [
        {
            "key": key,
            "correct": int(correct),
            "total": int(total),
            "accuracy": round(float(acc), 6),
        }
        for key, correct, total, acc in rows[:limit]
    ]


def serialize_counter(counter: Counter[str], *, limit: int | None = None) -> dict[str, int]:
    items = counter.most_common() if limit is None else counter.most_common(limit)
    return {str(key): int(count) for key, count in items}


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    policy_path = Path(args.policy).resolve()

    rows = load_jsonl(input_path)
    policy, policy_meta = load_policy(policy_path)

    total = 0
    correct = 0
    skipped = 0
    invalid_scores = 0
    expected_action_counter: Counter[str] = Counter()
    predicted_action_counter: Counter[str] = Counter()
    action_breakdown: dict[str, list[int]] = {}
    encounter_breakdown: dict[str, list[int]] = {}
    tag_breakdown: dict[str, list[int]] = {}
    turn_intent_breakdown: dict[str, list[int]] = {}
    confusion: Counter[tuple[str, str]] = Counter()
    mistakes: list[dict[str, Any]] = []
    top3_correct = 0
    pairwise_total = 0
    pairwise_correct = 0
    regret_weighted_error = 0.0
    regret_weight_total = 0.0

    for row in rows:
        candidates = [item for item in list(row.get("candidates", []) or []) if isinstance(item, dict)]
        teacher = dict(row.get("teacher", {}) or {})
        observation = dict(row.get("observation", {}) or {})
        metadata = dict(row.get("metadata", {}) or {})

        teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()
        if not candidates or not teacher_candidate_id:
            skipped += 1
            continue

        teacher_index = None
        for index, candidate in enumerate(candidates):
            if str(candidate.get("candidate_id", "")).strip() == teacher_candidate_id:
                teacher_index = index
                break
        if teacher_index is None:
            skipped += 1
            continue

        scores, run_meta = run_policy(
            policy,
            observation,
            candidates,
            {
                "policy": dict(policy_meta),
                "candidate_feature_names": list(row.get("candidate_feature_names", []) or []),
                "observation_feature_names": list(observation.get("observation_feature_names", []) or []),
            },
        )
        if not isinstance(scores, list) or len(scores) != len(candidates):
            invalid_scores += 1
            continue

        prediction_index = max(range(len(scores)), key=lambda idx: scores[idx])
        ranked_indices = sorted(range(len(scores)), key=lambda idx: scores[idx], reverse=True)
        total += 1
        is_correct = prediction_index == teacher_index
        if teacher_index in set(ranked_indices[:3]):
            top3_correct += 1
        if is_correct:
            correct += 1

        ranked_candidates = [
            item for item in list(teacher.get("ranked_candidates", []) or []) if isinstance(item, dict)
        ]
        teacher_rank_lookup = {
            str(item.get("candidate_id", "") or "").strip(): item
            for item in ranked_candidates
            if str(item.get("candidate_id", "") or "").strip()
        }
        expected_candidate_id = str(candidates[teacher_index].get("candidate_id", "") or "").strip()
        best_regret = float(teacher_rank_lookup.get(expected_candidate_id, {}).get("regret", 0.0) or 0.0)
        predicted_candidate_id = str(candidates[prediction_index].get("candidate_id", "") or "").strip()
        predicted_regret = float(teacher_rank_lookup.get(predicted_candidate_id, {}).get("regret", 1.0) or 1.0)
        regret_weighted_error += max(0.0, predicted_regret - best_regret)
        regret_weight_total += 1.0

        teacher_rank_order = {
            str(item.get("candidate_id", "") or "").strip(): int(item.get("rank", 9999) or 9999)
            for item in ranked_candidates
            if str(item.get("candidate_id", "") or "").strip()
        }
        if teacher_rank_order:
            candidate_ids = [str(candidate.get("candidate_id", "") or "").strip() for candidate in candidates]
            for left_index in range(len(candidate_ids)):
                left_id = candidate_ids[left_index]
                left_rank = teacher_rank_order.get(left_id)
                if left_rank is None:
                    continue
                for right_index in range(left_index + 1, len(candidate_ids)):
                    right_id = candidate_ids[right_index]
                    right_rank = teacher_rank_order.get(right_id)
                    if right_rank is None or right_rank == left_rank:
                        continue
                    pairwise_total += 1
                    teacher_prefers_left = left_rank < right_rank
                    model_prefers_left = float(scores[left_index]) >= float(scores[right_index])
                    if teacher_prefers_left == model_prefers_left:
                        pairwise_correct += 1

        expected_action = str(teacher.get("action_name", candidates[teacher_index].get("action_name", "unknown")) or "unknown")
        predicted_action = str(candidates[prediction_index].get("action_name", "unknown") or "unknown")
        expected_action_counter[expected_action] += 1
        predicted_action_counter[predicted_action] += 1
        confusion[(expected_action, predicted_action)] += 1

        update_breakdown(action_breakdown, expected_action, is_correct)
        turn_intent_class = str(
            (
                (row.get("training_signal", {}) if isinstance(row.get("training_signal"), dict) else {}).get(
                    "turn_intent_class",
                    metadata.get("turn_intent_class", "unknown"),
                )
            )
            or "unknown"
        ).strip()
        update_breakdown(turn_intent_breakdown, turn_intent_class, is_correct)
        combat_summary = metadata.get("combat_summary")
        encounter_signature = ""
        if isinstance(combat_summary, dict):
            encounter_signature = str(combat_summary.get("encounter_signature", "") or "").strip()
        update_breakdown(encounter_breakdown, encounter_signature or "unknown", is_correct)

        capture_tags = [
            str(item).strip()
            for item in list(metadata.get("capture_tags", []) or [])
            if str(item).strip()
        ]
        if capture_tags:
            for tag in capture_tags:
                update_breakdown(tag_breakdown, tag, is_correct)
        else:
            update_breakdown(tag_breakdown, "no_tag", is_correct)

        if not is_correct:
            scenario_name = str(row.get("scenario_name", "unnamed"))
            predicted_candidate = candidates[prediction_index]
            expected_candidate = candidates[teacher_index]
            top_items = [
                {
                    "candidate_id": candidates[idx].get("candidate_id"),
                    "label": candidates[idx].get("label"),
                    "action_name": candidates[idx].get("action_name"),
                    "score": round(float(scores[idx]), 5),
                }
                for idx in ranked_indices[:3]
            ]
            mistakes.append(
                {
                    "scenario_name": scenario_name,
                    "expected_candidate_id": expected_candidate.get("candidate_id"),
                    "predicted_candidate_id": predicted_candidate.get("candidate_id"),
                    "expected_label": as_label(expected_candidate),
                    "predicted_label": as_label(predicted_candidate),
                    "encounter_signature": encounter_signature or "unknown",
                    "tags": capture_tags,
                    "policy_meta": run_meta,
                    "top_candidates": top_items,
                }
            )

    accuracy = (correct / total) if total else 0.0
    top3_accuracy = (top3_correct / total) if total else 0.0
    pairwise_accuracy = (pairwise_correct / pairwise_total) if pairwise_total else 0.0
    avg_regret_weighted_error = (regret_weighted_error / regret_weight_total) if regret_weight_total else 0.0
    print(f"dataset={input_path}")
    print(f"policy={policy_path}")
    print(
        f"policy_name={policy_meta.get('policy_name', policy_meta.get('name', _safe_policy_name(policy)))}"
    )
    print(
        f"policy_type={policy_meta.get('policy_type', policy_meta.get('type', _safe_policy_type(policy)))}"
    )
    print(f"rows={len(rows)}")
    print(f"evaluated={total}")
    print(f"correct={correct}")
    print(f"accuracy={accuracy:.4f}")
    print(f"top3_accuracy={top3_accuracy:.4f}")
    print(f"pairwise_accuracy={pairwise_accuracy:.4f}")
    print(f"avg_regret_weighted_error={avg_regret_weighted_error:.4f}")
    print(f"skipped={skipped}")
    print(f"invalid_scores={invalid_scores}")

    print("\nExpected action distribution:")
    for action_name, count in expected_action_counter.most_common():
        print(f"  {action_name}: {count}")
    print("\nPredicted action distribution:")
    for action_name, count in predicted_action_counter.most_common():
        print(f"  {action_name}: {count}")

    print_breakdown(
        "Accuracy by expected action",
        action_breakdown,
        min_group_size=max(1, int(args.min_group_size)),
    )
    print_breakdown(
        "Accuracy by encounter signature",
        encounter_breakdown,
        min_group_size=max(1, int(args.min_group_size)),
    )
    print_breakdown(
        "Accuracy by turn intent class",
        turn_intent_breakdown,
        min_group_size=max(1, int(args.min_group_size)),
    )
    print_breakdown(
        "Accuracy by capture tag",
        tag_breakdown,
        min_group_size=max(1, int(args.min_group_size)),
    )

    print("\nAction confusion (expected -> predicted):")
    for (expected_action, predicted_action), count in confusion.most_common(20):
        print(f"  {expected_action} -> {predicted_action}: {count}")

    if mistakes:
        print(f"\nTop mistakes (showing {min(len(mistakes), max(0, int(args.top_mistakes)))}):")
        for item in mistakes[: max(0, int(args.top_mistakes))]:
            print(
                "  "
                f"{item['scenario_name']}: expected={item['expected_label']} "
                f"predicted={item['predicted_label']} "
                f"encounter={item['encounter_signature']} tags={','.join(item['tags']) or 'none'}"
            )
            top_candidates = item.get("top_candidates", [])
            for top in top_candidates:
                print(
                    "    "
                    f"top: {top.get('action_name')} id={top.get('candidate_id')} "
                    f"score={top.get('score')} label={top.get('label')}"
                )
    else:
        print("\nTop mistakes: none")

    report = {
        "dataset": str(input_path),
        "policy": str(policy_path),
        "policy_name": policy_meta.get("policy_name", policy_meta.get("name", _safe_policy_name(policy))),
        "policy_type": policy_meta.get("policy_type", policy_meta.get("type", _safe_policy_type(policy))),
        "rows": len(rows),
        "evaluated": total,
        "correct": correct,
        "accuracy": round(float(accuracy), 6),
        "top3_accuracy": round(float(top3_accuracy), 6),
        "pairwise_accuracy": round(float(pairwise_accuracy), 6),
        "avg_regret_weighted_error": round(float(avg_regret_weighted_error), 6),
        "skipped": skipped,
        "invalid_scores": invalid_scores,
        "expected_action_distribution": serialize_counter(expected_action_counter),
        "predicted_action_distribution": serialize_counter(predicted_action_counter),
        "accuracy_by_expected_action": serialize_breakdown(
            action_breakdown,
            min_group_size=max(1, int(args.min_group_size)),
        ),
        "accuracy_by_encounter_signature": serialize_breakdown(
            encounter_breakdown,
            min_group_size=max(1, int(args.min_group_size)),
        ),
        "accuracy_by_turn_intent_class": serialize_breakdown(
            turn_intent_breakdown,
            min_group_size=max(1, int(args.min_group_size)),
        ),
        "accuracy_by_capture_tag": serialize_breakdown(
            tag_breakdown,
            min_group_size=max(1, int(args.min_group_size)),
        ),
        "action_confusion": [
            {
                "expected_action": expected_action,
                "predicted_action": predicted_action,
                "count": int(count),
            }
            for (expected_action, predicted_action), count in confusion.most_common(20)
        ],
        "top_mistakes": mistakes[: max(0, int(args.top_mistakes))],
    }
    if args.output_json:
        output_path = Path(args.output_json).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report={output_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
