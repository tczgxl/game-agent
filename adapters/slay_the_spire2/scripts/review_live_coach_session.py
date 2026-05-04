from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import sys


ADAPTER_DIR = Path(__file__).resolve().parents[1]
CURRENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import LIVE_COACH_SESSION_DIR


DEFAULT_SESSION_DIR = LIVE_COACH_SESSION_DIR

from live_combat_coach import compare_recommendation_to_inference  # noqa: E402


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def compact_text(value: Any, limit: int = 140) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def load_session(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("Session file must contain a JSON object.")
    return payload


def find_latest_session(session_dir: Path) -> Path:
    files = sorted(session_dir.glob("*.json"), key=lambda item: item.stat().st_mtime)
    if not files:
        raise FileNotFoundError(f"No session logs found under {session_dir}")
    return files[-1]


def format_action(snapshot: dict[str, Any]) -> str:
    if not isinstance(snapshot, dict):
        return "unknown"
    action_name = str(snapshot.get("action_name", "")).strip() or "unknown"
    if action_name == "play_card":
        card_name = str(snapshot.get("card_name", "")).strip() or f"card_index={snapshot.get('card_index', '?')}"
        target_name = str(snapshot.get("target_name", "")).strip()
        if target_name:
            return f"play {card_name} -> {target_name}"
        return f"play {card_name}"
    if action_name == "end_turn":
        return "end_turn"
    return action_name


def summarize_session(payload: dict[str, Any]) -> dict[str, Any]:
    transitions = list(payload.get("transitions", []) or [])
    overrides = list(payload.get("overrides", []) or [])

    inferred_counter: Counter = Counter()
    recommended_tags: Counter = Counter()
    actual_tags: Counter = Counter()
    compare_total = 0
    top1_match = 0
    top3_match = 0
    unknown_count = 0

    for item in transitions:
        if not isinstance(item, dict):
            continue
        inference = item.get("inferred_user_action", {}) if isinstance(item.get("inferred_user_action"), dict) else {}
        comparison = item.get("top_recommendation_comparison", {}) if isinstance(item.get("top_recommendation_comparison"), dict) else {}
        action_name = str(inference.get("action_name", "")).strip() or "unknown"
        inferred_counter[action_name] += 1
        if action_name == "unknown":
            unknown_count += 1

        before = item.get("before", {}) if isinstance(item.get("before"), dict) else {}
        recommendation = before.get("coach_recommendation", {}) if isinstance(before.get("coach_recommendation"), dict) else {}
        if not comparison and recommendation and inference:
            comparison = compare_recommendation_to_inference(recommendation, inference)
        for tag in list(recommendation.get("decision_tags", []) or []):
            recommended_tags[str(tag)] += 1
        for tag in list(inference.get("decision_tags", []) or []):
            actual_tags[str(tag)] += 1

        if comparison.get("available"):
            compare_total += 1
            if comparison.get("matches_top_choice") is True:
                top1_match += 1
            if comparison.get("matches_top3") is True:
                top3_match += 1

    return {
        "transition_count": len(transitions),
        "override_count": len(overrides),
        "compare_total": compare_total,
        "top1_match_rate": (top1_match / compare_total) if compare_total else 0.0,
        "top3_match_rate": (top3_match / compare_total) if compare_total else 0.0,
        "unknown_count": unknown_count,
        "inferred_actions": inferred_counter,
        "recommended_tags": recommended_tags,
        "actual_tags": actual_tags,
    }


def print_counter(title: str, counter: Counter, limit: int = 8) -> None:
    print(title)
    if not counter:
        print("- none")
        return
    for label, count in counter.most_common(limit):
        print(f"- {label}: {count}")


def print_top_choices(top_choices: list[dict[str, Any]]) -> None:
    if not top_choices:
        print("- no top choices stored")
        return
    for item in top_choices[:3]:
        if not isinstance(item, dict):
            continue
        rank = item.get("rank", "?")
        label = str(item.get("card_name", item.get("label", ""))).strip() or str(item.get("label", "candidate")).strip()
        action_name = str(item.get("action_name", "")).strip()
        target_name = str(item.get("target_name", "")).strip()
        score = item.get("score")
        rank_confidence = item.get("rank_confidence")
        target_suffix = f" -> {target_name}" if target_name else ""
        score_suffix = f", score={score}" if isinstance(score, (int, float)) else ""
        confidence_suffix = f", rel_conf={rank_confidence}" if isinstance(rank_confidence, (int, float)) else ""
        print(f"- #{rank} {action_name} {label}{target_suffix}{score_suffix}{confidence_suffix}")


def print_override_cases(overrides: list[dict[str, Any]], limit: int = 5) -> None:
    print("Top Override Cases")
    if not overrides:
        print("- none")
        return

    ranked = sorted(
        [
            item
            for item in overrides
            if isinstance(item, dict)
        ],
        key=lambda item: (
            float((((item.get("comparison") or {}).get("recommended") or {}).get("confidence", 0.0) or 0.0)),
            float((((item.get("comparison") or {}).get("actual") or {}).get("confidence", 0.0) or 0.0)),
        ),
        reverse=True,
    )
    for item in ranked[:limit]:
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        recommended = comparison.get("recommended", {}) if isinstance(comparison.get("recommended"), dict) else {}
        actual = comparison.get("actual", {}) if isinstance(comparison.get("actual"), dict) else {}
        print(
            f"- turn={item.get('turn', '?')} top1={format_action(recommended)} "
            f"(conf={recommended.get('confidence', '?')}) actual={format_action(actual)} "
            f"(conf={actual.get('confidence', '?')}) rank={comparison.get('actual_rank_in_top_choices')}"
        )
        reason = compact_text(item.get("recommendation_reason", ""), 180)
        if reason:
            print(f"  reason: {reason}")
        print_top_choices(list(item.get("top_choices", []) or []))


def build_fallback_overrides(payload: dict[str, Any]) -> list[dict[str, Any]]:
    transitions = list(payload.get("transitions", []) or [])
    rows: list[dict[str, Any]] = []
    for item in transitions:
        if not isinstance(item, dict):
            continue
        before = item.get("before", {}) if isinstance(item.get("before"), dict) else {}
        recommendation = before.get("coach_recommendation", {}) if isinstance(before.get("coach_recommendation"), dict) else {}
        inference = item.get("inferred_user_action", {}) if isinstance(item.get("inferred_user_action"), dict) else {}
        if not recommendation or not inference:
            continue
        comparison = item.get("top_recommendation_comparison", {}) if isinstance(item.get("top_recommendation_comparison"), dict) else {}
        if not comparison:
            comparison = compare_recommendation_to_inference(recommendation, inference)
        if not comparison.get("available") or comparison.get("matches_top_choice") is not False:
            continue
        rows.append(
            {
                "transition_index": item.get("transition_index"),
                "detected_at": item.get("detected_at"),
                "turn": (before.get("combat_summary") or {}).get("turn"),
                "comparison": comparison,
                "top_choices": list(recommendation.get("top_choices", []) or []),
                "recommendation_reason": recommendation.get("reason"),
            }
        )
    return rows


def print_latest_scene(payload: dict[str, Any]) -> None:
    latest = payload.get("latest_actionable_scene", {}) if isinstance(payload.get("latest_actionable_scene"), dict) else {}
    recommendation = latest.get("coach_recommendation", {}) if isinstance(latest.get("coach_recommendation"), dict) else {}
    if not latest:
        return
    print("Latest Actionable Scene")
    print(f"- screen: {latest.get('screen')}")
    combat_summary = latest.get("combat_summary", {}) if isinstance(latest.get("combat_summary"), dict) else {}
    if combat_summary:
        print(
            f"- turn={combat_summary.get('turn', '?')} energy={combat_summary.get('player_energy', '?')} "
            f"incoming={combat_summary.get('incoming_damage', '?')} enemies={combat_summary.get('enemy_count', '?')}"
        )
    print(f"- top1: {format_action(recommendation)}")
    print(f"- top1_confidence: {recommendation.get('confidence', '?')}")
    print_top_choices(list(recommendation.get("top_choices", []) or []))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Review a live combat coach session log.")
    parser.add_argument(
        "--session-file",
        default="",
        help="Exact session log path. Default uses the latest file under the adapter runtime live_coach_sessions directory.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=5,
        help="How many override cases to print. Default is 5.",
    )
    return parser.parse_args()


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    session_path = Path(args.session_file).resolve() if args.session_file else find_latest_session(DEFAULT_SESSION_DIR)
    payload = load_session(session_path)
    summary = summarize_session(payload)
    overrides = list(payload.get("overrides", []) or [])
    if not overrides:
        overrides = build_fallback_overrides(payload)

    print(f"Session: {session_path}")
    print(f"session_id: {payload.get('session_id', '')}")
    print(f"started_at: {payload.get('started_at', '')}")
    print(f"updated_at: {payload.get('updated_at', '')}")
    print(f"transitions: {summary['transition_count']}")
    print(f"overrides: {len(overrides)}")
    print(f"compare_total: {summary['compare_total']}")
    print(f"top1_match_rate: {summary['top1_match_rate']:.2%}")
    print(f"top3_match_rate: {summary['top3_match_rate']:.2%}")
    print(f"unknown_inference_count: {summary['unknown_count']}")
    print("")
    print_counter("Inferred Action Breakdown", summary["inferred_actions"])
    print("")
    print_counter("Recommended Decision Tags", summary["recommended_tags"])
    print("")
    print_counter("Actual Decision Tags", summary["actual_tags"])
    print("")
    print_latest_scene(payload)
    print("")
    print_override_cases(overrides, limit=max(1, int(args.top)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
