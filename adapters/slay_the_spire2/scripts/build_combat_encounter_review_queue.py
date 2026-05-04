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
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_encounter_benchmarks"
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
from runtime_layout import ENCOUNTER_REVIEW_QUEUE_DIR


DEFAULT_OUTPUT_DIR = ENCOUNTER_REVIEW_QUEUE_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build an encounter-specific manual review queue for combat teacher benchmarks."
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing encounter benchmark JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for queue JSON/Markdown outputs.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Only include the given encounter profile id. Can be repeated.",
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
    score_breakdown = item.get("score_breakdown", {}) if isinstance(item.get("score_breakdown"), dict) else {}
    if not score_breakdown:
        score_breakdown = {
            key: item.get(key)
            for key in (
                "root_score",
                "rollout_bonus",
                "root_rank_bonus",
                "encounter_rank_bonus",
                "future_intent_bonus",
            )
            if isinstance(item.get(key), (int, float))
        }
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
        "score_gap_vs_best": item.get("margin_vs_best", item.get("regret")),
        "score_breakdown": score_breakdown,
        "projected_damage": preview.get("projected_damage"),
        "projected_block_delta": preview.get("projected_block_delta"),
        "projected_prevented_damage": preview.get("projected_prevented_damage"),
        "projected_unblocked_after": preview.get("projected_unblocked_after"),
        "remaining_energy": preview.get("remaining_energy"),
    }


def describe_enemy_intent(enemy: dict[str, Any]) -> str:
    intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
    if intents and isinstance(intents[0], dict):
        intent = intents[0]
        intent_type = str(intent.get("intent_type", "") or "").strip() or str(enemy.get("intent", "") or "").strip()
        total_damage = intent.get("total_damage")
        hits = intent.get("hits")
        if isinstance(total_damage, int) and total_damage > 0:
            if isinstance(hits, int) and hits > 1:
                return f"{intent_type} {total_damage} ({hits} hits)"
            return f"{intent_type} {total_damage}"
        return intent_type or "Unknown"
    return str(enemy.get("intent", "") or "Unknown").strip() or "Unknown"


def build_state_summary(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = [enemy for enemy in list(combat.get("enemies", []) or []) if isinstance(enemy, dict)]
    return {
        "turn": state.get("turn"),
        "player": {
            "current_hp": player.get("current_hp", (state.get("run", {}) if isinstance(state.get("run"), dict) else {}).get("current_hp")),
            "max_hp": player.get("max_hp", (state.get("run", {}) if isinstance(state.get("run"), dict) else {}).get("max_hp")),
            "block": player.get("block"),
            "energy": player.get("energy"),
        },
        "incoming_damage": state.get("incoming_damage"),
        "enemies": [
            {
                "index": enemy.get("index"),
                "name": enemy.get("name"),
                "current_hp": enemy.get("current_hp"),
                "max_hp": enemy.get("max_hp"),
                "block": enemy.get("block"),
                "intent": describe_enemy_intent(enemy),
            }
            for enemy in enemies
        ],
    }


def choice_signature(choice: dict[str, Any]) -> tuple[str, str, str, int | None]:
    return (
        str(choice.get("action_name", "") or "").strip(),
        str(choice.get("card_name", "") or "").strip(),
        str(choice.get("target_name", "") or "").strip(),
        choice.get("target_index") if isinstance(choice.get("target_index"), int) else None,
    )


def choice_score_gap(choice: dict[str, Any], best_score: float) -> float | None:
    gap = choice.get("score_gap_vs_best")
    if isinstance(gap, (int, float)):
        return float(gap)
    score = choice.get("score")
    if isinstance(score, (int, float)):
        return float(best_score) - float(score)
    return None


def summarize_top_choice_group(top_choices: list[dict[str, Any]]) -> dict[str, Any]:
    choices = [choice for choice in top_choices if isinstance(choice, dict)]
    if not choices:
        return {
            "equivalent_top_choice_count": 0,
            "next_distinct_rank": None,
            "next_distinct_gap": None,
        }

    best = choices[0]
    best_score = float(best.get("score", 0.0) or 0.0)
    best_signature = choice_signature(best)
    equivalent_count = 0
    next_distinct_rank = None
    next_distinct_gap = None

    for choice in choices:
        gap = choice_score_gap(choice, best_score)
        if choice_signature(choice) == best_signature and (gap is None or abs(gap) <= 0.05):
            equivalent_count += 1
            continue
        next_distinct_rank = choice.get("rank") if isinstance(choice.get("rank"), int) else None
        next_distinct_gap = gap
        break

    return {
        "equivalent_top_choice_count": equivalent_count,
        "next_distinct_rank": next_distinct_rank,
        "next_distinct_gap": next_distinct_gap,
    }


def build_recommendation(teacher: dict[str, Any], expected_action: dict[str, Any], review_focus: str) -> dict[str, Any]:
    best_action = teacher.get("best_action", {}) if isinstance(teacher.get("best_action"), dict) else {}
    ranked_candidates = [item for item in list(teacher.get("ranked_candidates", []) or []) if isinstance(item, dict)]
    top_choices = [format_candidate_choice(item, rank=index) for index, item in enumerate(ranked_candidates, start=1)]
    top_choice_summary = summarize_top_choice_group(top_choices)
    best_probability = best_action.get("teacher_probability")
    if best_probability is None and top_choices:
        best_probability = top_choices[0].get("rank_confidence")
    preview = best_action.get("preview", {}) if isinstance(best_action.get("preview"), dict) else {}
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
        "score": best_action.get("score", best_action.get("ranking_score", best_action.get("root_score"))),
        "equivalent_top_choice_count": top_choice_summary.get("equivalent_top_choice_count"),
        "next_distinct_rank": top_choice_summary.get("next_distinct_rank"),
        "next_distinct_gap": top_choice_summary.get("next_distinct_gap"),
        "score_breakdown": dict(best_action.get("score_breakdown", {}) or {}),
        "intent_forecast": dict(teacher.get("intent_forecast", {}) or {}),
        "projected_damage": preview.get("projected_damage"),
        "projected_block_delta": preview.get("projected_block_delta"),
        "projected_prevented_damage": preview.get("projected_prevented_damage"),
        "projected_unblocked_after": preview.get("projected_unblocked_after"),
        "remaining_energy": preview.get("remaining_energy"),
        "reason": review_focus,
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
        "evidence": ["Current encounter benchmark expected action."],
    }


