from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import (
    COMBAT_LINEAR_CANDIDATE_POLICY,
    COMBAT_PROMOTION_GAP_REPORT_JSON,
    COMBAT_PROMOTION_GAP_REPORT_MD,
    COMBAT_TURN_INTENT_REPORT_JSON,
    LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR,
)


DEFAULT_REFRESH_SUMMARY = COMBAT_LINEAR_CANDIDATE_POLICY.with_name(
    f"{COMBAT_LINEAR_CANDIDATE_POLICY.stem}_refresh_summary.json"
)
DEFAULT_TURN_INTENT_REPORT = COMBAT_TURN_INTENT_REPORT_JSON
DEFAULT_ENCOUNTER_QUEUE_FILE = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR / "latest_queue.json"
DEFAULT_OUTPUT_JSON = COMBAT_PROMOTION_GAP_REPORT_JSON
DEFAULT_OUTPUT_MD = COMBAT_PROMOTION_GAP_REPORT_MD


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render the shortest promotion-gap checklist from refresh summary, "
            "turn-intent recommendations, and encounter queue."
        )
    )
    parser.add_argument(
        "--refresh-summary",
        default=str(DEFAULT_REFRESH_SUMMARY),
        help="Path to combat policy refresh summary JSON.",
    )
    parser.add_argument(
        "--turn-intent-report",
        default=str(DEFAULT_TURN_INTENT_REPORT),
        help="Path to combat turn-intent report JSON.",
    )
    parser.add_argument(
        "--encounter-queue-file",
        default=str(DEFAULT_ENCOUNTER_QUEUE_FILE),
        help="Path to live-capture encounter queue JSON.",
    )
    parser.add_argument(
        "--output-json",
        default=str(DEFAULT_OUTPUT_JSON),
        help="Output JSON report path.",
    )
    parser.add_argument(
        "--output-md",
        default=str(DEFAULT_OUTPUT_MD),
        help="Output markdown report path.",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=8,
        help="Maximum checklist items to include.",
    )
    return parser.parse_args()


def load_json_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    return payload if isinstance(payload, dict) else {}


