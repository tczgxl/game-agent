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
CURRENT_DIR = Path(__file__).resolve().parent
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_encounter_benchmarks"
GENERIC_PROFILE_ID = "generic_visible_rollout"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR
from build_live_coach_label_queue import (  # noqa: E402
    load_existing_queue_items,
    merge_label_state,
    preserve_existing_labeled_items,
)
from combat_encounter_profile import detect_encounter_profile_from_state  # noqa: E402
from live_combat_coach import build_scene_key  # noqa: E402


DEFAULT_OUTPUT_DIR = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build an encounter-specific manual review queue directly from live combat captures."
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Directory containing live combat capture JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for queue JSON/Markdown outputs.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing applied encounter benchmark files for optional queue back-links.",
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
        help="Maximum number of queue items to write before preserved labels are appended.",
    )
    parser.add_argument(
        "--per-profile-limit",
        type=int,
        default=20,
        help="Maximum number of written items per encounter profile. Default: 20.",
    )
    parser.add_argument(
        "--include-generic",
        action="store_true",
        help="Also include generic captures that do not resolve to an encounter-specific profile.",
    )
    parser.add_argument(
        "--keep-duplicates",
        action="store_true",
        help="Keep duplicate scene keys instead of collapsing to the latest capture per scene.",
    )
    parser.add_argument(
        "--include-routine",
        action="store_true",
        help="Also include routine high-confidence / wide-gap scenes instead of only disagreement-heavy review targets.",
    )
    parser.add_argument(
        "--max-next-gap",
        type=float,
        default=5.0,
        help="Treat the top decision as disagreement-heavy when the next distinct option gap is at or below this value.",
    )
    parser.add_argument(
        "--max-top1-confidence",
        type=float,
        default=0.82,
        help="Treat the top decision as disagreement-heavy when top-1 confidence is at or below this value.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def compact_text(value: Any, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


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


def infer_encounter_signature(state: dict[str, Any]) -> str:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = [enemy for enemy in list(combat.get("enemies", []) or []) if isinstance(enemy, dict)]
    names = [
        str(enemy.get("name") or enemy.get("display_name") or enemy.get("enemy_id") or "").strip()
        for enemy in enemies
        if str(enemy.get("name") or enemy.get("display_name") or enemy.get("enemy_id") or "").strip()
    ]
    return " | ".join(names)


def resolve_existing_benchmark_file(
    benchmark_dir: Path,
    *,
    scene_key: str,
    profile_id: str,
    turn: Any,
) -> str:
    if not benchmark_dir.exists():
        return ""
    scene_prefix = str(scene_key or "").strip()[:8]
    profile_text = str(profile_id or "").strip()
    turn_text = str(turn if isinstance(turn, int) else "").strip()
    for path in sorted(benchmark_dir.glob("*.json")):
        name = path.name
        if scene_prefix and scene_prefix not in name:
            continue
        if profile_text and profile_text not in name:
            continue
        if turn_text and f"turn_{turn_text}" not in name:
            continue
        return str(path.resolve())
    return ""


def format_candidate_choice(item: dict[str, Any], rank: int) -> dict[str, Any]:
    teacher_score = item.get("teacher_score")
    if teacher_score is None:
        teacher_score = item.get("score", item.get("ranking_score", item.get("root_score")))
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


def extract_decision_tags(action: dict[str, Any]) -> list[str]:
    preview = action.get("preview", {}) if isinstance(action.get("preview"), dict) else {}
    return unique_texts(list(action.get("decision_tags", []) or []) + list(preview.get("decision_tags", []) or []))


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


def build_recommendation(teacher: dict[str, Any], raw_profile: dict[str, Any]) -> dict[str, Any]:
    best_action = teacher.get("best_action", {}) if isinstance(teacher.get("best_action"), dict) else {}
    ranked_candidates = [item for item in list(teacher.get("ranked_candidates", []) or []) if isinstance(item, dict)]
    top_choices = [format_candidate_choice(item, rank=index) for index, item in enumerate(ranked_candidates, start=1)]
    top_choice_summary = summarize_top_choice_group(top_choices)
    best_probability = best_action.get("teacher_probability")
    if best_probability is None and top_choices:
        best_probability = top_choices[0].get("rank_confidence")
    best_score = best_action.get("score", best_action.get("ranking_score", best_action.get("root_score")))
    review_focus = str(raw_profile.get("display_name", "") or "").strip() or "Encounter review"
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
        "confidence": best_probability,
        "score": best_score,
        "score_gap_vs_best": 0.0,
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
        "reason": str(best_action.get("reason", "") or "").strip()
        or f"Review current top-1 choice inside {review_focus}.",
        "decision_tags": extract_decision_tags(best_action),
        "top_choices": top_choices,
    }


