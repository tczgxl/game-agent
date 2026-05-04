from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import COMBAT_ENCOUNTER_LABELS, COMBAT_TRANSITION_DATASET, LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR


DEFAULT_QUEUE_FILE = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR / "latest_queue.json"
DEFAULT_OUTPUT = COMBAT_ENCOUNTER_LABELS
DEFAULT_TRANSITION_DATASET = COMBAT_TRANSITION_DATASET


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export approved live-capture encounter queue items into combat_teacher_label_v1 JSONL."
    )
    parser.add_argument(
        "--queue-file",
        default=str(DEFAULT_QUEUE_FILE),
        help="Live-capture encounter queue JSON file to read.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Output JSONL path for approved encounter teacher labels.",
    )
    parser.add_argument(
        "--transition-dataset",
        default=str(DEFAULT_TRANSITION_DATASET),
        help="Optional combat transition dataset used to attach encounter_progress / encounter_outcome by scene key.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of approved items to export.",
    )
    parser.add_argument(
        "--allow-pending-auto-labels",
        action="store_true",
        help=(
            "Also allow pending queue items to auto-export when top-1 is clearly separated "
            "from other distinct choices."
        ),
    )
    parser.add_argument(
        "--pending-min-next-distinct-gap",
        type=float,
        default=6.0,
        help="Minimum top-1 vs next-distinct score gap required for pending auto-export.",
    )
    parser.add_argument(
        "--pending-min-confidence",
        type=float,
        default=0.35,
        help="Minimum recommendation confidence required for pending auto-export.",
    )
    parser.add_argument(
        "--pending-max-equivalent-top-count",
        type=int,
        default=1,
        help="Maximum allowed equivalent top-1 candidate count for pending auto-export.",
    )
    parser.add_argument(
        "--pending-allowed-profile",
        action="append",
        default=[],
        help=(
            "Optional encounter profile id whitelist for pending auto-export. "
            "Can be repeated. Empty means no profile restriction."
        ),
    )
    parser.add_argument(
        "--auto-update-queue-label-state",
        action="store_true",
        help=(
            "When a pending row is auto-exported, also write its queue manual_label "
            "status back to the queue file so it no longer counts as pending."
        ),
    )
    parser.add_argument(
        "--auto-label-status",
        default="auto_labeled",
        help="manual_label.status value used by --auto-update-queue-label-state.",
    )
    parser.add_argument(
        "--auto-label-reviewer",
        default="refresh_auto_pending_gate",
        help="manual_label.reviewer stamp used by --auto-update-queue-label-state.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")
    temp_path.replace(path)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def build_transition_outcome_lookup(path: Path) -> dict[str, dict[str, Any]]:
    resolved = path.resolve()
    if not resolved.exists() or resolved.suffix.lower() != ".jsonl":
        return {}

    lookup: dict[str, dict[str, Any]] = {}
    for row in load_jsonl(resolved):
        state_identity = row.get("state_identity", {}) if isinstance(row.get("state_identity"), dict) else {}
        previous_identity = state_identity.get("previous", {}) if isinstance(state_identity.get("previous"), dict) else {}
        scene_key = str(previous_identity.get("scene_key", "") or "").strip()
        if not scene_key:
            continue

        encounter_progress = row.get("encounter_progress", {}) if isinstance(row.get("encounter_progress"), dict) else {}
        encounter_outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
        if not encounter_progress and not encounter_outcome:
            continue

        existing = lookup.get(scene_key, {})
        existing_outcome = existing.get("encounter_outcome", {}) if isinstance(existing.get("encounter_outcome"), dict) else {}
        prefer_new = bool(encounter_outcome.get("complete")) and not bool(existing_outcome.get("complete"))
        if scene_key not in lookup or prefer_new:
            lookup[scene_key] = {
                "encounter_progress": dict(encounter_progress),
                "encounter_outcome": dict(encounter_outcome),
            }
    return lookup


def approved_status(status: Any) -> bool:
    return str(status or "").strip().lower() in {
        "approved",
        "labeled",
        "done",
        "confirmed",
        "ready",
        "auto_labeled",
    }