def as_float(value: Any, *, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    return default


def as_int(value: Any, *, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    return default


def collect_queue_stats_with_gate(
    queue_payload: dict[str, Any],
    *,
    min_next_distinct_gap: float,
    min_confidence: float,
    max_equivalent_top_count: int,
    allowed_profiles: set[str] | None = None,
) -> dict[str, Any]:
    items = queue_payload.get("items", []) if isinstance(queue_payload.get("items"), list) else []
    pending = 0
    auto_ready = 0
    profiles: dict[str, int] = {}
    allowed = allowed_profiles or set()
    use_profile_filter = bool(allowed)
    for item in items:
        if not isinstance(item, dict):
            continue
        manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
        status = str(manual_label.get("status", "") or "").strip().lower()
        is_pending = status in {"", "pending", "todo"}
        if is_pending:
            pending += 1
        encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
        profile = str(
            encounter_context.get("teacher_profile_id", "")
            or encounter_context.get("state_profile_id", "")
            or "unknown"
        ).strip()
        profiles[profile] = profiles.get(profile, 0) + 1
        if use_profile_filter and profile not in allowed:
            continue
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        next_distinct_gap = as_float(recommendation.get("next_distinct_gap"), default=0.0)
        equivalent_top = max(1, as_int(recommendation.get("equivalent_top_choice_count"), default=1))
        top_conf = as_float(recommendation.get("confidence"), default=0.0)
        if (
            is_pending
            and
            next_distinct_gap >= float(min_next_distinct_gap)
            and equivalent_top <= max(1, int(max_equivalent_top_count))
            and top_conf >= float(min_confidence)
        ):
            auto_ready += 1
    sorted_profiles = sorted(profiles.items(), key=lambda row: (-row[1], row[0]))
    return {
        "items": len(items),
        "pending_items": pending,
        "auto_ready_items": auto_ready,
        "top_profiles": [{"profile": key, "count": count} for key, count in sorted_profiles[:8]],
    }


def build_checklist(
    refresh_summary: dict[str, Any],
    turn_intent_report: dict[str, Any],
    queue_stats: dict[str, Any],
    *,
    max_items: int,
) -> list[dict[str, Any]]:
    checklist: list[dict[str, Any]] = []
    promotion_gate = refresh_summary.get("promotion_gate", {}) if isinstance(refresh_summary.get("promotion_gate"), dict) else {}
    offline_eval = refresh_summary.get("offline_eval", {}) if isinstance(refresh_summary.get("offline_eval"), dict) else {}

    min_accuracy = as_float(promotion_gate.get("min_accuracy"), default=0.55)
    min_pairwise = as_float(promotion_gate.get("min_pairwise_accuracy"), default=0.65)
    min_eval_rows = as_int(promotion_gate.get("min_eval_rows"), default=128)
    live_capture_tag = str(promotion_gate.get("live_capture_tag", "live_coach") or "live_coach")
    min_live_capture_accuracy = as_float(promotion_gate.get("min_live_capture_accuracy"), default=0.0)
    min_live_capture_rows = as_int(promotion_gate.get("min_live_capture_rows"), default=0)
    live_capture_accuracy = as_float(offline_eval.get("live_capture_accuracy"), default=0.0)
    live_capture_rows = as_int(offline_eval.get("live_capture_rows"), default=0)
    accuracy = as_float(offline_eval.get("accuracy"), default=0.0)
    pairwise = as_float(offline_eval.get("pairwise_accuracy"), default=0.0)
    eval_rows = as_int(offline_eval.get("evaluated"), default=0)

    if accuracy < min_accuracy:
        checklist.append(
            {
                "priority": "p0",
                "title": "Offline Accuracy Below Promotion Floor",
                "action": "Increase policy accuracy before enabling promotion.",
                "current": round(accuracy, 6),
                "target": round(min_accuracy, 6),
                "gap": round(min_accuracy - accuracy, 6),
            }
        )
    if pairwise < min_pairwise:
        checklist.append(
            {
                "priority": "p0",
                "title": "Pairwise Accuracy Below Promotion Floor",
                "action": "Improve ranking separation on hard candidate groups.",
                "current": round(pairwise, 6),
                "target": round(min_pairwise, 6),
                "gap": round(min_pairwise - pairwise, 6),
            }
        )
    if eval_rows < min_eval_rows:
        checklist.append(
            {
                "priority": "p1",
                "title": "Eval Rows Below Promotion Floor",
                "action": "Add more valid evaluation rows.",
                "current": eval_rows,
                "target": min_eval_rows,
                "gap": int(min_eval_rows - eval_rows),
            }
        )
    if min_live_capture_rows > 0 and live_capture_rows < min_live_capture_rows:
        checklist.append(
            {
                "priority": "p1",
                "title": "Live Capture Rows Below Promotion Floor",
                "action": "Collect more live-capture rows before promotion.",
                "capture_tag": live_capture_tag,
                "current": live_capture_rows,
                "target": min_live_capture_rows,
                "gap": int(max(0, min_live_capture_rows - live_capture_rows)),
            }
        )
    if min_live_capture_accuracy > 0.0 and live_capture_accuracy < min_live_capture_accuracy:
        checklist.append(
            {
                "priority": "p1",
                "title": "Live Capture Accuracy Below Promotion Floor",
                "action": "Improve live-capture slice accuracy before promotion.",
                "capture_tag": live_capture_tag,
                "current": round(live_capture_accuracy, 6),
                "target": round(min_live_capture_accuracy, 6),
                "gap": round(max(0.0, min_live_capture_accuracy - live_capture_accuracy), 6),
                "rows": live_capture_rows,
            }
        )
    if live_capture_rows >= 30 and live_capture_accuracy < 0.20:
        checklist.append(
            {
                "priority": "p1",
                "title": "Live Capture Slice Still Weak",
                "action": "Keep focused training on live_capture slices until practical accuracy improves.",
                "capture_tag": live_capture_tag,
                "accuracy": round(live_capture_accuracy, 6),
                "rows": live_capture_rows,
                "target_accuracy": 0.2,
            }
        )

    merged_encounter_rows = as_int(refresh_summary.get("encounter_teacher_label_rows_merged"), default=0)
    if merged_encounter_rows <= 0:
        checklist.append(
            {
                "priority": "p1",
                "title": "No Encounter Labels Merged",
                "action": "Increase queue conversion into training-safe encounter labels.",
                "current": merged_encounter_rows,
                "target": 8,
                "gap": int(max(0, 8 - merged_encounter_rows)),
            }
        )

    pending_items = as_int(queue_stats.get("pending_items"), default=0)
    auto_ready_items = as_int(queue_stats.get("auto_ready_items"), default=0)
    if pending_items > 0:
        checklist.append(
            {
                "priority": "p1",
                "title": "Encounter Queue Pending Backlog",
                "action": "Convert pending queue items into labels (manual or guarded auto-label).",
                "current": pending_items,
                "target": 0,
                "gap": pending_items,
                "auto_ready_now": auto_ready_items,
            }
        )

    recommendations = (
        turn_intent_report.get("sample_collection_recommendations", [])
        if isinstance(turn_intent_report.get("sample_collection_recommendations"), list)
        else []
    )
    high_recommendations = [
        item for item in recommendations if isinstance(item, dict) and str(item.get("priority", "")).lower() == "high"
    ]
    for item in high_recommendations[:2]:
        checklist.append(
            {
                "priority": "p1",
                "title": "High-Priority Sample Collection Slice",
                "action": (
                    "Collect additional samples for this encounter-turn slice and re-run refresh."
                ),
                "encounter_signature": str(item.get("encounter_signature", "") or "unknown"),
                "focus_turn": as_int(item.get("focus_turn"), default=0),
                "target_intent": str(item.get("target_intent", "") or "unknown"),
                "suggested_additional_samples": as_int(item.get("recommended_additional_samples"), default=0),
                "worst_slice_avg_turn_reward": as_float(item.get("worst_slice_avg_turn_reward"), default=0.0),
            }
        )

    weak_tags = (
        offline_eval.get("weak_capture_tags", [])
        if isinstance(offline_eval.get("weak_capture_tags"), list)
        else []
    )
    for item in weak_tags[:2]:
        if not isinstance(item, dict):
            continue
        checklist.append(
            {
                "priority": "p2",
                "title": "Weak Capture Segment",
                "action": "Target this capture segment with focused labels or sample balancing.",
                "segment": str(item.get("key", "") or "unknown"),
                "accuracy": as_float(item.get("accuracy"), default=0.0),
                "rows": as_int(item.get("total"), default=0),
            }
        )

    priority_rank = {"p0": 0, "p1": 1, "p2": 2}
    checklist.sort(key=lambda row: (priority_rank.get(str(row.get("priority")), 9), str(row.get("title", ""))))
    return checklist[: max(1, int(max_items))]


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    snapshot = report.get("snapshot", {}) if isinstance(report.get("snapshot"), dict) else {}
    checklist = report.get("checklist", []) if isinstance(report.get("checklist"), list) else []
    lines.append("# Combat Promotion Gap Checklist")
    lines.append("")
    lines.append(f"- generated_at: {report.get('generated_at')}")
    lines.append(f"- promotion_gate_status: {snapshot.get('promotion_gate_status', 'unknown')}")
    lines.append(f"- offline_accuracy: {snapshot.get('offline_accuracy')}")
    lines.append(f"- offline_pairwise_accuracy: {snapshot.get('offline_pairwise_accuracy')}")
    lines.append(f"- eval_rows: {snapshot.get('offline_eval_rows')}")
    lines.append(f"- live_capture_tag: {snapshot.get('live_capture_tag')}")
    lines.append(f"- live_capture_accuracy: {snapshot.get('live_capture_accuracy')}")
    lines.append(f"- live_capture_rows: {snapshot.get('live_capture_rows')}")
    lines.append(f"- queue_pending_items: {snapshot.get('queue_pending_items')}")
    lines.append(f"- queue_auto_ready_items: {snapshot.get('queue_auto_ready_items')}")
    gate = snapshot.get("queue_auto_ready_gate", {}) if isinstance(snapshot.get("queue_auto_ready_gate"), dict) else {}
    lines.append(
        "- queue_auto_ready_gate: "
        f"gap>={gate.get('min_next_distinct_gap')} "
        f"conf>={gate.get('min_confidence')} "
        f"max_eq={gate.get('max_equivalent_top_count')} "
        f"profiles={','.join(gate.get('allowed_profiles', []) or ['all'])}"
    )
    lines.append("")
    lines.append("## Shortest Checklist")
    for index, item in enumerate(checklist, start=1):
        lines.append(
            f"{index}. [{item.get('priority', 'p2')}] {item.get('title')} "
            f"| action={item.get('action')}"
        )
        extras = []
        for key in (
            "gap",
            "current",
            "target",
            "auto_ready_now",
            "encounter_signature",
            "focus_turn",
            "target_intent",
            "suggested_additional_samples",
            "segment",
            "capture_tag",
            "accuracy",
            "target_accuracy",
            "rows",
        ):
            if key in item and item.get(key) not in ("", None):
                extras.append(f"{key}={item.get(key)}")
        if extras:
            lines.append(f"   {', '.join(extras)}")
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    args = parse_args()
    refresh_summary_path = Path(args.refresh_summary).resolve()
    turn_intent_report_path = Path(args.turn_intent_report).resolve()
    encounter_queue_path = Path(args.encounter_queue_file).resolve()
    output_json_path = Path(args.output_json).resolve()
    output_md_path = Path(args.output_md).resolve()

    refresh_summary = load_json_dict(refresh_summary_path)
    turn_intent_report = load_json_dict(turn_intent_report_path)
    queue_payload = load_json_dict(encounter_queue_path)
    pending_min_gap = as_float(
        refresh_summary.get("encounter_pending_auto_label_min_next_distinct_gap"),
        default=6.0,
    )
    pending_min_confidence = as_float(
        refresh_summary.get("encounter_pending_auto_label_min_confidence"),
        default=0.35,
    )
    pending_max_equivalent_top = max(
        1,
        as_int(refresh_summary.get("encounter_pending_auto_label_max_equivalent_top_count"), default=1),
    )
    pending_allowed_profiles_raw = (
        refresh_summary.get("encounter_pending_auto_label_allowed_profiles", [])
        if isinstance(refresh_summary.get("encounter_pending_auto_label_allowed_profiles"), list)
        else []
    )
    pending_allowed_profiles = {
        str(item).strip()
        for item in pending_allowed_profiles_raw
        if str(item).strip()
    }
    queue_stats = collect_queue_stats_with_gate(
        queue_payload,
        min_next_distinct_gap=pending_min_gap,
        min_confidence=pending_min_confidence,
        max_equivalent_top_count=pending_max_equivalent_top,
        allowed_profiles=pending_allowed_profiles,
    )

    checklist = build_checklist(
        refresh_summary,
        turn_intent_report,
        queue_stats,
        max_items=max(1, int(args.max_items)),
    )

    promotion_gate = refresh_summary.get("promotion_gate", {}) if isinstance(refresh_summary.get("promotion_gate"), dict) else {}
    offline_eval = refresh_summary.get("offline_eval", {}) if isinstance(refresh_summary.get("offline_eval"), dict) else {}
    live_capture_tag = str(promotion_gate.get("live_capture_tag", "live_coach") or "live_coach")
    snapshot = {
        "promotion_gate_status": str(promotion_gate.get("status", "unknown") or "unknown"),
        "offline_accuracy": round(as_float(offline_eval.get("accuracy"), default=0.0), 6),
        "offline_pairwise_accuracy": round(as_float(offline_eval.get("pairwise_accuracy"), default=0.0), 6),
        "offline_eval_rows": as_int(offline_eval.get("evaluated"), default=0),
        "live_capture_tag": live_capture_tag,
        "live_capture_accuracy": round(as_float(offline_eval.get("live_capture_accuracy"), default=0.0), 6),
        "live_capture_rows": as_int(offline_eval.get("live_capture_rows"), default=0),
        "queue_items": as_int(queue_stats.get("items"), default=0),
        "queue_pending_items": as_int(queue_stats.get("pending_items"), default=0),
        "queue_auto_ready_items": as_int(queue_stats.get("auto_ready_items"), default=0),
        "queue_auto_ready_gate": {
            "min_next_distinct_gap": float(pending_min_gap),
            "min_confidence": float(pending_min_confidence),
            "max_equivalent_top_count": int(pending_max_equivalent_top),
            "allowed_profiles": sorted(pending_allowed_profiles),
        },
        "top_queue_profiles": queue_stats.get("top_profiles", []),
    }
    report = {
        "schema_version": "combat_promotion_gap_report_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_paths": {
            "refresh_summary": str(refresh_summary_path),
            "turn_intent_report": str(turn_intent_report_path),
            "encounter_queue_file": str(encounter_queue_path),
        },
        "snapshot": snapshot,
        "checklist": checklist,
    }

    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_md_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    output_md_path.write_text(render_markdown(report), encoding="utf-8")

    print(f"refresh_summary={refresh_summary_path}")
    print(f"turn_intent_report={turn_intent_report_path}")
    print(f"encounter_queue_file={encounter_queue_path}")
    print(f"promotion_gate_status={snapshot['promotion_gate_status']}")
    print(f"offline_accuracy={snapshot['offline_accuracy']}")
    print(f"offline_pairwise_accuracy={snapshot['offline_pairwise_accuracy']}")
    print(f"offline_eval_rows={snapshot['offline_eval_rows']}")
    print(f"queue_pending_items={snapshot['queue_pending_items']}")
    print(f"checklist_items={len(checklist)}")
    print(f"report_json={output_json_path}")
    print(f"report_md={output_md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