def build_empty_inferred_action() -> dict[str, Any]:
    return {
        "action": "",
        "action_name": "",
        "card": "",
        "card_name": "",
        "card_index": None,
        "target": "",
        "target_name": "",
        "target_index": None,
        "confidence": None,
        "decision_tags": [],
        "evidence": ["No player action label yet; this queue is for encounter-specific manual review."],
    }


def build_comparison(
    raw_profile: dict[str, Any],
    teacher_profile: dict[str, Any],
    recommendation: dict[str, Any],
) -> dict[str, Any]:
    raw_profile_id = str(raw_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    teacher_profile_id = str(teacher_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    gap = recommendation.get("next_distinct_gap")
    confidence = recommendation.get("confidence")
    equivalent_top_count = recommendation.get("equivalent_top_choice_count")
    intent_forecast = recommendation.get("intent_forecast", {}) if isinstance(recommendation.get("intent_forecast"), dict) else {}
    bits = [f"profile={raw_profile_id}"]
    if teacher_profile_id != raw_profile_id:
        bits.append(f"teacher={teacher_profile_id}")
    if isinstance(equivalent_top_count, int) and equivalent_top_count > 1:
        bits.append(f"tied_top={equivalent_top_count}")
    if isinstance(gap, (int, float)):
        bits.append(f"next_distinct_gap={float(gap):.2f}")
    if isinstance(confidence, (int, float)):
        bits.append(f"top1_conf={float(confidence):.2f}")
    forecast_summary = str(intent_forecast.get("summary", "") or "").strip()
    if forecast_summary:
        bits.append(f"forecast={forecast_summary}")
    return {
        "available": True,
        "matches_top_choice": None,
        "matches_top3": None,
        "actual_rank_in_top_choices": None,
        "summary": " | ".join(bits),
    }


def build_priority(
    state: dict[str, Any],
    raw_profile: dict[str, Any],
    teacher_profile: dict[str, Any],
    recommendation: dict[str, Any],
) -> tuple[float, list[str]]:
    raw_profile_id = str(raw_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    teacher_profile_id = str(teacher_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    priority = 60.0 if raw_profile_id != GENERIC_PROFILE_ID else 25.0
    reasons = [f"encounter focus: {raw_profile_id}"]

    equivalent_top_count = recommendation.get("equivalent_top_choice_count")
    if isinstance(equivalent_top_count, int) and equivalent_top_count > 1:
        reasons.append(f"top-1 has {equivalent_top_count} equivalent copies")

    gap = recommendation.get("next_distinct_gap")
    if isinstance(gap, (int, float)):
        if float(gap) <= 2.0:
            priority += 18.0
            reasons.append("top-1 and the next distinct option are very close")
        elif float(gap) <= 5.0:
            priority += 10.0
            reasons.append("top-1 and the next distinct option are close enough to justify review")
        else:
            priority += 2.0
            reasons.append("top-1 is separated from the next distinct option")
    else:
        priority += 8.0
        reasons.append("no distinct alternative is currently available")

    confidence = recommendation.get("confidence")
    if isinstance(confidence, (int, float)):
        if float(confidence) < 0.72:
            priority += 10.0
            reasons.append("teacher confidence is still low")
        elif float(confidence) < 0.82:
            priority += 5.0
            reasons.append("teacher confidence is moderate")

    turn = state.get("turn")
    if isinstance(turn, int) and turn <= 3:
        priority += 4.0
        reasons.append("early-turn encounter setup decision")

    if raw_profile_id.endswith("_setup_window"):
        priority += 6.0
        reasons.append("setup-window profile is a high-value first review target")

    intent_forecast = recommendation.get("intent_forecast", {}) if isinstance(recommendation.get("intent_forecast"), dict) else {}
    pressure_in_turns = intent_forecast.get("pressure_in_turns")
    if isinstance(pressure_in_turns, int) and pressure_in_turns <= 1:
        priority += 4.0
        reasons.append("future pressure is one turn away in the fixed intent cycle")

    if teacher_profile_id != raw_profile_id:
        priority += 10.0
        reasons.append(f"teacher resolved {teacher_profile_id} instead of {raw_profile_id}")

    if isinstance(recommendation.get("target_index"), int):
        priority += 2.0
        reasons.append("targeted decision needs target-position confirmation")

    return round(priority, 2), reasons


def build_queue_item(
    *,
    path: Path,
    payload: dict[str, Any],
    state: dict[str, Any],
    scene_key: str,
    raw_profile: dict[str, Any],
    teacher: dict[str, Any],
    benchmark_dir: Path,
) -> dict[str, Any]:
    teacher_profile = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
    recommendation = build_recommendation(teacher, raw_profile)
    comparison = build_comparison(raw_profile, teacher_profile, recommendation)
    priority, priority_reasons = build_priority(state, raw_profile, teacher_profile, recommendation)
    raw_profile_id = str(raw_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    teacher_profile_id = str(teacher_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    benchmark_file = resolve_existing_benchmark_file(
        benchmark_dir,
        scene_key=scene_key,
        profile_id=raw_profile_id,
        turn=state.get("turn"),
    )

    return {
        "queue_id": f"{path.stem}__{scene_key[:12]}",
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": "encounter_live_capture_review",
        "screen": str(state.get("screen", "COMBAT") or "COMBAT"),
        "turn": state.get("turn"),
        "encounter_signature": infer_encounter_signature(state),
        "scene_key": scene_key,
        "capture_file": str(path.resolve()),
        "capture_path": str(path.resolve()),
        "benchmark_file": benchmark_file,
        "capture_tags": unique_texts(
            list(payload.get("tags", []) or [])
            + [raw_profile_id, teacher_profile_id]
            + list(recommendation.get("decision_tags", []) or [])
        ),
        "encounter_context": {
            "state_profile_id": raw_profile_id,
            "state_display_name": raw_profile.get("display_name"),
            "state_active_tags": list(raw_profile.get("active_tags", []) or []),
            "teacher_profile_id": teacher_profile_id,
            "teacher_display_name": teacher_profile.get("display_name"),
            "teacher_active_tags": list(teacher_profile.get("active_tags", []) or []),
            "review_focus": f"Confirm whether the top-ranked line fits {raw_profile.get('display_name', raw_profile_id)}.",
            "intent_forecast_summary": ((teacher.get("intent_forecast", {}) if isinstance(teacher.get("intent_forecast"), dict) else {}).get("summary")),
        },
        "state_summary": build_state_summary(state),
        "recommendation": recommendation,
        "inferred_action": build_empty_inferred_action(),
        "comparison": comparison,
        "label_stub": {
            "final_action_name": "",
            "final_card_name": "",
            "final_target_name": "",
            "approved_rank": None,
            "confirmed_tags": [],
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
            "confirmed_tags": [],
            "reviewer": "",
            "notes": "",
        },
    }


def is_high_disagreement_item(
    item: dict[str, Any],
    *,
    max_next_gap: float,
    max_top1_confidence: float,
) -> tuple[bool, list[str]]:
    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
    reasons: list[str] = []

    state_profile_id = str(encounter_context.get("state_profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    teacher_profile_id = str(encounter_context.get("teacher_profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
    if teacher_profile_id and state_profile_id and teacher_profile_id != state_profile_id:
        reasons.append("teacher_profile_mismatch")

    equivalent_top_count = recommendation.get("equivalent_top_choice_count")
    if isinstance(equivalent_top_count, int) and equivalent_top_count > 1:
        reasons.append("tied_top_choices")

    next_gap = recommendation.get("next_distinct_gap")
    if isinstance(next_gap, (int, float)) and float(next_gap) <= float(max_next_gap):
        reasons.append("small_top_gap")

    top1_confidence = recommendation.get("confidence")
    if isinstance(top1_confidence, (int, float)) and float(top1_confidence) <= float(max_top1_confidence):
        reasons.append("low_top1_confidence")

    return bool(reasons), reasons


def sanitize_existing_items(existing_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for item in existing_items:
        next_item = copy.deepcopy(item)
        manual_label = next_item.get("manual_label", {}) if isinstance(next_item.get("manual_label"), dict) else {}
        if manual_label:
            has_substantive_manual_work = any(
                (
                    str(manual_label.get("status", "")).strip().lower() not in {"", "pending"},
                    manual_label.get("use_for_training") is False,
                    isinstance(manual_label.get("approved_rank"), int),
                    bool(str(manual_label.get("chosen_action_name", "")).strip()),
                    bool(str(manual_label.get("chosen_card_name", "")).strip()),
                    isinstance(manual_label.get("chosen_card_index"), int),
                    bool(str(manual_label.get("chosen_target_name", "")).strip()),
                    isinstance(manual_label.get("chosen_target_index"), int),
                    bool(str(manual_label.get("candidate_id", "")).strip()),
                    bool(str(manual_label.get("reviewer", "")).strip()),
                    bool(str(manual_label.get("notes", "")).strip()),
                )
            )
            if not has_substantive_manual_work:
                manual_label["confirmed_tags"] = []
                next_item["manual_label"] = manual_label
        label_stub = next_item.get("label_stub", {}) if isinstance(next_item.get("label_stub"), dict) else {}
        if label_stub:
            has_substantive_stub_work = any(
                (
                    bool(str(label_stub.get("final_action_name", "")).strip()),
                    bool(str(label_stub.get("final_card_name", "")).strip()),
                    bool(str(label_stub.get("final_target_name", "")).strip()),
                    isinstance(label_stub.get("approved_rank"), int),
                    isinstance(label_stub.get("final_card_index"), int),
                    isinstance(label_stub.get("final_target_index"), int),
                    bool(str(label_stub.get("reviewer", "")).strip()),
                    bool(str(label_stub.get("note", "")).strip()),
                )
            )
            if not has_substantive_stub_work:
                label_stub["confirmed_tags"] = []
                next_item["label_stub"] = label_stub
        sanitized.append(next_item)
    return sanitized


def collect_capture_records(
    capture_dir: Path,
    *,
    encounter_profiles: set[str],
    include_generic: bool,
    keep_duplicates: bool,
) -> tuple[list[dict[str, Any]], dict[str, int], Counter[str]]:
    candidates_by_scene: dict[str, dict[str, Any]] = {}
    direct_candidates: list[dict[str, Any]] = []
    stats = {
        "files_seen": 0,
        "files_loaded": 0,
        "combat_states": 0,
        "profile_filtered_out": 0,
        "generic_filtered_out": 0,
    }
    raw_profile_counts: Counter[str] = Counter()

    for path in sorted(capture_dir.rglob("*.json"), key=lambda item: item.stat().st_mtime):
        stats["files_seen"] += 1
        try:
            payload = load_json(path)
        except Exception:
            continue
        stats["files_loaded"] += 1
        if not isinstance(payload, dict):
            continue
        state = payload.get("state")
        if not isinstance(state, dict):
            continue
        if str(state.get("screen", "")).upper() != "COMBAT":
            continue
        stats["combat_states"] += 1
        raw_profile = detect_encounter_profile_from_state(state)
        raw_profile_id = str(raw_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
        if not include_generic and raw_profile_id == GENERIC_PROFILE_ID:
            stats["generic_filtered_out"] += 1
            continue
        if encounter_profiles and raw_profile_id not in encounter_profiles:
            stats["profile_filtered_out"] += 1
            continue

        raw_profile_counts[raw_profile_id] += 1
        scene_key = build_scene_key(state)
        record = {
            "path": path,
            "payload": payload,
            "state": state,
            "raw_profile": raw_profile,
            "scene_key": scene_key,
        }
        if keep_duplicates:
            direct_candidates.append(record)
        else:
            candidates_by_scene[scene_key] = record

    if keep_duplicates:
        return direct_candidates, stats, raw_profile_counts
    return list(candidates_by_scene.values()), stats, raw_profile_counts


def collect_queue_items(
    capture_dir: Path,
    *,
    benchmark_dir: Path,
    encounter_profiles: set[str],
    include_generic: bool,
    keep_duplicates: bool,
    per_profile_limit: int,
    include_routine: bool,
    max_next_gap: float,
    max_top1_confidence: float,
) -> tuple[list[dict[str, Any]], dict[str, int], Counter[str], Counter[str]]:
    capture_records, stats, raw_profile_counts = collect_capture_records(
        capture_dir,
        encounter_profiles=encounter_profiles,
        include_generic=include_generic,
        keep_duplicates=keep_duplicates,
    )
    stats["candidate_captures"] = len(capture_records)
    stats["routine_filtered_out"] = 0
    teacher_profile_counts: Counter[str] = Counter()
    queue_items: list[dict[str, Any]] = []

    for record in capture_records:
        teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(record["state"]))
        if not isinstance(teacher, dict) or not teacher.get("available"):
            continue
        teacher_profile = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
        teacher_profile_id = str(teacher_profile.get("profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
        teacher_profile_counts[teacher_profile_id] += 1
        queue_item = build_queue_item(
            path=record["path"],
            payload=record["payload"],
            state=record["state"],
            scene_key=record["scene_key"],
            raw_profile=record["raw_profile"],
            teacher=teacher,
            benchmark_dir=benchmark_dir,
        )
        keep_item, disagreement_reasons = is_high_disagreement_item(
            queue_item,
            max_next_gap=max_next_gap,
            max_top1_confidence=max_top1_confidence,
        )
        queue_item["disagreement_focus"] = {
            "selected": bool(keep_item),
            "reasons": disagreement_reasons,
            "max_next_gap": float(max_next_gap),
            "max_top1_confidence": float(max_top1_confidence),
        }
        if not include_routine and not keep_item:
            stats["routine_filtered_out"] = int(stats.get("routine_filtered_out", 0) or 0) + 1
            continue
        queue_items.append(queue_item)

    queue_items.sort(
        key=lambda item: (
            float(item.get("priority", 0.0) or 0.0),
            str(item.get("turn", "")),
            str(item.get("queue_id", "")),
        ),
        reverse=True,
    )

    if per_profile_limit > 0:
        per_profile_counts: Counter[str] = Counter()
        limited_items: list[dict[str, Any]] = []
        for item in queue_items:
            encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
            profile_id = str(encounter_context.get("state_profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
            if per_profile_counts[profile_id] >= per_profile_limit:
                continue
            limited_items.append(item)
            per_profile_counts[profile_id] += 1
        queue_items = limited_items

    return queue_items, stats, raw_profile_counts, teacher_profile_counts


def write_outputs(output_dir: Path, queue_items: list[dict[str, Any]], summary: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_queue.json"
    md_path = output_dir / "latest_queue.md"
    payload = {"summary": summary, "items": queue_items}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Live Capture Encounter Review Queue",
        "",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- capture_dir: {summary.get('capture_dir', '')}",
        f"- candidate_captures: {summary.get('candidate_captures', 0)}",
        f"- deduped_scenes: {summary.get('deduped_scenes', 0)}",
        "",
        "## Raw Encounter Profiles",
        "",
    ]
    for profile_id, count in list(summary.get("raw_profile_counts", {}).items()):
        lines.append(f"- {profile_id}: {count}")
    if not summary.get("raw_profile_counts"):
        lines.append("- none")

    lines.extend(["", "## Teacher Encounter Profiles", ""])
    for profile_id, count in list(summary.get("teacher_profile_counts", {}).items()):
        lines.append(f"- {profile_id}: {count}")
    if not summary.get("teacher_profile_counts"):
        lines.append("- none")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] profile={encounter_context.get('state_profile_id')} "
            f"teacher={encounter_context.get('teacher_profile_id')} "
            f"turn={item.get('turn', '?')} "
            f"top1={recommendation.get('action_name')}:{recommendation.get('card_name')} "
            f"target={recommendation.get('target_name')}#{recommendation.get('target_index')} "
            f"capture={item.get('capture_path', '')}"
        )
        lines.append(f"  compare: {compact_text(comparison.get('summary', ''), 220)}")
        for choice in list(recommendation.get("top_choices", []) or [])[:3]:
            if not isinstance(choice, dict):
                continue
            lines.append(
                f"  top#{choice.get('rank')} {choice.get('action_name')}:{choice.get('card_name')} "
                f"target={choice.get('target_name')}#{choice.get('target_index')} "
                f"score={choice.get('score')} rel_conf={choice.get('rank_confidence')} gap={choice.get('score_gap_vs_best')}"
            )

    md_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return json_path, md_path


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    capture_dir = Path(args.capture_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    encounter_profiles = {
        str(item).strip()
        for item in list(args.encounter_profile or [])
        if str(item).strip()
    }

    existing_items, existing_warnings = load_existing_queue_items(output_dir)
    existing_items = sanitize_existing_items(existing_items)
    queue_items, stats, raw_profile_counts, teacher_profile_counts = collect_queue_items(
        capture_dir,
        benchmark_dir=benchmark_dir,
        encounter_profiles=encounter_profiles,
        include_generic=bool(args.include_generic),
        keep_duplicates=bool(args.keep_duplicates),
        per_profile_limit=max(0, int(args.per_profile_limit or 0)),
        include_routine=bool(args.include_routine),
        max_next_gap=float(args.max_next_gap),
        max_top1_confidence=float(args.max_top1_confidence),
    )
    deduped_scenes = len(
        {
            str(item.get("scene_key", "")).strip()
            for item in queue_items
            if str(item.get("scene_key", "")).strip()
        }
    )
    queue_items, merge_stats = merge_label_state(queue_items, existing_items)
    queue_items, preserve_stats = preserve_existing_labeled_items(queue_items, existing_items, int(args.max_items))

    written_profile_counts: Counter[str] = Counter()
    for item in queue_items:
        encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
        written_profile = str(encounter_context.get("state_profile_id", GENERIC_PROFILE_ID) or GENERIC_PROFILE_ID)
        written_profile_counts[written_profile] += 1

    summary = {
        "capture_dir": str(capture_dir),
        "files_seen": stats.get("files_seen", 0),
        "files_loaded": stats.get("files_loaded", 0),
        "combat_states": stats.get("combat_states", 0),
        "candidate_captures": stats.get("candidate_captures", 0),
        "deduped_scenes": deduped_scenes,
        "item_count": len(queue_items),
        "generic_filtered_out": stats.get("generic_filtered_out", 0),
        "profile_filtered_out": stats.get("profile_filtered_out", 0),
        "routine_filtered_out": stats.get("routine_filtered_out", 0),
        "raw_profile_counts": dict(raw_profile_counts),
        "teacher_profile_counts": dict(teacher_profile_counts),
        "written_profile_counts": dict(written_profile_counts),
        "merged_existing_labels": dict(merge_stats),
        "preserved_existing_labels": dict(preserve_stats),
    }
    json_path, md_path = write_outputs(output_dir, queue_items, summary)

    print(f"Capture dir: {capture_dir}")
    print(f"Files seen: {summary['files_seen']}")
    print(f"Files loaded: {summary['files_loaded']}")
    print(f"Combat states: {summary['combat_states']}")
    print(f"Candidate captures: {summary['candidate_captures']}")
    print(f"Queue items: {summary['item_count']}")
    print(f"Routine filtered out: {summary['routine_filtered_out']}")
    for profile_id, count in written_profile_counts.most_common():
        print(f"  - {profile_id}: {count}")
    for label_type, count in merge_stats.items():
        print(f"  - merged {label_type}: {count}")
    for label_type, count in preserve_stats.items():
        print(f"  - preserved {label_type}: {count}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")

    if existing_warnings:
        print("Warnings:")
        for warning in existing_warnings[:20]:
            print(f"  - {warning}")
        if len(existing_warnings) > 20:
            print(f"  - ... {len(existing_warnings) - 20} more warnings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
