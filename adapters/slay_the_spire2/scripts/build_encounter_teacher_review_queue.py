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
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "encounter_teacher_benchmarks"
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
from runtime_layout import ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR


DEFAULT_OUTPUT_DIR = ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a manual review queue for encounter-specific combat teacher benchmarks."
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
        help="Only include cases whose encounter_profile.profile_id matches one of these values.",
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


def case_encounter_profile(case: dict[str, Any]) -> dict[str, Any]:
    profile = case.get("encounter_profile")
    if not isinstance(profile, dict):
        profile = case.get("encounter_context", {})
    return dict(profile or {})


def profile_id(profile: dict[str, Any]) -> str:
    return str(profile.get("profile_id", "") or "generic_visible_rollout")


def format_candidate_choice(item: dict[str, Any], rank: int) -> dict[str, Any]:
    teacher_score = item.get("teacher_score")
    if teacher_score is None:
        teacher_score = item.get("score", item.get("root_score"))
    return {
        "rank": rank,
        "action_name": item.get("action_name"),
        "card_name": item.get("card_name"),
        "card_index": item.get("card_index"),
        "target_name": item.get("target_name"),
        "target_index": item.get("target_index"),
        "candidate_id": item.get("candidate_id"),
        "score": teacher_score,
        "rank_confidence": item.get("teacher_probability"),
        "score_gap_vs_best": item.get("margin_vs_best"),
    }


def build_recommendation(teacher: dict[str, Any], expected_action: dict[str, Any], case_profile: dict[str, Any]) -> dict[str, Any]:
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
        "reason": f"Encounter review for `{profile_id(case_profile)}`.",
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
        "evidence": ["Encounter benchmark expected action."],
    }


def build_priority(
    case: dict[str, Any],
    comparison: dict[str, Any],
    case_profile: dict[str, Any],
    teacher_profile: dict[str, Any],
) -> tuple[float, list[str]]:
    benchmark_profile_id = profile_id(case_profile)
    teacher_profile_id = profile_id(teacher_profile)
    priority = 55.0
    reasons = [f"encounter focus: {benchmark_profile_id}"]
    if comparison.get("matches_top_choice") is False:
        priority += 20.0
        reasons.append("teacher top-1 currently disagrees with benchmark expected action")
    actual_rank = comparison.get("actual_rank_in_top_choices")
    if isinstance(actual_rank, int) and actual_rank > 1:
        priority += max(0.0, 8.0 - float(actual_rank))
        reasons.append(f"expected action only appears at ranked choice #{actual_rank}")
    elif actual_rank is None and comparison.get("matches_top_choice") is False:
        priority += 10.0
        reasons.append("expected action is missing from the visible top choices")
    if teacher_profile_id != benchmark_profile_id:
        priority += 12.0
        reasons.append(f"solver detected `{teacher_profile_id}` instead of benchmark `{benchmark_profile_id}`")
    benchmark_tag = str(case.get("benchmark_tag", "") or "").strip()
    if benchmark_tag:
        priority += 2.0
        reasons.append(f"benchmark tag: {benchmark_tag}")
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
    case_profile = case_encounter_profile(case)
    teacher_profile = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
    recommendation = build_recommendation(teacher, expected_action, case_profile)
    inferred_action = build_inferred_action(expected_action)
    comparison = compare_recommendation_to_inference(recommendation, inferred_action)
    priority, priority_reasons = build_priority(case, comparison, case_profile, teacher_profile)
    identity = case.get("identity", {}) if isinstance(case.get("identity"), dict) else {}

    confirmed_tags = [
        str(tag).strip()
        for tag in list(expected_action.get("decision_tags", []) or [])
        if str(tag).strip()
    ]

    return {
        "queue_id": str(case.get("benchmark_name", path.stem) or path.stem),
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": "encounter_teacher_review",
        "benchmark_file": str(path.resolve()),
        "capture_file": str(path.resolve()),
        "capture_path": str(path.resolve()),
        "capture_tags": confirmed_tags,
        "screen": "COMBAT",
        "turn": identity.get("turn"),
        "benchmark_tag": case.get("benchmark_tag"),
        "encounter_signature": identity.get("encounter_signature"),
        "encounter_profile": {
            "benchmark": case_profile,
            "teacher": teacher_profile,
            "matched": profile_id(case_profile) == profile_id(dict(teacher_profile or {})),
        },
        "recommendation": recommendation,
        "inferred_action": inferred_action,
        "comparison": comparison,
        "label_stub": {
            "final_action_name": "",
            "final_card_name": "",
            "final_target_name": "",
            "approved_rank": None,
            "confirmed_tags": confirmed_tags,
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
            "confirmed_tags": confirmed_tags,
            "reviewer": "",
            "notes": "",
        },
    }