def build_priority(case: dict[str, Any], teacher: dict[str, Any], comparison: dict[str, Any]) -> tuple[float, list[str]]:
    encounter_context = case.get("encounter_context", {}) if isinstance(case.get("encounter_context"), dict) else {}
    teacher_encounter = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
    profile_id = str(encounter_context.get("profile_id", "unknown") or "unknown")
    teacher_profile_id = str(teacher_encounter.get("profile_id", "unknown") or "unknown")
    expected_action = case.get("expected_action", {}) if isinstance(case.get("expected_action"), dict) else {}
    priority = 60.0
    reasons = [f"encounter focus: {profile_id}"]
    recommendation = comparison.get("recommended", {}) if isinstance(comparison.get("recommended"), dict) else {}
    if comparison.get("matches_top_choice") is False:
        priority += 20.0
        reasons.append("teacher top-1 disagrees with the encounter benchmark")
    if comparison.get("matches_top3") is False:
        priority += 10.0
        reasons.append("benchmark action is not present in the visible ranked choices")
    actual_rank = comparison.get("actual_rank_in_top_choices")
    if isinstance(actual_rank, int) and actual_rank > 1:
        priority += max(0.0, 6.0 - float(actual_rank))
        reasons.append(f"benchmark action only appears at ranked choice #{actual_rank}")
    equivalent_top_count = recommendation.get("equivalent_top_choice_count")
    if isinstance(equivalent_top_count, int) and equivalent_top_count > 1:
        reasons.append(f"top-1 has {equivalent_top_count} equivalent copies")
    next_distinct_gap = recommendation.get("next_distinct_gap")
    if isinstance(next_distinct_gap, (int, float)):
        if float(next_distinct_gap) <= 2.0:
            priority += 6.0
            reasons.append("top-1 and the next distinct option are still very close")
        elif float(next_distinct_gap) <= 5.0:
            priority += 3.0
            reasons.append("top-1 and the next distinct option are still close")
    if profile_id and teacher_profile_id and profile_id != teacher_profile_id:
        priority += 8.0
        reasons.append(f"teacher detected {teacher_profile_id} instead of benchmark profile {profile_id}")
    regret = (teacher.get("best_action", {}) if isinstance(teacher.get("best_action"), dict) else {}).get("regret")
    if isinstance(regret, (int, float)):
        priority += min(8.0, max(0.0, float(regret)))
    action_name = str(expected_action.get("action_name", "") or "")
    if action_name == "play_card":
        priority += 2.0
    return round(priority, 2), reasons


