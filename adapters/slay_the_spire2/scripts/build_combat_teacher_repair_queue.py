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
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_teacher_repair_benchmarks"
CURRENT_DIR = Path(__file__).resolve().parent

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from live_combat_coach import compare_recommendation_to_inference  # noqa: E402
from runtime_layout import TEACHER_REPAIR_QUEUE_DIR


DEFAULT_OUTPUT_DIR = TEACHER_REPAIR_QUEUE_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a manual review queue for weak-tag combat teacher repair benchmarks."
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing repair benchmark JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for queue JSON/Markdown outputs.",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=40,
        help="Maximum number of queue items to write.",
    )
    parser.add_argument(
        "--include-matches",
        action="store_true",
        help="Also include cases where the current teacher already matches the benchmark expected action.",
    )
    return parser.parse_args()


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return payload


def compact_text(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def format_candidate_choice(item: dict[str, Any], rank: int) -> dict[str, Any]:
    teacher_score = item.get("teacher_score")
    if teacher_score is None:
        teacher_score = item.get("score", item.get("root_score"))
    preview = item.get("preview", {}) if isinstance(item.get("preview"), dict) else {}
    return {
        "rank": rank,
        "action_name": item.get("action_name"),
        "card_name": item.get("card_name"),
        "card_index": item.get("card_index"),
        "target_name": item.get("target_name"),
        "target_index": item.get("target_index"),
        "candidate_id": item.get("candidate_id"),
        "score": teacher_score,
        "rank_confidence": item.get("teacher_probability", preview.get("confidence")),
        "score_gap_vs_best": item.get("margin_vs_best"),
    }


def build_recommendation(teacher: dict[str, Any], expected_action: dict[str, Any], weak_tag: str) -> dict[str, Any]:
    best_action = teacher.get("best_action", {}) if isinstance(teacher.get("best_action"), dict) else {}
    ranked_candidates = [item for item in list(teacher.get("ranked_candidates", []) or []) if isinstance(item, dict)]
    top_choices = [format_candidate_choice(item, rank=index) for index, item in enumerate(ranked_candidates, start=1)]
    best_probability = best_action.get("teacher_probability")
    if best_probability is None and top_choices:
        best_probability = top_choices[0].get("rank_confidence")
    return {
        "action": best_action.get("action_name"),
        "action_name": best_action.get("action_name"),
        "card": best_action.get("card_name"),
        "card_name": best_action.get("card_name"),
        "card_index": best_action.get("card_index"),
        "target": best_action.get("target_name"),
        "target_name": best_action.get("target_name"),
        "target_index": best_action.get("target_index"),
        "candidate_id": best_action.get("candidate_id"),
        "confidence": best_probability if isinstance(best_probability, (int, float)) else expected_action.get("confidence"),
        "reason": f"Weak-tag repair review for `{weak_tag}`.",
        "decision_tags": list(expected_action.get("decision_tags", []) or []),
        "top_choices": top_choices,
    }


def build_inferred_action(expected_action: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": expected_action.get("action_name"),
        "action_name": expected_action.get("action_name"),
        "card": expected_action.get("card_name"),
        "card_name": expected_action.get("card_name"),
        "card_index": expected_action.get("card_index"),
        "target": expected_action.get("target_name"),
        "target_name": expected_action.get("target_name"),
        "target_index": expected_action.get("target_index"),
        "candidate_id": expected_action.get("candidate_id"),
        "confidence": expected_action.get("confidence"),
        "decision_tags": list(expected_action.get("decision_tags", []) or []),
        "evidence": ["Current benchmark expected action for weak-tag repair review."],
    }


def build_priority(case: dict[str, Any], comparison: dict[str, Any]) -> tuple[float, list[str]]:
    weak_tag = str((case.get("repair_context", {}) or {}).get("weak_tag", case.get("benchmark_tag", "unknown")) or "unknown")
    encounter_context = case.get("encounter_context", {}) if isinstance(case.get("encounter_context"), dict) else {}
    priority = 50.0
    reasons: list[str] = [f"weak-tag repair focus: {weak_tag}"]
    eval_accuracy = (case.get("repair_context", {}) or {}).get("eval_accuracy")
    if isinstance(eval_accuracy, (int, float)):
        priority += max(0.0, 30.0 * (1.0 - float(eval_accuracy)))
        reasons.append(f"teacher benchmark accuracy for {weak_tag} is {float(eval_accuracy):.2f}")
    if comparison.get("matches_top_choice") is False:
        priority += 20.0
        reasons.append("teacher top-1 currently disagrees with benchmark expected action")
    if str(encounter_context.get("profile_id", "") or "").strip() not in {"", "generic_visible_rollout"}:
        priority += 5.0
        reasons.append(f"encounter-specific context available: {encounter_context.get('profile_id')}")
    if bool((case.get("repair_context", {}) or {}).get("matched_failure_encounter")):
        priority += 10.0
        reasons.append("same encounter signature already appears in current failure set")
    transition_summary = case.get("transition_summary", {}) if isinstance(case.get("transition_summary"), dict) else {}
    player_delta = transition_summary.get("player_delta", {}) if isinstance(transition_summary.get("player_delta"), dict) else {}
    if weak_tag == "survive_block":
        block_delta = float(player_delta.get("block_delta", 0.0) or 0.0)
        priority += min(6.0, abs(block_delta))
        if block_delta > 0:
            reasons.append(f"block swing {block_delta:+.0f}")
    elif weak_tag == "trade_hp_for_tempo":
        hp_delta = float(player_delta.get("hp_delta", 0.0) or 0.0)
        priority += min(6.0, abs(hp_delta))
        if hp_delta != 0:
            reasons.append(f"hp swing {hp_delta:+.0f}")
    return round(priority, 2), reasons


def build_queue_item(path: Path) -> dict[str, Any] | None:
    case = load_json(path)
    state = case.get("state", {}) if isinstance(case.get("state"), dict) else {}
    if str(state.get("screen", "")).upper() != "COMBAT":
        return None
    teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
    if not isinstance(teacher, dict) or not teacher.get("available"):
        return None

    expected_action = case.get("expected_action", {}) if isinstance(case.get("expected_action"), dict) else {}
    weak_tag = str((case.get("repair_context", {}) or {}).get("weak_tag", case.get("benchmark_tag", "unknown")) or "unknown")
    recommendation = build_recommendation(teacher, expected_action, weak_tag)
    inferred_action = build_inferred_action(expected_action)
    comparison = compare_recommendation_to_inference(recommendation, inferred_action)
    priority, priority_reasons = build_priority(case, comparison)
    identity = case.get("identity", {}) if isinstance(case.get("identity"), dict) else {}
    repair_context = case.get("repair_context", {}) if isinstance(case.get("repair_context"), dict) else {}
    encounter_context = case.get("encounter_context", {}) if isinstance(case.get("encounter_context"), dict) else {}
    teacher_encounter_profile = dict(teacher.get("encounter_profile", {}) or {})

    return {
        "queue_id": str(case.get("benchmark_name", path.stem) or path.stem),
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": "teacher_repair_review",
        "benchmark_file": str(path.resolve()),
        "capture_file": str(path.resolve()),
        "capture_path": str(path.resolve()),
        "capture_tags": [weak_tag],
        "screen": "COMBAT",
        "turn": identity.get("turn"),
        "encounter_signature": identity.get("encounter_signature"),
        "encounter_context": {
            "benchmark_profile_id": encounter_context.get("profile_id"),
            "benchmark_display_name": encounter_context.get("display_name"),
            "benchmark_active_tags": list(encounter_context.get("active_tags", []) or []),
            "teacher_profile_id": teacher_encounter_profile.get("profile_id"),
            "teacher_display_name": teacher_encounter_profile.get("display_name"),
            "teacher_active_tags": list(teacher_encounter_profile.get("active_tags", []) or []),
        },
        "recommendation": recommendation,
        "inferred_action": inferred_action,
        "comparison": comparison,
        "repair_context": {
            "weak_tag": weak_tag,
            "eval_accuracy": repair_context.get("eval_accuracy"),
            "eval_total": repair_context.get("eval_total"),
            "matched_failure_encounter": repair_context.get("matched_failure_encounter"),
        },
        "label_stub": {
            "final_action_name": "",
            "final_card_name": "",
            "final_target_name": "",
            "approved_rank": None,
            "confirmed_tags": [weak_tag] if weak_tag else [],
            "note": "",
        },
        "manual_label": {
            "status": "pending",
            "use_for_training": True,
            "approved_rank": None,
            "chosen_action_name": "",
            "chosen_card_name": "",
            "chosen_card_index": None,
            "chosen_target_name": "",
            "chosen_target_index": None,
            "candidate_id": "",
            "confirmed_tags": [weak_tag] if weak_tag else [],
            "reviewer": "",
            "notes": "",
        },
    }


def collect_items(benchmark_dir: Path, *, include_matches: bool) -> tuple[list[dict[str, Any]], Counter[str]]:
    items: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for path in sorted(benchmark_dir.glob("*.json")):
        if not path.is_file():
            continue
        item = build_queue_item(path)
        if not isinstance(item, dict):
            continue
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        if not include_matches and comparison.get("matches_top_choice") is True:
            continue
        weak_tag = str((item.get("repair_context", {}) or {}).get("weak_tag", "unknown") or "unknown")
        counts[weak_tag] += 1
        items.append(item)
    items.sort(key=lambda item: (float(item.get("priority", 0.0) or 0.0), str(item.get("queue_id", ""))), reverse=True)
    return items, counts


def write_outputs(output_dir: Path, queue_items: list[dict[str, Any]], summary: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_queue.json"
    md_path = output_dir / "latest_queue.md"
    payload = {"summary": summary, "items": queue_items}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Combat Teacher Repair Queue",
        "",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- benchmark_dir: {summary.get('benchmark_dir', '')}",
        "",
        "## Weak Tags",
        "",
    ]
    for tag, count in list(summary.get("written_tag_counts", {}).items()):
        lines.append(f"- {tag}: {count}")
    if not summary.get("written_tag_counts"):
        lines.append("- none")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        inferred = item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] tag={((item.get('repair_context') or {}).get('weak_tag', 'unknown'))} "
            f"turn={item.get('turn', '?')} "
            f"top1={recommendation.get('action')}:{recommendation.get('card')} "
            f"expected={inferred.get('action')}:{inferred.get('card')} "
            f"rank={comparison.get('actual_rank_in_top_choices')} "
            f"file={item.get('benchmark_file', '')}"
        )
        reason = compact_text(" | ".join(str(entry) for entry in list(item.get("priority_reasons", []) or [])), 200)
        if reason:
            lines.append(f"  reasons: {reason}")
        for choice in list(recommendation.get("top_choices", []) or [])[:3]:
            if not isinstance(choice, dict):
                continue
            lines.append(
                f"  top#{choice.get('rank')} {choice.get('action_name')}:{choice.get('card_name')} "
                f"score={choice.get('score')} rel_conf={choice.get('rank_confidence')}"
            )

    md_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return json_path, md_path


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    items, tag_counts = collect_items(benchmark_dir, include_matches=bool(args.include_matches))
    max_items = max(0, int(args.max_items or 0))
    if max_items > 0:
        items = items[:max_items]
    written_tag_counts: Counter[str] = Counter()
    for item in items:
        weak_tag = str((item.get("repair_context", {}) or {}).get("weak_tag", "unknown") or "unknown")
        written_tag_counts[weak_tag] += 1

    summary = {
        "benchmark_dir": str(benchmark_dir),
        "item_count": len(items),
        "total_tag_counts": dict(tag_counts),
        "written_tag_counts": dict(written_tag_counts),
    }
    json_path, md_path = write_outputs(output_dir, items, summary)

    print(f"Repair queue items: {len(items)}")
    print(f"Benchmark dir: {benchmark_dir}")
    for tag, count in written_tag_counts.items():
        print(f"  - {tag}: {count}")
    print(f"JSON queue: {json_path}")
    print(f"Markdown queue: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