def collect_items(
    benchmark_dir: Path,
    *,
    include_matches: bool,
    allowed_profiles: set[str],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    items: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for path in sorted(benchmark_dir.glob("*.json")):
        if not path.is_file():
            continue
        item = build_queue_item(path)
        if not isinstance(item, dict):
            continue
        encounter_profile_block = item.get("encounter_profile", {}) if isinstance(item.get("encounter_profile"), dict) else {}
        benchmark_profile = encounter_profile_block.get("benchmark", {}) if isinstance(encounter_profile_block.get("benchmark"), dict) else {}
        benchmark_profile_id = profile_id(dict(benchmark_profile or {}))
        if allowed_profiles and benchmark_profile_id not in allowed_profiles:
            continue
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        if not include_matches and comparison.get("matches_top_choice") is True:
            continue
        counts[benchmark_profile_id] += 1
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
        "# Encounter Teacher Review Queue",
        "",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- benchmark_dir: {summary.get('benchmark_dir', '')}",
        f"- encounter_profile_filter: {', '.join(summary.get('encounter_profile_filter', [])) or 'all'}",
        "",
        "## Encounter Profiles",
        "",
    ]
    for label, count in list(summary.get("written_profile_counts", {}).items()):
        lines.append(f"- {label}: {count}")
    if not summary.get("written_profile_counts"):
        lines.append("- none")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        inferred = item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        encounter_profile_block = item.get("encounter_profile", {}) if isinstance(item.get("encounter_profile"), dict) else {}
        benchmark_profile = encounter_profile_block.get("benchmark", {}) if isinstance(encounter_profile_block.get("benchmark"), dict) else {}
        teacher_profile = encounter_profile_block.get("teacher", {}) if isinstance(encounter_profile_block.get("teacher"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] profile={profile_id(dict(benchmark_profile or {}))} "
            f"turn={item.get('turn', '?')} "
            f"top1={recommendation.get('action')}:{recommendation.get('card')} "
            f"expected={inferred.get('action')}:{inferred.get('card')} "
            f"rank={comparison.get('actual_rank_in_top_choices')} "
            f"teacher_profile={profile_id(dict(teacher_profile or {}))} "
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
    allowed_profiles = {
        str(value).strip()
        for value in list(args.encounter_profile or [])
        if str(value).strip()
    }
    items, profile_counts = collect_items(
        benchmark_dir,
        include_matches=bool(args.include_matches),
        allowed_profiles=allowed_profiles,
    )
    auto_included_matches = False
    if not items and not args.include_matches:
        items, profile_counts = collect_items(
            benchmark_dir,
            include_matches=True,
            allowed_profiles=allowed_profiles,
        )
        auto_included_matches = bool(items)
    max_items = max(0, int(args.max_items or 0))
    if max_items > 0:
        items = items[:max_items]
    written_profile_counts: Counter[str] = Counter()
    for item in items:
        encounter_profile_block = item.get("encounter_profile", {}) if isinstance(item.get("encounter_profile"), dict) else {}
        benchmark_profile = encounter_profile_block.get("benchmark", {}) if isinstance(encounter_profile_block.get("benchmark"), dict) else {}
        written_profile_counts[profile_id(dict(benchmark_profile or {}))] += 1

    summary = {
        "benchmark_dir": str(benchmark_dir),
        "item_count": len(items),
        "encounter_profile_filter": sorted(allowed_profiles),
        "auto_included_matches": auto_included_matches,
        "total_profile_counts": dict(profile_counts),
        "written_profile_counts": dict(written_profile_counts),
    }
    json_path, md_path = write_outputs(output_dir, items, summary)

    print(f"Encounter review items: {len(items)}")
    print(f"Benchmark dir: {benchmark_dir}")
    if auto_included_matches:
        print("Auto fallback: included matched cases because no mismatches were present.")
    for label, count in written_profile_counts.items():
        print(f"  - {label}: {count}")
    print(f"JSON queue: {json_path}")
    print(f"Markdown queue: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
