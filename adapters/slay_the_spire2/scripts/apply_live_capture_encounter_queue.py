from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from build_combat_benchmark_pool import choose_expected_candidate, query_candidate_bundle, slugify
from build_combat_encounter_benchmarks import unique_texts


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
FIXTURE_DIR = ADAPTER_DIR / "fixtures"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import (
    COMBAT_ENCOUNTER_EVAL_REPORT,
    COMBAT_ENCOUNTER_LABELS,
    COMBAT_ENCOUNTER_TRAINING_LABELS,
    LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR,
)

DEFAULT_QUEUE_FILE = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR / "latest_queue.json"
DEFAULT_BENCHMARK_DIR = FIXTURE_DIR / "combat_encounter_benchmarks"
DEFAULT_CAPTURE_DIR = FIXTURE_DIR / "captured" / "live_coach"
DEFAULT_ENCOUNTER_EVAL_REPORT = COMBAT_ENCOUNTER_EVAL_REPORT
DEFAULT_REFRESH_QUEUE_DIR = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR
DEFAULT_LABEL_OUTPUT = COMBAT_ENCOUNTER_LABELS
DEFAULT_LABEL_TRAINING_OUTPUT = COMBAT_ENCOUNTER_TRAINING_LABELS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply approved live-capture encounter queue labels into encounter benchmark fixtures."
    )
    parser.add_argument(
        "--queue-file",
        default=str(DEFAULT_QUEUE_FILE),
        help="Live-capture encounter queue JSON file to read.",
    )
    parser.add_argument(
        "--reviewer",
        default="",
        help="Optional reviewer name to stamp when applying labels.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory where approved encounter benchmarks should be written.",
    )
    parser.add_argument(
        "--refresh-after-apply",
        action="store_true",
        help="After applying approved labels, rerun encounter eval and rebuild the next live-capture encounter queue.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Capture directory used when rebuilding the live-capture encounter queue after apply.",
    )
    parser.add_argument(
        "--encounter-eval-report-json",
        default=str(DEFAULT_ENCOUNTER_EVAL_REPORT),
        help="Output path for the refreshed encounter benchmark eval report.",
    )
    parser.add_argument(
        "--refresh-queue-dir",
        default=str(DEFAULT_REFRESH_QUEUE_DIR),
        help="Directory for rebuilt live-capture encounter queue outputs after apply.",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=40,
        help="Maximum queue items to keep when rebuilding the live-capture encounter queue after apply.",
    )
    parser.add_argument(
        "--per-profile-limit",
        type=int,
        default=20,
        help="Per-profile queue cap used when rebuilding the live-capture encounter queue after apply.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Only refresh the given encounter profile id. Can be repeated.",
    )
    parser.add_argument(
        "--label-output",
        default=str(DEFAULT_LABEL_OUTPUT),
        help="Output path for exported approved encounter teacher labels.",
    )
    parser.add_argument(
        "--label-training-output",
        default=str(DEFAULT_LABEL_TRAINING_OUTPUT),
        help="Output path for benchmark-gated encounter teacher labels.",
    )
    parser.add_argument(
        "--min-tag-accuracy",
        type=float,
        default=0.75,
        help="Minimum benchmark accuracy required for encounter labels to pass the training gate.",
    )
    parser.add_argument(
        "--min-tag-cases",
        type=int,
        default=4,
        help="Minimum benchmark case count required for encounter labels to pass the training gate.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")
    temp_path.replace(path)


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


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


def extract_payload_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return [item for item in payload.get("items", []) if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    raise ValueError("Queue file must contain a JSON object with 'items' or a JSON array.")


def find_approved_choice(item: dict[str, Any]) -> dict[str, Any] | None:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    if not approved_status(manual_label.get("status")):
        return None
    if manual_label.get("use_for_training") is False:
        return None

    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    recommendation_confidence = recommendation.get("confidence")
    manual_confidence = manual_label.get("confidence")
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
                    "confidence": resolve_confidence(choice.get("rank_confidence"), manual_confidence, recommendation_confidence),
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
            }

    return None


def build_identity(state: dict[str, Any], *, scene_key: str, encounter_signature: str) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    turn = state.get("turn")
    return {
        "screen": "COMBAT",
        "scene_key": scene_key,
        "state_id": scene_key,
        "turn": turn,
        "character_id": run.get("character_id"),
        "player_hp": run.get("current_hp", player.get("current_hp")),
        "player_block": player.get("block"),
        "player_energy": player.get("energy"),
        "enemy_count": len([enemy for enemy in enemies if isinstance(enemy, dict)]),
        "encounter_signature": encounter_signature,
    }