def build_queue_item(path: Path) -> dict[str, Any] | None:
    case = load_json(path)
    state = case.get("state", {}) if isinstance(case.get("state"), dict) else {}
    if str(state.get("screen", "")).upper() != "COMBAT":
        return None

    teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
    if not isinstance(teacher, dict) or not teacher.get("available"):
        return None

    encounter_context = case.get("encounter_context", {}) if isinstance(case.get("encounter_context"), dict) else {}
    expected_action = case.get("expected_action", {}) if isinstance(case.get("expected_action"), dict) else {}
    review_focus = str(encounter_context.get("review_focus", "") or "").strip() or "Encounter benchmark review."
    recommendation = build_recommendation(teacher, expected_action, review_focus)
    inferred_action = build_inferred_action(expected_action)
    comparison = compare_recommendation_to_inference(recommendation, inferred_action)
    comparison["recommended"] = recommendation
    priority, priority_reasons = build_priority(case, teacher, comparison)
    identity = case.get("identity", {}) if isinstance(case.get("identity"), dict) else {}
    teacher_encounter = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
    profile_id = str(encounter_context.get("profile_id", "unknown") or "unknown")

    return {
        "queue_id": str(case.get("benchmark_name", path.stem) or path.stem),
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": "encounter_teacher_review",
        "benchmark_file": str(path.resolve()),
        "capture_file": str(path.resolve()),
        "capture_path": str(path.resolve()),
        "capture_tags": unique_texts([profile_id] + list(expected_action.get("decision_tags", []) or [])),
        "screen": "COMBAT",
        "turn": identity.get("turn"),
        "encounter_signature": identity.get("encounter_signature"),
        "encounter_context": {
            "benchmark_profile_id": encounter_context.get("profile_id"),
            "benchmark_display_name": encounter_context.get("display_name"),
            "benchmark_active_tags": list(encounter_context.get("active_tags", []) or []),
            "teacher_profile_id": teacher_encounter.get("profile_id"),
            "teacher_display_name": teacher_encounter.get("display_name"),
            "teacher_active_tags": list(teacher_encounter.get("active_tags", []) or []),
            "review_focus": encounter_context.get("review_focus"),
            "intent_forecast_summary": ((teacher.get("intent_forecast", {}) if isinstance(teacher.get("intent_forecast"), dict) else {}).get("summary")),
        },
        "state_summary": build_state_summary(state),
        "recommendation": recommendation,
        "inferred_action": inferred_action,
        "comparison": comparison,
        "label_stub": {
            "final_action_name": "",
            "final_card_name": "",
            "final_target_name": "",
            "approved_rank": None,
            "confirmed_tags": [profile_id] if profile_id else [],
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
            "confirmed_tags": [profile_id] if profile_id else [],
            "reviewer": "",
            "notes": "",
        },
    }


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


def collect_items(
    benchmark_dir: Path,
    *,
    include_matches: bool,
    encounter_profiles: set[str],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    items: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for path in sorted(benchmark_dir.glob("*.json")):
        if not path.is_file():
            continue
        item = build_queue_item(path)
        if not isinstance(item, dict):
            continue
        benchmark_profile = str(((item.get("encounter_context") or {}).get("benchmark_profile_id", "unknown")) or "unknown")
        if encounter_profiles and benchmark_profile not in encounter_profiles:
            continue
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        if not include_matches and comparison.get("matches_top_choice") is True:
            continue
        counts[benchmark_profile] += 1
        items.append(item)
    items.sort(
        key=lambda item: (float(item.get("priority", 0.0) or 0.0), str(item.get("queue_id", ""))),
        reverse=True,
    )
    return items, counts


def write_outputs(output_dir: Path, queue_items: list[dict[str, Any]], summary: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_queue.json"
    md_path = output_dir / "latest_queue.md"
    payload = {"summary": summary, "items": queue_items}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Combat Encounter Review Queue",
        "",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- benchmark_dir: {summary.get('benchmark_dir', '')}",
        f"- encounter_profiles: {', '.join(summary.get('written_profile_counts', {}).keys()) or '(none)'}",
        "",
        "## Encounter Profiles",
        "",
    ]
    for profile_id, count in list(summary.get("written_profile_counts", {}).items()):
        lines.append(f"- {profile_id}: {count}")
    if not summary.get("written_profile_counts"):
        lines.append("- none")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        inferred = item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] profile={encounter_context.get('benchmark_profile_id')} "
            f"teacher={encounter_context.get('teacher_profile_id')} "
            f"turn={item.get('turn', '?')} "
            f"top1={recommendation.get('action')}:{recommendation.get('card')} "
            f"expected={inferred.get('action')}:{inferred.get('card')} "
            f"rank={comparison.get('actual_rank_in_top_choices')} "
            f"file={item.get('benchmark_file', '')}"
        )
        reason = compact_text(" | ".join(str(entry) for entry in list(item.get("priority_reasons", []) or [])), 220)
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
    encounter_profiles = {
        str(item).strip()
        for item in list(args.encounter_profile or [])
        if str(item).strip()
    }
    items, profile_counts = collect_items(
        benchmark_dir,
        include_matches=bool(args.include_matches),
        encounter_profiles=encounter_profiles,
    )
    max_items = max(0, int(args.max_items or 0))
    if max_items > 0:
        items = items[:max_items]
    written_profile_counts: Counter[str] = Counter()
    for item in items:
        encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
        written_profile = str(encounter_context.get("benchmark_profile_id", "unknown") or "unknown")
        written_profile_counts[written_profile] += 1

    summary = {
        "benchmark_dir": str(benchmark_dir),
        "item_count": len(items),
        "requested_encounter_profiles": sorted(encounter_profiles),
        "total_profile_counts": dict(profile_counts),
        "written_profile_counts": dict(written_profile_counts),
    }
    json_path, md_path = write_outputs(output_dir, items, summary)

    print(f"Encounter review queue items: {len(items)}")
    print(f"Benchmark dir: {benchmark_dir}")
    for profile_id, count in written_profile_counts.items():
        print(f"  - {profile_id}: {count}")
    print(f"JSON queue: {json_path}")
    print(f"Markdown queue: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