def resolve_confidence(*values: Any) -> Any:
    for value in values:
        if isinstance(value, (int, float)):
            return value
    return None


def safe_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def extract_payload_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return [item for item in payload.get("items", []) if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    raise ValueError("Queue file must contain a JSON object with 'items' or a JSON array.")


def find_approved_choice(
    item: dict[str, Any],
    *,
    allow_pending_auto_labels: bool,
    pending_min_next_distinct_gap: float,
    pending_min_confidence: float,
    pending_max_equivalent_top_count: int,
    pending_allowed_profiles: set[str],
) -> dict[str, Any] | None:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    if manual_label.get("use_for_training") is False:
        return None

    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    recommendation_confidence = recommendation.get("confidence")
    manual_confidence = manual_label.get("confidence")
    if approved_status(manual_label.get("status")):
        action_name = str(manual_label.get("chosen_action_name", "")).strip()
        if action_name:
            return {
                "action_name": action_name,
                "candidate_id": manual_label.get("candidate_id"),
                "card_name": manual_label.get("chosen_card_name"),
                "card_index": manual_label.get("chosen_card_index"),
                "target_name": manual_label.get("chosen_target_name"),
                "target_index": manual_label.get("chosen_target_index"),
                "confidence": resolve_confidence(manual_confidence, recommendation_confidence),
                "_label_source": "manual_approved",
            }

        approved_rank = manual_label.get("approved_rank")
        if isinstance(approved_rank, int):
            for choice in list(recommendation.get("top_choices", []) or []):
                if isinstance(choice, dict) and int(choice.get("rank", -1) or -1) == approved_rank:
                    return {
                        "action_name": choice.get("action_name"),
                        "candidate_id": choice.get("candidate_id"),
                        "card_name": choice.get("card_name"),
                        "card_index": choice.get("card_index"),
                        "target_name": choice.get("target_name"),
                        "target_index": choice.get("target_index"),
                        "confidence": resolve_confidence(
                            choice.get("rank_confidence"),
                            manual_confidence,
                            recommendation_confidence,
                        ),
                        "_label_source": "manual_approved",
                    }
            if approved_rank == 1:
                return {
                    "action_name": recommendation.get("action_name", recommendation.get("action")),
                    "candidate_id": recommendation.get("candidate_id"),
                    "card_name": recommendation.get("card_name", recommendation.get("card")),
                    "card_index": recommendation.get("card_index"),
                    "target_name": recommendation.get("target_name", recommendation.get("target")),
                    "target_index": recommendation.get("target_index"),
                    "confidence": resolve_confidence(manual_confidence, recommendation_confidence),
                    "_label_source": "manual_approved",
                }

    if not allow_pending_auto_labels:
        return None

    status_text = str(manual_label.get("status", "") or "").strip().lower()
    if status_text not in {"", "pending", "todo"}:
        return None

    encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
    profile_id = str(
        encounter_context.get("teacher_profile_id", "")
        or encounter_context.get("state_profile_id", "")
        or ""
    ).strip()
    if pending_allowed_profiles and profile_id not in pending_allowed_profiles:
        return None

    next_distinct_gap = safe_float(recommendation.get("next_distinct_gap"))
    if next_distinct_gap is None:
        # Some queues (for example teacher-repair) do not emit an explicit next-distinct gap.
        # When caller sets a non-positive threshold, treat missing gap as 0.0 and gate by confidence/top-count only.
        if float(pending_min_next_distinct_gap) > 0.0:
            return None
        next_distinct_gap = 0.0
    elif next_distinct_gap < float(pending_min_next_distinct_gap):
        return None
    equivalent_top_count = int(recommendation.get("equivalent_top_choice_count", 1) or 1)
    if equivalent_top_count > max(1, int(pending_max_equivalent_top_count)):
        return None

    top_choices = recommendation.get("top_choices", []) if isinstance(recommendation.get("top_choices"), list) else []
    top1 = top_choices[0] if top_choices and isinstance(top_choices[0], dict) else {}
    top1_confidence = resolve_confidence(
        top1.get("rank_confidence"),
        recommendation_confidence,
    )
    if isinstance(top1_confidence, (int, float)) and float(top1_confidence) < float(pending_min_confidence):
        return None
    action_name = str(top1.get("action_name", recommendation.get("action_name", recommendation.get("action", ""))) or "").strip()
    if not action_name:
        return None
    return {
        "action_name": action_name,
        "candidate_id": top1.get("candidate_id", recommendation.get("candidate_id")),
        "card_name": top1.get("card_name", recommendation.get("card_name", recommendation.get("card"))),
        "card_index": top1.get("card_index", recommendation.get("card_index")),
        "target_name": top1.get("target_name", recommendation.get("target_name", recommendation.get("target"))),
        "target_index": top1.get("target_index", recommendation.get("target_index")),
        "confidence": top1_confidence,
        "_label_source": "auto_pending_top1",
        "_auto_gate": {
            "profile_id": profile_id,
            "next_distinct_gap": next_distinct_gap,
            "top1_confidence": top1_confidence,
            "equivalent_top_choice_count": equivalent_top_count,
            "pending_min_next_distinct_gap": float(pending_min_next_distinct_gap),
            "pending_min_confidence": float(pending_min_confidence),
            "pending_max_equivalent_top_count": int(pending_max_equivalent_top_count),
        },
    }

    return None


def teacher_choice_matches(action: dict[str, Any], best_action: dict[str, Any]) -> bool:
    expected_action = str(action.get("action_name", "") or "").strip()
    actual_action = str(best_action.get("action_name", "") or "").strip()
    if not expected_action or expected_action != actual_action:
        return False

    expected_candidate_id = str(action.get("candidate_id", "") or "").strip()
    actual_candidate_id = str(best_action.get("candidate_id", "") or "").strip()
    if expected_candidate_id and actual_candidate_id:
        return expected_candidate_id == actual_candidate_id

    expected_card_index = action.get("card_index")
    actual_card_index = best_action.get("card_index")
    if isinstance(expected_card_index, int) and isinstance(actual_card_index, int):
        if expected_card_index != actual_card_index:
            return False

    expected_target_index = action.get("target_index")
    actual_target_index = best_action.get("target_index")
    if isinstance(expected_target_index, int) and isinstance(actual_target_index, int):
        if expected_target_index != actual_target_index:
            return False

    return True


def build_state_identity(item: dict[str, Any], state: dict[str, Any], benchmark_case: dict[str, Any]) -> dict[str, Any]:
    if isinstance(benchmark_case.get("identity"), dict):
        return dict(benchmark_case.get("identity", {}) or {})

    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    encounter_signature = str(item.get("encounter_signature", "") or "").strip() or "unknown_encounter"
    scene_key = str(item.get("scene_key", "") or "").strip() or str(item.get("queue_id", "") or "").strip()
    return {
        "screen": "COMBAT",
        "scene_key": scene_key,
        "state_id": scene_key,
        "turn": state.get("turn"),
        "character_id": run.get("character_id"),
        "player_hp": run.get("current_hp", player.get("current_hp")),
        "player_block": player.get("block"),
        "player_energy": player.get("energy"),
        "enemy_count": len([enemy for enemy in enemies if isinstance(enemy, dict)]),
        "encounter_signature": encounter_signature,
    }


def build_row(
    item: dict[str, Any],
    *,
    queue_path: Path,
    capture_payload: dict[str, Any],
    benchmark_case: dict[str, Any],
    approved: dict[str, Any],
    teacher: dict[str, Any],
    transition_match: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = capture_payload.get("state", {}) if isinstance(capture_payload.get("state"), dict) else {}
    teacher_best = dict(teacher.get("best_action", {}) or {})
    public_state = dict((teacher.get("public_state", {}) or {}).get("public_state", {}) or {})
    encounter_profile = dict(teacher.get("encounter_profile", {}) or {})
    benchmark_tag = str(benchmark_case.get("benchmark_tag", "") or "").strip() or "encounter_live_capture"
    benchmark_file = str(item.get("benchmark_file", "") or "").strip()
    review_focus = (
        str((((item.get("encounter_context") or {}) if isinstance(item.get("encounter_context"), dict) else {}).get("review_focus", "")) or "")
        .strip()
    )
    transition_match = transition_match if isinstance(transition_match, dict) else {}
    encounter_progress = (
        transition_match.get("encounter_progress", {})
        if isinstance(transition_match.get("encounter_progress"), dict)
        else {}
    )
    encounter_outcome = (
        transition_match.get("encounter_outcome", {})
        if isinstance(transition_match.get("encounter_outcome"), dict)
        else {}
    )
    expected_action = {
        "action_name": approved.get("action_name"),
        "candidate_id": approved.get("candidate_id"),
        "card_name": approved.get("card_name"),
        "card_index": approved.get("card_index"),
        "target_name": approved.get("target_name"),
        "target_index": approved.get("target_index"),
        "confidence": resolve_confidence(
            approved.get("confidence"),
            ((item.get("recommendation", {}) or {}).get("confidence")) if isinstance(item.get("recommendation"), dict) else None,
            ((benchmark_case.get("expected_action", {}) or {}).get("confidence")) if isinstance(benchmark_case.get("expected_action"), dict) else None,
            1.0,
        ),
        "decision_tags": list(
            ((benchmark_case.get("expected_action", {}) or {}).get("decision_tags", []))
            if isinstance(benchmark_case.get("expected_action"), dict)
            else []
        ),
        "label_quality": "manual_reviewed_live_capture"
        if str(approved.get("_label_source", "")) != "auto_pending_top1"
        else "auto_pending_top1",
    }
    return {
        "schema_version": "combat_teacher_label_v1",
        "transition_id": str(item.get("queue_id", "") or ""),
        "session_id": str(queue_path.stem),
        "transition_index": item.get("turn"),
        "state_identity": {
            "previous": build_state_identity(item, state, benchmark_case),
            "next": {},
        },
        "metadata": {
            "mode": "manual_live_capture_review",
            "benchmark_tag": benchmark_tag,
            "teacher_solver": teacher.get("solver"),
            "teacher_method": ((teacher.get("search_metadata") or {}).get("method")),
            "teacher_encounter_profile_id": encounter_profile.get("profile_id"),
            "teacher_encounter_profile_source": encounter_profile.get("source"),
            "queue_file": str(queue_path),
            "queue_id": item.get("queue_id"),
            "benchmark_file": benchmark_file,
            "capture_file": str(item.get("capture_file", item.get("capture_path", "")) or ""),
            "review_focus": review_focus,
            "queue_label_source": str(approved.get("_label_source", "") or "unknown"),
            "auto_pending_gate": dict(approved.get("_auto_gate", {}) or {}),
            "encounter_progress": encounter_progress,
            "encounter_outcome": encounter_outcome,
        },
        "encounter_profile": encounter_profile,
        "expected_action": expected_action,
        "teacher": {
            "best_action": teacher_best,
            "best_line": list(teacher.get("best_line", []) or []),
            "ranked_candidates": list(teacher.get("ranked_candidates", []) or []),
            "encounter_profile": encounter_profile,
            "search_metadata": dict(teacher.get("search_metadata", {}) or {}),
            "matches_expected": teacher_choice_matches(expected_action, teacher_best),
        },
        "public_state": public_state,
        "before_state": state,
        "candidate_context": {
            "scene_key": item.get("scene_key"),
            "capture_tags": list(item.get("capture_tags", []) or []),
            "benchmark_file": benchmark_file,
        },
        "transition_summary": {
            "review_focus": review_focus,
            "encounter_signature": item.get("encounter_signature"),
            "source_type": "live_capture_encounter_queue",
        },
    }


def build_fallback_benchmark_case(item: dict[str, Any]) -> dict[str, Any]:
    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
    benchmark_tag = (
        str(encounter_context.get("state_profile_id", "") or "").strip()
        or str(item.get("category", "") or "").strip()
        or "combat_high_disagreement_review"
    )
    return {
        "benchmark_tag": benchmark_tag,
        "expected_action": {
            "confidence": recommendation.get("confidence"),
            "decision_tags": list(recommendation.get("decision_tags", []) or []),
        },
    }


def resolve_capture_payload(item: dict[str, Any], capture_path: Path | None) -> dict[str, Any]:
    if isinstance(capture_path, Path) and capture_path.exists():
        payload = load_json(capture_path)
        if isinstance(payload, dict):
            return payload

    before_state = item.get("before_state")
    if isinstance(before_state, dict):
        return {"state": before_state}
    return {}


def apply_auto_label_queue_state(
    item: dict[str, Any],
    *,
    approved: dict[str, Any],
    auto_label_status: str,
    auto_label_reviewer: str,
) -> None:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    manual_label = dict(manual_label)
    if manual_label.get("use_for_training") is False:
        return

    status_value = str(auto_label_status or "").strip() or "auto_labeled"
    manual_label["status"] = status_value
    manual_label["approved_rank"] = 1
    manual_label["chosen_action_name"] = str(approved.get("action_name", "") or "")
    manual_label["chosen_card_name"] = approved.get("card_name")
    manual_label["chosen_card_index"] = approved.get("card_index")
    manual_label["chosen_target_name"] = approved.get("target_name")
    manual_label["chosen_target_index"] = approved.get("target_index")
    manual_label["candidate_id"] = approved.get("candidate_id")
    confidence = approved.get("confidence")
    if isinstance(confidence, (int, float)):
        manual_label["confidence"] = float(confidence)
    reviewer_value = str(auto_label_reviewer or "").strip()
    if reviewer_value:
        manual_label["reviewer"] = reviewer_value
    manual_label["auto_labeled_at"] = datetime.now().isoformat(timespec="seconds")
    manual_label["auto_label_source"] = "pending_top1_gate"
    manual_label["use_for_training"] = True
    item["manual_label"] = manual_label

    item["auto_label_result"] = {
        "status": "auto_labeled",
        "source": "pending_top1_gate",
        "applied_at": manual_label["auto_labeled_at"],
    }


def main() -> int:
    args = parse_args()
    queue_path = Path(args.queue_file).resolve()
    output_path = Path(args.output).resolve()
    transition_lookup = build_transition_outcome_lookup(Path(args.transition_dataset).resolve())
    payload = load_json(queue_path)
    items = extract_payload_items(payload)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pending_allowed_profiles = {
        str(item).strip()
        for item in list(args.pending_allowed_profile or [])
        if str(item).strip()
    }

    written = 0
    skipped = 0
    match_count = 0
    auto_pending_rows = 0
    manual_approved_rows = 0
    auto_labeled_queue_items = 0
    by_tag: Counter[str] = Counter()
    rows_with_encounter_progress = 0
    rows_with_encounter_outcome = 0
    rows_with_complete_outcome = 0
    unmatched_scene_keys: list[str] = []

    with output_path.open("w", encoding="utf-8-sig") as handle:
        for item in items:
            capture_file = str(item.get("capture_file", item.get("capture_path", "")) or "").strip()
            benchmark_file = str(item.get("benchmark_file", "") or "").strip()
            approved = find_approved_choice(
                item,
                allow_pending_auto_labels=bool(args.allow_pending_auto_labels),
                pending_min_next_distinct_gap=float(args.pending_min_next_distinct_gap),
                pending_min_confidence=float(args.pending_min_confidence),
                pending_max_equivalent_top_count=max(1, int(args.pending_max_equivalent_top_count)),
                pending_allowed_profiles=pending_allowed_profiles,
            )
            if not isinstance(approved, dict):
                skipped += 1
                continue

            capture_path = Path(capture_file).resolve() if capture_file else None
            benchmark_path = Path(benchmark_file).resolve() if benchmark_file else None
            capture_payload = resolve_capture_payload(item, capture_path)
            benchmark_case = load_json(benchmark_path) if isinstance(benchmark_path, Path) and benchmark_path.exists() else build_fallback_benchmark_case(item)
            state = capture_payload.get("state", {}) if isinstance(capture_payload.get("state"), dict) else {}
            if str(state.get("screen", "")).upper() != "COMBAT":
                skipped += 1
                continue

            teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
            if not isinstance(teacher, dict) or not teacher.get("available"):
                skipped += 1
                continue

            queue_scene_key = str(item.get("scene_key", "") or "").strip()
            transition_match = transition_lookup.get(queue_scene_key, {})
            built = build_row(
                item,
                queue_path=queue_path,
                capture_payload=capture_payload,
                benchmark_case=benchmark_case,
                approved=approved,
                teacher=teacher,
                transition_match=transition_match,
            )
            handle.write(json.dumps(built, ensure_ascii=False) + "\n")
            written += 1
            if str(approved.get("_label_source", "")) == "auto_pending_top1":
                auto_pending_rows += 1
                if bool(args.auto_update_queue_label_state):
                    apply_auto_label_queue_state(
                        item,
                        approved=approved,
                        auto_label_status=str(args.auto_label_status or ""),
                        auto_label_reviewer=str(args.auto_label_reviewer or ""),
                    )
                    auto_labeled_queue_items += 1
            else:
                manual_approved_rows += 1
            if bool((built.get("teacher", {}) or {}).get("matches_expected")):
                match_count += 1
            metadata = built.get("metadata", {}) if isinstance(built.get("metadata"), dict) else {}
            encounter_progress = metadata.get("encounter_progress", {}) if isinstance(metadata.get("encounter_progress"), dict) else {}
            encounter_outcome = metadata.get("encounter_outcome", {}) if isinstance(metadata.get("encounter_outcome"), dict) else {}
            if encounter_progress:
                rows_with_encounter_progress += 1
            elif queue_scene_key:
                unmatched_scene_keys.append(queue_scene_key)
            if encounter_outcome:
                rows_with_encounter_outcome += 1
                if bool(encounter_outcome.get("complete")):
                    rows_with_complete_outcome += 1
            tag = str(metadata.get("benchmark_tag", "") or "").strip()
            if tag:
                by_tag[tag] += 1
            if args.limit and args.limit > 0 and written >= int(args.limit):
                break

    if bool(args.auto_update_queue_label_state):
        if isinstance(payload, dict):
            payload["items"] = items
            summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
            summary["auto_labeled_pending_items"] = int(auto_labeled_queue_items)
            if auto_labeled_queue_items > 0:
                summary["last_auto_labeled_at"] = datetime.now().isoformat(timespec="seconds")
            payload["summary"] = summary
            write_json(queue_path, payload)
        elif isinstance(payload, list):
            write_json(queue_path, items)

    print(f"Queue items scanned: {len(items)}")
    print(f"Encounter labels written: {written}")
    print(f"Teacher/expected matches: {match_count}")
    print(f"Match rate: {(match_count / written):.3f}" if written else "Match rate: 0.000")
    print(f"Skipped: {skipped}")
    print(f"Manual-approved rows: {manual_approved_rows}")
    print(f"Auto-pending rows: {auto_pending_rows}")
    if bool(args.auto_update_queue_label_state):
        print(f"Auto-labeled queue items updated: {auto_labeled_queue_items}")
    print(f"Rows with encounter_progress: {rows_with_encounter_progress}")
    print(f"Rows with encounter_outcome: {rows_with_encounter_outcome}")
    print(f"Rows with complete encounter_outcome: {rows_with_complete_outcome}")
    print(f"Output: {output_path}")
    if by_tag:
        print("Benchmark tags:")
        for label, count in by_tag.most_common():
            print(f"  - {label}: {count}")
    if unmatched_scene_keys:
        print("Scene keys without transition outcome match:")
        for scene_key in unmatched_scene_keys[:10]:
            print(f"  - {scene_key}")
        remaining = len(unmatched_scene_keys) - min(len(unmatched_scene_keys), 10)
        if remaining > 0:
            print(f"  ... and {remaining} more")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
