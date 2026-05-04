from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
FIXTURE_DIR = ADAPTER_DIR / "fixtures"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import (
    COMBAT_TEACHER_EVAL_REPORT,
    COMBAT_TEACHER_LABELS,
    COMBAT_TEACHER_REPAIR_PROGRESS_JSON,
    COMBAT_TEACHER_REPAIR_PROGRESS_MD,
    COMBAT_TEACHER_REPAIR_REPORT_JSON,
    COMBAT_TEACHER_REPAIR_REPORT_MD,
    COMBAT_TEACHER_TRAINING_LABELS,
    COMBAT_TRANSITION_DATASET,
    TEACHER_REPAIR_QUEUE_DIR,
)

DEFAULT_QUEUE_FILE = TEACHER_REPAIR_QUEUE_DIR / "latest_queue.json"
DEFAULT_BENCHMARK_DIR = FIXTURE_DIR / "combat_benchmarks"
DEFAULT_TEACHER_LABEL_INPUT = COMBAT_TEACHER_LABELS
DEFAULT_TEACHER_EVAL_REPORT = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_TRAINING_LABEL_OUTPUT = COMBAT_TEACHER_TRAINING_LABELS
DEFAULT_TRANSITION_INPUT = COMBAT_TRANSITION_DATASET
DEFAULT_REPAIR_BENCHMARK_DIR = FIXTURE_DIR / "combat_teacher_repair_benchmarks"
DEFAULT_REPAIR_REPORT_JSON = COMBAT_TEACHER_REPAIR_REPORT_JSON
DEFAULT_REPAIR_REPORT_MD = COMBAT_TEACHER_REPAIR_REPORT_MD
DEFAULT_REPAIR_QUEUE_DIR = TEACHER_REPAIR_QUEUE_DIR
DEFAULT_REPAIR_PROGRESS_JSON = COMBAT_TEACHER_REPAIR_PROGRESS_JSON
DEFAULT_REPAIR_PROGRESS_MD = COMBAT_TEACHER_REPAIR_PROGRESS_MD


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply approved combat teacher repair queue labels back into benchmark fixtures."
    )
    parser.add_argument(
        "--queue-file",
        default=str(DEFAULT_QUEUE_FILE),
        help="Repair queue JSON file to read.",
    )
    parser.add_argument(
        "--reviewer",
        default="",
        help="Optional reviewer name to stamp when applying labels.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory where approved repair cases should be promoted into the main combat benchmark pool.",
    )
    parser.add_argument(
        "--skip-benchmark-promotion",
        action="store_true",
        help="Only update the repair benchmark files and do not promote approved cases into the main benchmark pool.",
    )
    parser.add_argument(
        "--refresh-after-apply",
        action="store_true",
        help="After applying approved repairs, refresh teacher eval, training-safe teacher labels, and the next repair queue.",
    )
    parser.add_argument(
        "--teacher-label-input",
        default=str(DEFAULT_TEACHER_LABEL_INPUT),
        help="Teacher-label JSONL used when refreshing the training-safe gated label file.",
    )
    parser.add_argument(
        "--teacher-eval-report-json",
        default=str(DEFAULT_TEACHER_EVAL_REPORT),
        help="Output path for the refreshed teacher benchmark eval report.",
    )
    parser.add_argument(
        "--training-label-output",
        default=str(DEFAULT_TRAINING_LABEL_OUTPUT),
        help="Output path for the refreshed training-safe teacher label JSONL.",
    )
    parser.add_argument(
        "--transition-input",
        default=str(DEFAULT_TRANSITION_INPUT),
        help="Transition dataset JSONL used when rebuilding weak-tag repair benchmarks after apply.",
    )
    parser.add_argument(
        "--repair-benchmark-dir",
        default=str(DEFAULT_REPAIR_BENCHMARK_DIR),
        help="Directory for rebuilt weak-tag repair benchmark fixtures after apply.",
    )
    parser.add_argument(
        "--repair-report-json",
        default=str(DEFAULT_REPAIR_REPORT_JSON),
        help="Output path for the refreshed weak-tag repair benchmark JSON report.",
    )
    parser.add_argument(
        "--repair-report-md",
        default=str(DEFAULT_REPAIR_REPORT_MD),
        help="Output path for the refreshed weak-tag repair benchmark Markdown report.",
    )
    parser.add_argument(
        "--repair-queue-dir",
        default=str(DEFAULT_REPAIR_QUEUE_DIR),
        help="Directory for rebuilt weak-tag repair queue outputs after apply.",
    )
    parser.add_argument(
        "--repair-progress-report-json",
        default=str(DEFAULT_REPAIR_PROGRESS_JSON),
        help="Output path for the weak-tag repair progress JSON report.",
    )
    parser.add_argument(
        "--repair-progress-report-md",
        default=str(DEFAULT_REPAIR_PROGRESS_MD),
        help="Output path for the weak-tag repair progress Markdown report.",
    )
    parser.add_argument(
        "--min-tag-accuracy",
        type=float,
        default=0.75,
        help="Minimum benchmark accuracy required when rebuilding the training-safe teacher label subset.",
    )
    parser.add_argument(
        "--min-tag-cases",
        type=int,
        default=4,
        help="Minimum benchmark case count required when rebuilding the training-safe teacher label subset.",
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
    return str(status or "").strip().lower() in {"approved", "labeled", "done", "confirmed", "ready"}


def resolve_confidence(*values: Any) -> Any:
    for value in values:
        if isinstance(value, (int, float)):
            return value
    return None


def slugify(value: Any) -> str:
    text = "".join(ch.lower() if ch.isalnum() else "_" for ch in str(value or "").strip())
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_") or "benchmark"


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

    approved_rank = manual_label.get("approved_rank")
    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    recommendation_confidence = recommendation.get("confidence")
    manual_confidence = manual_label.get("confidence")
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

    action_name = str(manual_label.get("chosen_action_name", "")).strip()
    if not action_name:
        return None
    return {
        "action_name": action_name,
        "candidate_id": manual_label.get("candidate_id"),
        "card_name": manual_label.get("chosen_card_name"),
        "card_index": manual_label.get("chosen_card_index"),
        "target_name": manual_label.get("chosen_target_name"),
        "target_index": manual_label.get("chosen_target_index"),
        "confidence": resolve_confidence(manual_confidence, recommendation_confidence),
    }


def run_step(title: str, command: list[str]) -> None:
    print(f"\n=== {title} ===", flush=True)
    print("Command:", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def refresh_followup(args: argparse.Namespace) -> None:
    benchmark_dir = Path(args.benchmark_dir).resolve()
    teacher_label_input = Path(args.teacher_label_input).resolve()
    teacher_eval_report = Path(args.teacher_eval_report_json).resolve()
    training_label_output = Path(args.training_label_output).resolve()
    transition_input = Path(args.transition_input).resolve()
    repair_benchmark_dir = Path(args.repair_benchmark_dir).resolve()
    repair_report_json = Path(args.repair_report_json).resolve()
    repair_report_md = Path(args.repair_report_md).resolve()
    repair_queue_dir = Path(args.repair_queue_dir).resolve()

    eval_teacher_script = (SCRIPTS_DIR / "evaluate_combat_teacher.py").resolve()
    filter_teacher_labels_script = (SCRIPTS_DIR / "filter_combat_teacher_labels.py").resolve()
    build_repair_benchmarks_script = (SCRIPTS_DIR / "build_combat_teacher_repair_benchmarks.py").resolve()
    build_repair_queue_script = (SCRIPTS_DIR / "build_combat_teacher_repair_queue.py").resolve()

    if benchmark_dir.exists() and eval_teacher_script.exists():
        run_step(
            "Refresh Teacher Eval After Repair Apply",
            [
                sys.executable,
                str(eval_teacher_script),
                "--benchmark-dir",
                str(benchmark_dir),
                "--report-json",
                str(teacher_eval_report),
            ],
        )

    if teacher_label_input.exists() and teacher_eval_report.exists() and filter_teacher_labels_script.exists():
        run_step(
            "Refresh Training-Safe Teacher Labels After Repair Apply",
            [
                sys.executable,
                str(filter_teacher_labels_script),
                "--input",
                str(teacher_label_input),
                "--eval-report",
                str(teacher_eval_report),
                "--output",
                str(training_label_output),
                "--min-tag-accuracy",
                str(float(args.min_tag_accuracy)),
                "--min-tag-cases",
                str(int(args.min_tag_cases)),
            ],
        )

    if transition_input.exists() and teacher_eval_report.exists() and build_repair_benchmarks_script.exists():
        run_step(
            "Refresh Weak-Tag Repair Benchmarks After Repair Apply",
            [
                sys.executable,
                str(build_repair_benchmarks_script),
                "--input",
                str(transition_input),
                "--eval-report",
                str(teacher_eval_report),
                "--output-dir",
                str(repair_benchmark_dir),
                "--exclude-benchmark-dir",
                str(benchmark_dir),
                "--report-json",
                str(repair_report_json),
                "--report-md",
                str(repair_report_md),
            ],
        )

    if repair_benchmark_dir.exists() and build_repair_queue_script.exists():
        run_step(
            "Refresh Weak-Tag Repair Queue After Repair Apply",
            [
                sys.executable,
                str(build_repair_queue_script),
                "--benchmark-dir",
                str(repair_benchmark_dir),
                "--output-dir",
                str(repair_queue_dir),
            ],
        )


def refresh_progress_report(args: argparse.Namespace, *, queue_file: Path | None = None) -> None:
    summarize_progress_script = (SCRIPTS_DIR / "summarize_combat_teacher_repair_progress.py").resolve()
    if not summarize_progress_script.exists():
        return
    effective_queue_file = queue_file.resolve() if isinstance(queue_file, Path) else Path(args.queue_file).resolve()
    run_step(
        "Summarize Combat Teacher Repair Progress",
        [
            sys.executable,
            str(summarize_progress_script),
            "--queue-file",
            str(effective_queue_file),
            "--benchmark-dir",
            str(Path(args.benchmark_dir).resolve()),
            "--repair-benchmark-dir",
            str(Path(args.repair_benchmark_dir).resolve()),
            "--teacher-eval-report",
            str(Path(args.teacher_eval_report_json).resolve()),
            "--training-labels",
            str(Path(args.training_label_output).resolve()),
            "--output-json",
            str(Path(args.repair_progress_report_json).resolve()),
            "--output-md",
            str(Path(args.repair_progress_report_md).resolve()),
        ],
    )


def main() -> int:
    args = parse_args()
    queue_path = Path(args.queue_file).resolve()
    payload = load_json(queue_path)
    items = extract_payload_items(payload)
    benchmark_dir = Path(args.benchmark_dir).resolve()
    if not args.skip_benchmark_promotion:
        benchmark_dir.mkdir(parents=True, exist_ok=True)

    applied = 0
    skipped = 0
    promoted = 0
    last_applied_at = ""
    for item in items:
        benchmark_file = str(item.get("benchmark_file", item.get("capture_file", "")) or "").strip()
        if not benchmark_file:
            skipped += 1
            continue
        repair_benchmark_path = Path(benchmark_file).resolve()
        if not repair_benchmark_path.exists():
            skipped += 1
            continue
        approved = find_approved_choice(item)
        if not isinstance(approved, dict):
            skipped += 1
            continue

        applied_at = iso_timestamp()
        last_applied_at = applied_at
        case = load_json(repair_benchmark_path)
        previous_expected_action = dict(case.get("expected_action", {}) or {}) if isinstance(case.get("expected_action"), dict) else {}
        next_expected_action = {
            "action_name": approved.get("action_name"),
            "candidate_id": approved.get("candidate_id"),
            "card_name": approved.get("card_name"),
            "card_index": approved.get("card_index"),
            "target_name": approved.get("target_name"),
            "target_index": approved.get("target_index"),
            "confidence": resolve_confidence(approved.get("confidence"), previous_expected_action.get("confidence"), 1.0),
            "decision_tags": list((previous_expected_action.get("decision_tags", []) or [])),
        }
        repair_context = case.get("repair_context", {}) if isinstance(case.get("repair_context"), dict) else {}
        reviewer = args.reviewer or ((item.get("manual_label", {}) or {}).get("reviewer"))
        promoted_benchmark_path: Path | None = None
        if not args.skip_benchmark_promotion:
            benchmark_name = str(case.get("benchmark_name", repair_benchmark_path.stem) or repair_benchmark_path.stem).strip()
            promoted_benchmark_path = benchmark_dir / f"{slugify(benchmark_name)}.json"

        case["expected_action"] = next_expected_action
        case["manual_repair"] = {
            "applied_at": applied_at,
            "queue_file": str(queue_path),
            "queue_id": item.get("queue_id"),
            "reviewer": reviewer,
            "manual_label": dict(item.get("manual_label", {}) or {}),
            "previous_expected_action": previous_expected_action,
            "weak_tag": repair_context.get("weak_tag"),
            "repair_benchmark_file": str(repair_benchmark_path),
            "promoted_benchmark_file": str(promoted_benchmark_path) if promoted_benchmark_path is not None else "",
        }
        write_json(repair_benchmark_path, case)
        if promoted_benchmark_path is not None:
            if promoted_benchmark_path.resolve() != repair_benchmark_path.resolve():
                write_json(promoted_benchmark_path, case)
            promoted += 1

        manual_label = dict(item.get("manual_label", {}) or {})
        manual_label["applied_at"] = applied_at
        if reviewer:
            manual_label["reviewer"] = reviewer
        item["manual_label"] = manual_label
        item["apply_result"] = {
            "status": "applied",
            "applied_at": applied_at,
            "reviewer": reviewer,
            "repair_benchmark_file": str(repair_benchmark_path),
            "promoted_benchmark_file": str(promoted_benchmark_path) if promoted_benchmark_path is not None else "",
        }
        applied += 1

    next_payload: Any = payload
    if isinstance(payload, dict):
        payload["items"] = items
        summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
        summary["item_count"] = len(items)
        summary["applied_count"] = int(applied)
        summary["skipped_apply_count"] = int(skipped)
        summary["promoted_benchmark_count"] = int(promoted)
        if last_applied_at:
            summary["last_applied_at"] = last_applied_at
        payload["summary"] = summary
        next_payload = payload
    elif isinstance(payload, list):
        next_payload = items
    write_json(queue_path, next_payload)

    print(f"Queue file: {queue_path}")
    print(f"Repair benchmarks updated: {applied}")
    print(f"Queue items skipped: {skipped}")
    print(f"Main benchmarks promoted: {promoted}")
    if not args.skip_benchmark_promotion:
        print(f"Main benchmark dir: {benchmark_dir}")
    if applied > 0 and args.refresh_after_apply:
        refresh_followup(args)
        refresh_progress_report(args, queue_file=Path(args.repair_queue_dir).resolve() / "latest_queue.json")
        print("\nPost-apply refresh complete.")
        print(f"Teacher eval report: {Path(args.teacher_eval_report_json).resolve()}")
        print(f"Training-safe teacher labels: {Path(args.training_label_output).resolve()}")
        print(f"Repair benchmark dir: {Path(args.repair_benchmark_dir).resolve()}")
        print(f"Repair queue dir: {Path(args.repair_queue_dir).resolve()}")
        print(f"Repair progress JSON report: {Path(args.repair_progress_report_json).resolve()}")
        print(f"Repair progress Markdown report: {Path(args.repair_progress_report_md).resolve()}")
    elif args.refresh_after_apply:
        print("Post-apply refresh skipped: no approved queue items were applied.")
    elif applied > 0:
        refresh_progress_report(args)
        print(f"Repair progress JSON report: {Path(args.repair_progress_report_json).resolve()}")
        print(f"Repair progress Markdown report: {Path(args.repair_progress_report_md).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