def build_case(
    item: dict[str, Any],
    *,
    capture_payload: dict[str, Any],
    approved: dict[str, Any],
) -> dict[str, Any]:
    state = capture_payload.get("state", {}) if isinstance(capture_payload.get("state"), dict) else {}
    queue_id = str(item.get("queue_id", "")).strip()
    scene_key = str(item.get("scene_key", "")).strip() or queue_id
    encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
    profile_id = str(encounter_context.get("state_profile_id", "") or "generic_visible_rollout")
    encounter_signature = str(item.get("encounter_signature", "") or "unknown_encounter").strip() or "unknown_encounter"
    benchmark_name = (
        f"capture__{profile_id}__{slugify(encounter_signature)}__turn_{state.get('turn')}__{scene_key[:8]}"
    )

    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    benchmark_tag_candidates = unique_texts(
        list(manual_label.get("confirmed_tags", []) or [])
        + list(recommendation.get("decision_tags", []) or [])
        + [profile_id, "encounter_live_capture"]
    )
    benchmark_tag = benchmark_tag_candidates[0] if benchmark_tag_candidates else "encounter_live_capture"

    candidate_bundle = query_candidate_bundle(state)
    candidates = [entry for entry in list(candidate_bundle.get("candidates", []) or []) if isinstance(entry, dict)]
    expected_action = {
        "action_name": approved.get("action_name"),
        "candidate_id": approved.get("candidate_id"),
        "card_name": approved.get("card_name"),
        "card_index": approved.get("card_index"),
        "target_name": approved.get("target_name"),
        "target_index": approved.get("target_index"),
        "confidence": resolve_confidence(approved.get("confidence"), recommendation.get("confidence"), 1.0),
        "decision_tags": benchmark_tag_candidates,
    }
    expected_candidate = choose_expected_candidate(candidates, expected_action)

    return {
        "schema_version": "combat_benchmark_v1",
        "benchmark_name": benchmark_name,
        "benchmark_tag": benchmark_tag,
        "source": {
            "source_type": "live_capture_encounter_queue",
            "queue_file": "",
            "queue_id": queue_id,
            "capture_file": str(item.get("capture_file", item.get("capture_path", "")) or ""),
            "capture_path": str(item.get("capture_path", item.get("capture_file", "")) or ""),
            "captured_at": capture_payload.get("captured_at"),
            "scene_key": scene_key,
        },
        "identity": build_identity(state, scene_key=scene_key, encounter_signature=encounter_signature),
        "encounter_context": {
            "profile_id": profile_id,
            "display_name": encounter_context.get("state_display_name"),
            "active_tags": list(encounter_context.get("state_active_tags", []) or []),
            "source": "live_capture_encounter_queue",
            "review_focus": encounter_context.get("review_focus"),
            "teacher_profile_id": encounter_context.get("teacher_profile_id"),
            "teacher_display_name": encounter_context.get("teacher_display_name"),
            "teacher_active_tags": list(encounter_context.get("teacher_active_tags", []) or []),
        },
        "encounter_profile": {
            "profile_id": profile_id,
            "display_name": encounter_context.get("state_display_name"),
            "active_tags": list(encounter_context.get("state_active_tags", []) or []),
            "source": "live_capture_encounter_queue",
        },
        "state": state,
        "expected_action": expected_action,
        "expected_candidate": expected_candidate,
        "notes": {
            "label_quality": "manual_reviewed_live_capture",
            "summary": encounter_context.get("review_focus") or "Live capture encounter review.",
        },
    }


