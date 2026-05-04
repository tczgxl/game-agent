from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
CURRENT_DIR = Path(__file__).resolve().parent

if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

from runtime_layout import LIVE_COACH_LABEL_QUEUE_DIR, LIVE_COACH_SESSION_DIR
from live_combat_coach import build_scene_key, compare_recommendation_to_inference  # noqa: E402


APPROVED_STATUSES = {"approved", "labeled", "done", "confirmed", "ready"}
DEFAULT_SESSION_DIR = LIVE_COACH_SESSION_DIR
DEFAULT_OUTPUT_DIR = LIVE_COACH_LABEL_QUEUE_DIR


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def compact_text(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a prioritized manual-label queue from STS2 live coach session logs."
    )
    parser.add_argument(
        "--session-file",
        action="append",
        default=[],
        help="Exact session JSON to include. Can be repeated. Default uses the latest session file.",
    )
    parser.add_argument(
        "--all-sessions",
        action="store_true",
        help="Use all session logs under the adapter runtime live_coach_sessions directory instead of only the latest.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Directory containing live coach auto-captures.",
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
        help="Maximum number of prioritized queue items to write.",
    )
    parser.add_argument(
        "--include-matches",
        action="store_true",
        help="Also include matched-top1 scenes in the queue at lower priority.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def normalize_path_key(path: str) -> str:
    text = str(path or "").strip()
    if not text:
        return ""
    try:
        return str(Path(text).resolve()).lower()
    except Exception:
        return text.replace("/", "\\").lower()


def manual_label_status_allows_export(status: Any) -> bool:
    normalized = str(status or "").strip().lower()
    return normalized in APPROVED_STATUSES


def manual_label_has_work(manual_label: dict[str, Any]) -> bool:
    if not isinstance(manual_label, dict):
        return False
    if manual_label_status_allows_export(manual_label.get("status")):
        return True
    if manual_label.get("use_for_training") is False:
        return True
    if isinstance(manual_label.get("approved_rank"), int):
        return True
    if any(
        str(manual_label.get(key, "")).strip()
        for key in (
            "chosen_action_name",
            "chosen_card_name",
            "chosen_target_name",
            "candidate_id",
            "reviewer",
            "notes",
        )
    ):
        return True
    if isinstance(manual_label.get("chosen_card_index"), int):
        return True
    if isinstance(manual_label.get("chosen_target_index"), int):
        return True
    confirmed_tags = list(manual_label.get("confirmed_tags", []) or [])
    return any(str(tag).strip() for tag in confirmed_tags)


def label_stub_has_work(label_stub: dict[str, Any]) -> bool:
    if not isinstance(label_stub, dict):
        return False
    if isinstance(label_stub.get("approved_rank"), int):
        return True
    if any(
        str(label_stub.get(key, "")).strip()
        for key in (
            "final_action_name",
            "final_card_name",
            "final_target_name",
            "reviewer",
            "note",
        )
    ):
        return True
    if isinstance(label_stub.get("final_card_index"), int):
        return True
    if isinstance(label_stub.get("final_target_index"), int):
        return True
    confirmed_tags = list(label_stub.get("confirmed_tags", []) or [])
    return any(str(tag).strip() for tag in confirmed_tags)


def item_has_label_work(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    label_stub = item.get("label_stub", {}) if isinstance(item.get("label_stub"), dict) else {}
    return manual_label_has_work(manual_label) or label_stub_has_work(label_stub)


def load_existing_queue_items(output_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    queue_path = output_dir / "latest_queue.json"
    warnings: list[str] = []
    if not queue_path.exists():
        return [], warnings
    try:
        payload = load_json(queue_path)
    except Exception as exc:
        warnings.append(f"Failed to load existing queue {queue_path}: {exc}")
        return [], warnings

    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        items = payload.get("items", [])
    elif isinstance(payload, list):
        items = payload
    else:
        warnings.append(f"Unsupported existing queue format: {queue_path}")
        return [], warnings

    existing_items = [copy.deepcopy(item) for item in items if isinstance(item, dict)]
    return existing_items, warnings


def build_existing_item_indexes(
    existing_items: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_queue_id: dict[str, dict[str, Any]] = {}
    by_capture_path: dict[str, dict[str, Any]] = {}
    by_scene_key: dict[str, dict[str, Any]] = {}
    for item in existing_items:
        queue_id = str(item.get("queue_id", "")).strip()
        if queue_id:
            by_queue_id[queue_id] = item
        capture_path = normalize_path_key(str(item.get("capture_file", item.get("capture_path", "")) or ""))
        if capture_path:
            by_capture_path[capture_path] = item
        scene_key = str(item.get("scene_key", "")).strip()
        if scene_key:
            by_scene_key[scene_key] = item
    return by_queue_id, by_capture_path, by_scene_key


def find_existing_item_match(
    item: dict[str, Any],
    by_queue_id: dict[str, dict[str, Any]],
    by_capture_path: dict[str, dict[str, Any]],
    by_scene_key: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    queue_id = str(item.get("queue_id", "")).strip()
    if queue_id and queue_id in by_queue_id:
        return by_queue_id[queue_id]

    capture_path = normalize_path_key(str(item.get("capture_file", item.get("capture_path", "")) or ""))
    if capture_path and capture_path in by_capture_path:
        return by_capture_path[capture_path]

    scene_key = str(item.get("scene_key", "")).strip()
    if scene_key and scene_key in by_scene_key:
        return by_scene_key[scene_key]
    return None


def merge_label_state(
    queue_items: list[dict[str, Any]],
    existing_items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    stats: Counter[str] = Counter()
    if not existing_items:
        return queue_items, stats

    by_queue_id, by_capture_path, by_scene_key = build_existing_item_indexes(existing_items)
    merged_items: list[dict[str, Any]] = []

    for item in queue_items:
        existing_item = find_existing_item_match(item, by_queue_id, by_capture_path, by_scene_key)
        if not isinstance(existing_item, dict):
            merged_items.append(item)
            continue

        merged_item = copy.deepcopy(item)
        manual_label = existing_item.get("manual_label", {}) if isinstance(existing_item.get("manual_label"), dict) else {}
        label_stub = existing_item.get("label_stub", {}) if isinstance(existing_item.get("label_stub"), dict) else {}
        if manual_label:
            merged_item["manual_label"] = {
                **dict(merged_item.get("manual_label", {}) or {}),
                **copy.deepcopy(manual_label),
            }
            if manual_label_has_work(manual_label):
                stats["merged_manual_label_items"] += 1
        if label_stub:
            merged_item["label_stub"] = {
                **dict(merged_item.get("label_stub", {}) or {}),
                **copy.deepcopy(label_stub),
            }
            if label_stub_has_work(label_stub):
                stats["merged_label_stub_items"] += 1
        merged_items.append(merged_item)

    return merged_items, stats


def preserve_existing_labeled_items(
    queue_items: list[dict[str, Any]],
    existing_items: list[dict[str, Any]],
    max_items: int,
) -> tuple[list[dict[str, Any]], Counter[str]]:
    stats: Counter[str] = Counter()
    written_items = list(queue_items[: max(1, int(max_items))])
    if not existing_items:
        return written_items, stats

    written_queue_ids = {
        str(item.get("queue_id", "")).strip()
        for item in written_items
        if str(item.get("queue_id", "")).strip()
    }
    written_capture_paths = {
        normalize_path_key(str(item.get("capture_file", item.get("capture_path", "")) or ""))
        for item in written_items
        if str(item.get("capture_file", item.get("capture_path", "")) or "").strip()
    }

    for existing_item in existing_items:
        if not item_has_label_work(existing_item):
            continue

        queue_id = str(existing_item.get("queue_id", "")).strip()
        capture_path = normalize_path_key(str(existing_item.get("capture_file", existing_item.get("capture_path", "")) or ""))
        if queue_id and queue_id in written_queue_ids:
            continue
        if capture_path and capture_path in written_capture_paths:
            continue

        preserved_item = copy.deepcopy(existing_item)
        written_items.append(preserved_item)
        if queue_id:
            written_queue_ids.add(queue_id)
        if capture_path:
            written_capture_paths.add(capture_path)

        if manual_label_has_work(
            preserved_item.get("manual_label", {}) if isinstance(preserved_item.get("manual_label"), dict) else {}
        ):
            stats["preserved_manual_label_items"] += 1
        elif label_stub_has_work(
            preserved_item.get("label_stub", {}) if isinstance(preserved_item.get("label_stub"), dict) else {}
        ):
            stats["preserved_label_stub_items"] += 1

    return written_items, stats


def choose_session_files(args: argparse.Namespace) -> list[Path]:
    if args.session_file:
        return [Path(item).resolve() for item in args.session_file if str(item).strip()]

    session_dir = DEFAULT_SESSION_DIR.resolve()
    files = sorted(session_dir.glob("*.json"), key=lambda item: item.stat().st_mtime)
    if not files:
        raise FileNotFoundError(f"No session logs found under {session_dir}")
    if args.all_sessions:
        return files
    return [files[-1]]


def build_capture_index(capture_dir: Path) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    warnings: list[str] = []
    if not capture_dir.exists():
        warnings.append(f"Capture dir does not exist: {capture_dir}")
        return index, warnings

    for path in sorted(capture_dir.rglob("*.json"), key=lambda item: item.stat().st_mtime):
        try:
            payload = load_json(path)
        except Exception as exc:
            warnings.append(f"Failed to load capture {path}: {exc}")
            continue
        if not isinstance(payload, dict):
            continue
        state = payload.get("state")
        if not isinstance(state, dict):
            continue
        scene_key = build_scene_key(state)
        index[scene_key].append(
            {
                "path": str(path.resolve()),
                "captured_at": payload.get("captured_at"),
                "tags": list(payload.get("tags", []) or []),
                "combat_summary": dict(payload.get("combat_summary", {}) or {}),
            }
        )
    return index, warnings


def build_category(item: dict[str, Any], comparison: dict[str, Any], recommendation: dict[str, Any], inference: dict[str, Any]) -> str:
    if not comparison.get("available"):
        return "unresolved"
    if not inference.get("action_name"):
        return "unknown_inference"
    if comparison.get("matches_top_choice") is False:
        if comparison.get("matches_top3"):
            return "top3_override"
        return "off_policy_override"
    tags = set(str(tag) for tag in list(recommendation.get("decision_tags", []) or []))
    if {"exhaust_setup", "loop_setup", "engine_setup"} & tags:
        return "engine_match"
    return "matched_top1"


def build_priority(item: dict[str, Any], category: str, comparison: dict[str, Any], recommendation: dict[str, Any], inference: dict[str, Any]) -> tuple[float, list[str]]:
    reasons: list[str] = []
    priority = 0.0
    rec_conf = float(recommendation.get("confidence", 0.0) or 0.0)
    inf_conf = float(inference.get("confidence", 0.0) or 0.0)
    top_choices = list(recommendation.get("top_choices", []) or [])
    rec_tags = set(str(tag) for tag in list(recommendation.get("decision_tags", []) or []))
    inf_tags = set(str(tag) for tag in list(inference.get("decision_tags", []) or []))

    if category == "off_policy_override":
        priority += 100.0
        reasons.append("inferred action diverged from top-1 and top-3")
    elif category == "top3_override":
        priority += 88.0
        rank = comparison.get("actual_rank_in_top_choices")
        reasons.append(f"inferred action diverged from top-1 but matched ranked choice #{rank}")
    elif category == "unknown_inference":
        priority += 82.0
        reasons.append("state transition could not be resolved into a concrete action")
    elif category == "engine_match":
        priority += 70.0
        reasons.append("engine/setup style scene matched top-1")
    else:
        priority += 50.0
        reasons.append("matched top-1")

    priority += rec_conf * 10.0
    priority += inf_conf * 6.0

    if {"exhaust_setup", "loop_setup", "engine_setup"} & (rec_tags | inf_tags):
        priority += 8.0
        reasons.append("contains engine/exhaust/loop setup signal")
    if "power_setup" in (rec_tags | inf_tags):
        priority += 4.0
        reasons.append("contains power setup signal")
    if "survive_block" in (rec_tags | inf_tags):
        priority += 2.0
        reasons.append("contains survival/block tradeoff")

    if len(top_choices) >= 2:
        first = top_choices[0]
        second = top_choices[1]
        gap = second.get("score_gap_vs_best")
        if isinstance(gap, (int, float)) and float(gap) <= 1.5:
            priority += 5.0
            reasons.append("top-1 and top-2 are close")
        rel_conf = first.get("rank_confidence")
        if isinstance(rel_conf, (int, float)) and float(rel_conf) < 0.75:
            priority += 4.0
            reasons.append("top-1 relative confidence is low")

    return round(priority, 2), reasons


def build_queue_item(
    *,
    session_path: Path,
    transition: dict[str, Any],
    comparison: dict[str, Any],
    capture_index: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    before = transition.get("before", {}) if isinstance(transition.get("before"), dict) else {}
    after = transition.get("after", {}) if isinstance(transition.get("after"), dict) else {}
    recommendation = before.get("coach_recommendation", {}) if isinstance(before.get("coach_recommendation"), dict) else {}
    inference = transition.get("inferred_user_action", {}) if isinstance(transition.get("inferred_user_action"), dict) else {}
    if not before:
        return None

    scene_key = str(before.get("scene_key", "")).strip()
    captures = list(capture_index.get(scene_key, []) or [])
    category = build_category(transition, comparison, recommendation, inference)
    priority, priority_reasons = build_priority(transition, category, comparison, recommendation, inference)

    encounter = (before.get("combat_summary") or {}).get("encounter_signature")
    turn = (before.get("combat_summary") or {}).get("turn")
    queue_id = f"{session_path.stem}__t{transition.get('transition_index', 'x')}"

    return {
        "queue_id": queue_id,
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": category,
        "session_file": str(session_path.resolve()),
        "transition_index": transition.get("transition_index"),
        "detected_at": transition.get("detected_at"),
        "scene_key": scene_key,
        "screen": before.get("screen"),
        "turn": turn,
        "encounter_signature": encounter,
        "capture_file": captures[-1]["path"] if captures else "",
        "capture_path": captures[-1]["path"] if captures else "",
        "capture_tags": list(captures[-1].get("tags", []) or []) if captures else [],
        "recommendation": {
            "action": recommendation.get("action_name"),
            "action_name": recommendation.get("action_name"),
            "card": recommendation.get("card_name"),
            "card_name": recommendation.get("card_name"),
            "target": recommendation.get("target_name"),
            "target_name": recommendation.get("target_name"),
            "confidence": recommendation.get("confidence"),
            "reason": recommendation.get("reason"),
            "decision_tags": list(recommendation.get("decision_tags", []) or []),
            "top_choices": list(recommendation.get("top_choices", []) or []),
        },
        "inferred_action": {
            "action": inference.get("action_name"),
            "card": inference.get("card_name"),
            "target": inference.get("target_name"),
            "confidence": inference.get("confidence"),
            "decision_tags": list(inference.get("decision_tags", []) or []),
            "evidence": list(inference.get("evidence", []) or []),
        },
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
        "after_scene": {
            "screen": after.get("screen"),
            "turn": (after.get("combat_summary") or {}).get("turn"),
        },
    }


def collect_queue_items(
    session_files: list[Path],
    capture_index: dict[str, list[dict[str, Any]]],
    *,
    include_matches: bool,
) -> tuple[list[dict[str, Any]], Counter[str], list[str]]:
    items: list[dict[str, Any]] = []
    category_counts: Counter[str] = Counter()
    warnings: list[str] = []

    for session_path in session_files:
        try:
            payload = load_json(session_path)
        except Exception as exc:
            warnings.append(f"Failed to load session {session_path}: {exc}")
            continue
        if not isinstance(payload, dict):
            continue
        for transition in list(payload.get("transitions", []) or []):
            if not isinstance(transition, dict):
                continue
            before = transition.get("before", {}) if isinstance(transition.get("before"), dict) else {}
            recommendation = before.get("coach_recommendation", {}) if isinstance(before.get("coach_recommendation"), dict) else {}
            inference = transition.get("inferred_user_action", {}) if isinstance(transition.get("inferred_user_action"), dict) else {}
            comparison = transition.get("top_recommendation_comparison", {}) if isinstance(transition.get("top_recommendation_comparison"), dict) else {}
            if not comparison and recommendation and inference:
                comparison = compare_recommendation_to_inference(recommendation, inference)
            queue_item = build_queue_item(
                session_path=session_path,
                transition=transition,
                comparison=comparison,
                capture_index=capture_index,
            )
            if not isinstance(queue_item, dict):
                continue
            if not include_matches and queue_item["category"] == "matched_top1":
                continue
            category_counts[queue_item["category"]] += 1
            items.append(queue_item)

    items.sort(key=lambda item: (float(item.get("priority", 0.0) or 0.0), str(item.get("detected_at", ""))), reverse=True)
    return items, category_counts, warnings


def write_outputs(output_dir: Path, queue_items: list[dict[str, Any]], summary: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_queue.json"
    md_path = output_dir / "latest_queue.md"
    payload = {
        "summary": summary,
        "items": queue_items,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Live Coach Label Queue",
        "",
        f"- session_count: {summary.get('session_count', 0)}",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- capture_matches: {summary.get('capture_matches', 0)}",
        f"- missing_capture_matches: {summary.get('missing_capture_matches', 0)}",
        "",
        "## Written Categories",
        "",
    ]
    for category, count in list(summary.get("written_category_counts", {}).items()):
        lines.append(f"- {category}: {count}")

    total_category_counts = dict(summary.get("total_category_counts", {}) or {})
    if total_category_counts:
        lines.extend(["", "## Total Categories Before Truncation", ""])
        for category, count in total_category_counts.items():
            lines.append(f"- {category}: {count}")

    merged_existing_labels = dict(summary.get("merged_existing_labels", {}) or {})
    if merged_existing_labels:
        lines.extend(["", "## Merged Existing Labels", ""])
        for label_type, count in merged_existing_labels.items():
            lines.append(f"- {label_type}: {count}")

    preserved_existing_labels = dict(summary.get("preserved_existing_labels", {}) or {})
    if preserved_existing_labels:
        lines.extend(["", "## Preserved Existing Labels", ""])
        for label_type, count in preserved_existing_labels.items():
            lines.append(f"- {label_type}: {count}")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        inferred = item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}
        comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] {item.get('category')} "
            f"turn={item.get('turn', '?')} "
            f"top1={recommendation.get('action')}:{recommendation.get('card')} "
            f"actual={inferred.get('action')}:{inferred.get('card')} "
            f"rank={comparison.get('actual_rank_in_top_choices')} "
            f"capture={item.get('capture_path', '')}"
        )
        reason = compact_text(recommendation.get("reason", ""), 180)
        if reason:
            lines.append(f"  reason: {reason}")
        top_choices = list(recommendation.get("top_choices", []) or [])
        for choice in top_choices[:3]:
            if not isinstance(choice, dict):
                continue
            lines.append(
                f"  top#{choice.get('rank')} {choice.get('action_name')}:{choice.get('card_name', choice.get('label'))} "
                f"score={choice.get('score')} rel_conf={choice.get('rank_confidence')}"
            )

    md_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return json_path, md_path


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    session_files = choose_session_files(args)
    capture_dir = Path(args.capture_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    existing_items, existing_warnings = load_existing_queue_items(output_dir)

    capture_index, capture_warnings = build_capture_index(capture_dir)
    queue_items, category_counts, item_warnings = collect_queue_items(
        session_files,
        capture_index,
        include_matches=bool(args.include_matches),
    )
    queue_items, merge_stats = merge_label_state(queue_items, existing_items)
    queue_items, preserve_stats = preserve_existing_labeled_items(queue_items, existing_items, int(args.max_items))
    written_category_counts: Counter[str] = Counter(
        str(item.get("category", "unknown")) for item in queue_items
    )

    capture_matches = sum(1 for item in queue_items if str(item.get("capture_path", "")).strip())
    summary = {
        "session_count": len(session_files),
        "item_count": len(queue_items),
        "capture_matches": capture_matches,
        "missing_capture_matches": len(queue_items) - capture_matches,
        "written_category_counts": dict(written_category_counts),
        "total_category_counts": dict(category_counts),
        "merged_existing_labels": dict(merge_stats),
        "preserved_existing_labels": dict(preserve_stats),
    }
    json_path, md_path = write_outputs(output_dir, queue_items, summary)

    print(f"Sessions: {len(session_files)}")
    for session_file in session_files:
        print(f"  - {session_file}")
    print(f"Queue items: {len(queue_items)}")
    for category, count in written_category_counts.most_common():
        print(f"  - {category}: {count}")
    for label_type, count in merge_stats.items():
        print(f"  - merged {label_type}: {count}")
    for label_type, count in preserve_stats.items():
        print(f"  - preserved {label_type}: {count}")
    print(f"Capture matches: {capture_matches}/{len(queue_items)}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")

    warnings = existing_warnings + capture_warnings + item_warnings
    if warnings:
        print("Warnings:")
        for warning in warnings[:20]:
            print(f"  - {warning}")
        if len(warnings) > 20:
            print(f"  - ... {len(warnings) - 20} more warnings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
