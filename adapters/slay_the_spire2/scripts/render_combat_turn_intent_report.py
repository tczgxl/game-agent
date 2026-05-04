from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_RL_DATASET, COMBAT_TURN_INTENT_REPORT_JSON, COMBAT_TURN_INTENT_REPORT_MD


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render a combat turn-intent report from exported combat RL samples. "
            "Highlights encounter+turn slices with weak reward/intent quality."
        )
    )
    parser.add_argument(
        "--input",
        default=str(COMBAT_RL_DATASET),
        help="Path to combat RL samples JSONL.",
    )
    parser.add_argument(
        "--output-json",
        default=str(COMBAT_TURN_INTENT_REPORT_JSON),
        help="Output JSON report path.",
    )
    parser.add_argument(
        "--output-md",
        default=str(COMBAT_TURN_INTENT_REPORT_MD),
        help="Output Markdown report path.",
    )
    parser.add_argument(
        "--min-slice-cases",
        type=int,
        default=8,
        help="Minimum cases required for an encounter-turn slice to appear in low/high rankings.",
    )
    parser.add_argument(
        "--top-slices",
        type=int,
        default=24,
        help="Number of low/high slices to include.",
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


def safe_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def pick_encounter_signature(metadata: dict[str, Any]) -> str:
    signature = str(metadata.get("encounter_signature", "") or "").strip()
    if signature:
        return signature
    combat_summary = metadata.get("combat_summary", {}) if isinstance(metadata.get("combat_summary"), dict) else {}
    signature = str(combat_summary.get("encounter_signature", "") or "").strip()
    return signature or "unknown"


def pick_turn(metadata: dict[str, Any], observation: dict[str, Any]) -> int:
    turn_value = metadata.get("turn")
    if isinstance(turn_value, (int, float)) and not isinstance(turn_value, bool):
        return max(0, int(turn_value))
    scalars = observation.get("scalars", {}) if isinstance(observation.get("scalars"), dict) else {}
    scalar_turn = scalars.get("turn")
    if isinstance(scalar_turn, (int, float)) and not isinstance(scalar_turn, bool):
        return max(0, int(scalar_turn))
    return 0


def pick_turn_intent(metadata: dict[str, Any], training_signal: dict[str, Any]) -> str:
    intent = str(training_signal.get("turn_intent_class", "") or "").strip()
    if intent:
        return intent
    intent = str(metadata.get("turn_intent_class", "") or "").strip()
    return intent or "unknown"


def pick_turn_reward(metadata: dict[str, Any], training_signal: dict[str, Any]) -> float | None:
    value = safe_float(training_signal.get("turn_reward"))
    if value is not None:
        return value
    return safe_float(metadata.get("turn_reward"))


def create_bucket() -> dict[str, Any]:
    return {
        "count": 0,
        "reward_sum": 0.0,
        "reward_count": 0,
        "intent_counts": Counter(),
        "action_counts": Counter(),
        "hp_loss_target_sum": 0.0,
        "hp_loss_target_count": 0,
    }


def update_bucket(
    bucket: dict[str, Any],
    *,
    intent: str,
    action_name: str,
    turn_reward: float | None,
    hp_loss_target: float | None,
) -> None:
    bucket["count"] = int(bucket.get("count", 0) or 0) + 1
    bucket["intent_counts"][intent] += 1
    bucket["action_counts"][action_name] += 1
    if isinstance(turn_reward, (int, float)):
        bucket["reward_sum"] = float(bucket.get("reward_sum", 0.0) or 0.0) + float(turn_reward)
        bucket["reward_count"] = int(bucket.get("reward_count", 0) or 0) + 1
    if isinstance(hp_loss_target, (int, float)):
        bucket["hp_loss_target_sum"] = float(bucket.get("hp_loss_target_sum", 0.0) or 0.0) + float(hp_loss_target)
        bucket["hp_loss_target_count"] = int(bucket.get("hp_loss_target_count", 0) or 0) + 1


def avg_or_none(total: float, count: int) -> float | None:
    if int(count or 0) <= 0:
        return None
    return float(total) / float(count)


def normalize_id(text: str) -> str:
    value = str(text or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    value = value.strip("_")
    return value or "unknown"


def serialize_counter(counter: Counter[str], *, limit: int | None = None) -> dict[str, int]:
    items = counter.most_common() if limit is None else counter.most_common(limit)
    return {str(key): int(count) for key, count in items}


def build_slice_rows(
    slice_buckets: dict[tuple[str, int], dict[str, Any]],
    *,
    min_cases: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for (signature, turn), bucket in slice_buckets.items():
        count = int(bucket.get("count", 0) or 0)
        if count < max(1, int(min_cases)):
            continue
        reward_avg = avg_or_none(float(bucket.get("reward_sum", 0.0) or 0.0), int(bucket.get("reward_count", 0) or 0))
        hp_loss_target_avg = avg_or_none(
            float(bucket.get("hp_loss_target_sum", 0.0) or 0.0),
            int(bucket.get("hp_loss_target_count", 0) or 0),
        )
        intent_counts: Counter[str] = bucket.get("intent_counts", Counter())
        action_counts: Counter[str] = bucket.get("action_counts", Counter())
        low_loss = int(intent_counts.get("output_zero_loss", 0) or 0) + int(intent_counts.get("output_low_loss", 0) or 0)
        zero_loss = int(intent_counts.get("output_zero_loss", 0) or 0)
        strategy_intent = intent_counts.most_common(1)[0][0] if intent_counts else "unknown"
        strategy_id = f"{normalize_id(signature)}__turn{int(turn)}__{normalize_id(strategy_intent)}"
        rows.append(
            {
                "strategy_id": strategy_id,
                "encounter_signature": signature,
                "turn": int(turn),
                "cases": count,
                "avg_turn_reward": round(float(reward_avg), 6) if isinstance(reward_avg, float) else None,
                "avg_expected_hp_loss_target": (
                    round(float(hp_loss_target_avg), 6) if isinstance(hp_loss_target_avg, float) else None
                ),
                "zero_or_low_loss_rate": round(float(low_loss) / float(count), 6),
                "zero_loss_rate": round(float(zero_loss) / float(count), 6),
                "intent_counts": serialize_counter(intent_counts),
                "action_counts": serialize_counter(action_counts),
                "dominant_intent": strategy_intent,
            }
        )
    return rows


def choose_priority(*, reward_value: float, zero_or_low_loss_rate: float) -> str:
    if reward_value <= -0.2 or (reward_value <= -0.05 and zero_or_low_loss_rate < 0.2) or zero_or_low_loss_rate < 0.08:
        return "high"
    if reward_value <= -0.05 or zero_or_low_loss_rate < 0.2:
        return "medium"
    return "low"


def build_sample_collection_recommendations(
    slice_rows: list[dict[str, Any]],
    *,
    min_cases: int,
    top_limit: int,
) -> list[dict[str, Any]]:
    by_signature: dict[str, list[dict[str, Any]]] = {}
    for row in slice_rows:
        signature = str(row.get("encounter_signature", "") or "unknown")
        by_signature.setdefault(signature, []).append(row)

    recommendations: list[dict[str, Any]] = []
    for signature, signature_rows in by_signature.items():
        rows_with_reward = [row for row in signature_rows if isinstance(row.get("avg_turn_reward"), (int, float))]
        if not rows_with_reward:
            continue
        worst_row = min(
            rows_with_reward,
            key=lambda item: (
                float(item.get("avg_turn_reward", 9999.0)),
                -int(item.get("cases", 0) or 0),
                int(item.get("turn", 0) or 0),
            ),
        )
        best_row = max(
            rows_with_reward,
            key=lambda item: (
                float(item.get("avg_turn_reward", -9999.0)),
                int(item.get("cases", 0) or 0),
                -int(item.get("turn", 0) or 0),
            ),
        )
        worst_reward = float(worst_row.get("avg_turn_reward", 0.0) or 0.0)
        zero_or_low_loss_rate = float(worst_row.get("zero_or_low_loss_rate", 0.0) or 0.0)
        if signature == "unknown" and worst_reward >= 0.0:
            continue
        worst_cases = max(0, int(worst_row.get("cases", 0) or 0))
        best_reward = float(best_row.get("avg_turn_reward", worst_reward) or worst_reward)
        reward_gap = max(0.0, best_reward - worst_reward)
        case_shortfall = max(0, max(1, int(min_cases)) * 2 - worst_cases)
        recommended_additional_samples = int(
            max(
                8.0,
                min(
                    72.0,
                    12.0 + (-worst_reward * 28.0) + case_shortfall + (reward_gap * 10.0),
                ),
            )
        )
        target_intent = str(best_row.get("dominant_intent", "") or worst_row.get("dominant_intent", "")).strip()
        if not target_intent or target_intent == "unknown":
            target_intent = "output_low_loss"
        priority = choose_priority(
            reward_value=worst_reward,
            zero_or_low_loss_rate=zero_or_low_loss_rate,
        )
        recommendations.append(
            {
                "encounter_signature": signature,
                "priority": priority,
                "focus_turn": int(worst_row.get("turn", 0) or 0),
                "target_intent": target_intent,
                "recommended_additional_samples": recommended_additional_samples,
                "worst_slice_strategy_id": str(worst_row.get("strategy_id", "")),
                "worst_slice_cases": worst_cases,
                "worst_slice_avg_turn_reward": round(worst_reward, 6),
                "worst_slice_zero_or_low_loss_rate": round(zero_or_low_loss_rate, 6),
                "best_slice_strategy_id": str(best_row.get("strategy_id", "")),
                "best_slice_avg_turn_reward": round(best_reward, 6),
                "reward_gap_vs_best_slice": round(reward_gap, 6),
            }
        )

    priority_rank = {"high": 0, "medium": 1, "low": 2}
    recommendations.sort(
        key=lambda item: (
            int(priority_rank.get(str(item.get("priority", "low")), 3)),
            float(item.get("worst_slice_avg_turn_reward", 9999.0)),
            -int(item.get("worst_slice_cases", 0) or 0),
            str(item.get("encounter_signature", "")),
        )
    )
    return recommendations[: max(1, int(top_limit))]


def render_markdown(report: dict[str, Any], *, top_slices: int) -> str:
    lines: list[str] = []
    summary = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    lines.append("# Combat Turn Intent Report")
    lines.append("")
    lines.append(f"- rows: {int(summary.get('rows', 0) or 0)}")
    lines.append(f"- unique_encounters: {int(summary.get('unique_encounter_signatures', 0) or 0)}")
    lines.append(f"- unique_slices: {int(summary.get('unique_encounter_turn_slices', 0) or 0)}")
    lines.append(f"- avg_turn_reward: {summary.get('avg_turn_reward', 0.0)}")
    lines.append("")
    lines.append("## Intent Distribution")
    for intent, count in list((summary.get("intent_counts", {}) if isinstance(summary.get("intent_counts"), dict) else {}).items()):
        lines.append(f"- {intent}: {count}")
    lines.append("")
    lines.append("## Lowest Reward Slices")
    for item in list(report.get("lowest_reward_slices", []) or [])[: max(1, int(top_slices))]:
        lines.append(
            "- "
            f"{item.get('strategy_id')} | cases={item.get('cases')} "
            f"avg_reward={item.get('avg_turn_reward')} "
            f"zero_or_low_loss_rate={item.get('zero_or_low_loss_rate')}"
        )
    lines.append("")
    lines.append("## Highest Reward Slices")
    for item in list(report.get("highest_reward_slices", []) or [])[: max(1, int(top_slices))]:
        lines.append(
            "- "
            f"{item.get('strategy_id')} | cases={item.get('cases')} "
            f"avg_reward={item.get('avg_turn_reward')} "
            f"zero_or_low_loss_rate={item.get('zero_or_low_loss_rate')}"
        )
    lines.append("")
    lines.append("## Sample Collection Priorities")
    for item in list(report.get("sample_collection_recommendations", []) or [])[: max(1, int(top_slices))]:
        lines.append(
            "- "
            f"{item.get('encounter_signature')} turn={item.get('focus_turn')} "
            f"priority={item.get('priority')} target_intent={item.get('target_intent')} "
            f"add_samples={item.get('recommended_additional_samples')} "
            f"worst_reward={item.get('worst_slice_avg_turn_reward')}"
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    output_json_path = Path(args.output_json).resolve()
    output_md_path = Path(args.output_md).resolve()

    rows = load_jsonl(input_path)
    if not rows:
        raise ValueError("No rows found in dataset.")

    intent_counts: Counter[str] = Counter()
    training_signal_source_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    reward_values: list[float] = []
    encounter_signatures: set[str] = set()
    slice_buckets: dict[tuple[str, int], dict[str, Any]] = {}
    encounter_buckets: dict[str, dict[str, Any]] = {}

    for row in rows:
        metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
        observation = row.get("observation", {}) if isinstance(row.get("observation"), dict) else {}
        teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
        targets = row.get("targets", {}) if isinstance(row.get("targets"), dict) else {}
        training_signal = row.get("training_signal", {}) if isinstance(row.get("training_signal"), dict) else {}

        signature = pick_encounter_signature(metadata)
        turn = pick_turn(metadata, observation)
        intent = pick_turn_intent(metadata, training_signal)
        turn_reward = pick_turn_reward(metadata, training_signal)
        action_name = str(teacher.get("action_name", "unknown") or "unknown").strip() or "unknown"
        hp_loss_target = safe_float(targets.get("expected_hp_loss_target"))
        signal_source = str(training_signal.get("source", metadata.get("turn_signal_source", "unknown")) or "unknown").strip()

        intent_counts[intent] += 1
        action_counts[action_name] += 1
        training_signal_source_counts[signal_source] += 1
        if isinstance(turn_reward, (int, float)):
            reward_values.append(float(turn_reward))
        encounter_signatures.add(signature)

        slice_key = (signature, int(turn))
        if slice_key not in slice_buckets:
            slice_buckets[slice_key] = create_bucket()
        update_bucket(
            slice_buckets[slice_key],
            intent=intent,
            action_name=action_name,
            turn_reward=turn_reward,
            hp_loss_target=hp_loss_target,
        )

        if signature not in encounter_buckets:
            encounter_buckets[signature] = create_bucket()
        update_bucket(
            encounter_buckets[signature],
            intent=intent,
            action_name=action_name,
            turn_reward=turn_reward,
            hp_loss_target=hp_loss_target,
        )

    slice_rows = build_slice_rows(
        slice_buckets,
        min_cases=max(1, int(args.min_slice_cases)),
    )
    lowest_reward_slices = sorted(
        slice_rows,
        key=lambda item: (
            float(item.get("avg_turn_reward", 9999.0) if item.get("avg_turn_reward") is not None else 9999.0),
            -int(item.get("cases", 0) or 0),
            str(item.get("strategy_id", "")),
        ),
    )[: max(1, int(args.top_slices))]
    highest_reward_slices = sorted(
        slice_rows,
        key=lambda item: (
            -float(item.get("avg_turn_reward", -9999.0) if item.get("avg_turn_reward") is not None else -9999.0),
            -int(item.get("cases", 0) or 0),
            str(item.get("strategy_id", "")),
        ),
    )[: max(1, int(args.top_slices))]
    sample_collection_recommendations = build_sample_collection_recommendations(
        slice_rows,
        min_cases=max(1, int(args.min_slice_cases)),
        top_limit=max(1, int(args.top_slices)),
    )
    recommendation_priority_counts: Counter[str] = Counter()
    for item in sample_collection_recommendations:
        recommendation_priority_counts[str(item.get("priority", "low"))] += 1

    encounter_rows: list[dict[str, Any]] = []
    for signature, bucket in encounter_buckets.items():
        count = int(bucket.get("count", 0) or 0)
        reward_avg = avg_or_none(float(bucket.get("reward_sum", 0.0) or 0.0), int(bucket.get("reward_count", 0) or 0))
        encounter_rows.append(
            {
                "encounter_signature": signature,
                "cases": count,
                "avg_turn_reward": round(float(reward_avg), 6) if isinstance(reward_avg, float) else None,
                "intent_counts": serialize_counter(bucket.get("intent_counts", Counter())),
                "action_counts": serialize_counter(bucket.get("action_counts", Counter())),
            }
        )
    encounter_rows.sort(key=lambda item: (-int(item.get("cases", 0) or 0), str(item.get("encounter_signature", ""))))

    report = {
        "schema_version": "combat_turn_intent_report_v1",
        "input_dataset": str(input_path),
        "summary": {
            "rows": len(rows),
            "unique_encounter_signatures": len(encounter_signatures),
            "unique_encounter_turn_slices": len(slice_buckets),
            "avg_turn_reward": round(sum(reward_values) / len(reward_values), 6) if reward_values else 0.0,
            "min_turn_reward": round(min(reward_values), 6) if reward_values else 0.0,
            "max_turn_reward": round(max(reward_values), 6) if reward_values else 0.0,
            "intent_counts": serialize_counter(intent_counts),
            "action_counts": serialize_counter(action_counts),
            "training_signal_source_counts": serialize_counter(training_signal_source_counts),
            "min_slice_cases": max(1, int(args.min_slice_cases)),
            "top_slices": max(1, int(args.top_slices)),
            "sample_recommendation_priority_counts": serialize_counter(recommendation_priority_counts),
        },
        "lowest_reward_slices": lowest_reward_slices,
        "highest_reward_slices": highest_reward_slices,
        "sample_collection_recommendations": sample_collection_recommendations,
        "encounter_summary": encounter_rows[:80],
    }

    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_md_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    output_md_path.write_text(
        render_markdown(report, top_slices=max(1, int(args.top_slices))),
        encoding="utf-8",
    )

    print(f"dataset={input_path}")
    print(f"rows={len(rows)}")
    print(f"unique_encounter_signatures={len(encounter_signatures)}")
    print(f"unique_slices={len(slice_buckets)}")
    print(f"avg_turn_reward={report['summary']['avg_turn_reward']}")
    print(f"lowest_reward_slices={len(lowest_reward_slices)}")
    print(f"highest_reward_slices={len(highest_reward_slices)}")
    print(f"sample_collection_recommendations={len(sample_collection_recommendations)}")
    print(f"report_json={output_json_path}")
    print(f"report_md={output_md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