def run_step(title: str, command: list[str]) -> None:
    print(f"\n=== {title} ===", flush=True)
    print("Command:", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def refresh_followup(args: argparse.Namespace, *, queue_file: Path) -> None:
    benchmark_dir = Path(args.benchmark_dir).resolve()
    capture_dir = Path(args.capture_dir).resolve()
    encounter_eval_report = Path(args.encounter_eval_report_json).resolve()
    refresh_queue_dir = Path(args.refresh_queue_dir).resolve()
    label_output = Path(args.label_output).resolve()
    label_training_output = Path(args.label_training_output).resolve()

    eval_teacher_script = (SCRIPTS_DIR / "evaluate_combat_teacher.py").resolve()
    build_queue_script = (SCRIPTS_DIR / "build_live_capture_encounter_queue.py").resolve()
    export_labels_script = (SCRIPTS_DIR / "export_live_capture_encounter_labels.py").resolve()
    filter_labels_script = (SCRIPTS_DIR / "filter_combat_teacher_labels.py").resolve()

    if benchmark_dir.exists() and eval_teacher_script.exists():
        eval_command = [
            sys.executable,
            str(eval_teacher_script),
            "--benchmark-dir",
            str(benchmark_dir),
            "--report-json",
            str(encounter_eval_report),
        ]
        for profile in list(args.encounter_profile or []):
            if str(profile).strip():
                eval_command.extend(["--encounter-profile", str(profile).strip()])
        run_step("Refresh Encounter Eval After Live-Capture Apply", eval_command)

    if export_labels_script.exists():
        run_step(
            "Export Approved Encounter Teacher Labels",
            [
                sys.executable,
                str(export_labels_script),
                "--queue-file",
                str(queue_file),
                "--output",
                str(label_output),
            ],
        )

    if label_output.exists() and encounter_eval_report.exists() and filter_labels_script.exists():
        run_step(
            "Filter Encounter Teacher Labels For Training",
            [
                sys.executable,
                str(filter_labels_script),
                "--input",
                str(label_output),
                "--eval-report",
                str(encounter_eval_report),
                "--output",
                str(label_training_output),
                "--min-tag-accuracy",
                str(float(args.min_tag_accuracy)),
                "--min-tag-cases",
                str(int(args.min_tag_cases)),
            ],
        )

    if capture_dir.exists() and build_queue_script.exists():
        queue_command = [
            sys.executable,
            str(build_queue_script),
            "--capture-dir",
            str(capture_dir),
            "--output-dir",
            str(refresh_queue_dir),
            "--max-items",
            str(int(args.max_items)),
            "--per-profile-limit",
            str(int(args.per_profile_limit)),
        ]
        for profile in list(args.encounter_profile or []):
            if str(profile).strip():
                queue_command.extend(["--encounter-profile", str(profile).strip()])
        run_step("Refresh Live-Capture Encounter Queue After Apply", queue_command)


def main() -> int:
    args = parse_args()
    queue_path = Path(args.queue_file).resolve()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    benchmark_dir.mkdir(parents=True, exist_ok=True)

    payload = load_json(queue_path)
    items = extract_payload_items(payload)

    applied = 0
    skipped = 0
    last_applied_at = ""
    for item in items:
        capture_file = str(item.get("capture_file", item.get("capture_path", "")) or "").strip()
        if not capture_file:
            skipped += 1
            continue
        capture_path = Path(capture_file).resolve()
        if not capture_path.exists():
            skipped += 1
            continue

        approved = find_approved_choice(item)
        if not isinstance(approved, dict):
            skipped += 1
            continue

        capture_payload = load_json(capture_path)
        if not isinstance(capture_payload, dict):
            skipped += 1
            continue

        applied_at = iso_timestamp()
        last_applied_at = applied_at
        case = build_case(item, capture_payload=capture_payload, approved=approved)
        case["source"]["queue_file"] = str(queue_path)

        reviewer = args.reviewer or ((item.get("manual_label", {}) or {}).get("reviewer"))
        benchmark_path = benchmark_dir / f"{slugify(case['benchmark_name'])}.json"
        previous_case = load_json(benchmark_path) if benchmark_path.exists() else {}
        previous_expected_action = (
            dict(previous_case.get("expected_action", {}) or {})
            if isinstance(previous_case, dict) and isinstance(previous_case.get("expected_action"), dict)
            else {}
        )
        case["manual_review"] = {
            "applied_at": applied_at,
            "queue_file": str(queue_path),
            "queue_id": item.get("queue_id"),
            "reviewer": reviewer,
            "manual_label": dict(item.get("manual_label", {}) or {}),
            "previous_expected_action": previous_expected_action,
            "capture_file": str(capture_path),
            "benchmark_file": str(benchmark_path),
        }
        write_json(benchmark_path, case)

        manual_label = dict(item.get("manual_label", {}) or {})
        manual_label["applied_at"] = applied_at
        if reviewer:
            manual_label["reviewer"] = reviewer
        item["manual_label"] = manual_label
        item["benchmark_file"] = str(benchmark_path)
        item["apply_result"] = {
            "status": "applied",
            "applied_at": applied_at,
            "reviewer": reviewer,
            "benchmark_file": str(benchmark_path),
        }
        applied += 1

    next_payload: Any = payload
    if isinstance(payload, dict):
        payload["items"] = items
        summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
        summary["item_count"] = len(items)
        summary["applied_count"] = int(applied)
        summary["skipped_apply_count"] = int(skipped)
        summary["benchmark_dir"] = str(benchmark_dir)
        if last_applied_at:
            summary["last_applied_at"] = last_applied_at
        payload["summary"] = summary
        next_payload = payload
    elif isinstance(payload, list):
        next_payload = items

    write_json(queue_path, next_payload)

    print(f"Queue file: {queue_path}")
    print(f"Encounter benchmarks updated: {applied}")
    print(f"Queue items skipped: {skipped}")
    print(f"Encounter benchmark dir: {benchmark_dir}")
    if applied > 0 and args.refresh_after_apply:
        refresh_followup(args, queue_file=queue_path)
        print("\nPost-apply refresh complete.")
        print(f"Encounter eval report: {Path(args.encounter_eval_report_json).resolve()}")
        print(f"Encounter teacher labels: {Path(args.label_output).resolve()}")
        print(f"Training-safe encounter labels: {Path(args.label_training_output).resolve()}")
        print(f"Live capture encounter queue dir: {Path(args.refresh_queue_dir).resolve()}")
    elif args.refresh_after_apply:
        print("Post-apply refresh skipped: no approved queue items were applied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
