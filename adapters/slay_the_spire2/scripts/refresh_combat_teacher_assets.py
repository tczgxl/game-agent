from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
FIXTURE_DIR = ADAPTER_DIR / "fixtures"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import (
    COMBAT_ENCOUNTER_EVAL_REPORT,
    COMBAT_TEACHER_ASSETS_REPORT_JSON,
    COMBAT_TEACHER_ASSETS_REPORT_MD,
    COMBAT_TEACHER_EVAL_REPORT,
    COMBAT_TEACHER_LABELS,
    COMBAT_TEACHER_REPAIR_PROGRESS_JSON,
    COMBAT_TEACHER_REPAIR_PROGRESS_MD,
    COMBAT_TEACHER_REPAIR_REPORT_JSON,
    COMBAT_TEACHER_REPAIR_REPORT_MD,
    COMBAT_TRANSITION_DATASET,
    ENCOUNTER_REVIEW_QUEUE_DIR,
    LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR,
    TEACHER_REPAIR_QUEUE_DIR,
    TRANSITION_SESSION_DIR,
)

DEFAULT_TRANSITION_OUTPUT = COMBAT_TRANSITION_DATASET
DEFAULT_TEACHER_OUTPUT = COMBAT_TEACHER_LABELS
DEFAULT_BENCHMARK_DIR = FIXTURE_DIR / "combat_benchmarks"
DEFAULT_SESSION_OUTPUT_DIR = TRANSITION_SESSION_DIR
DEFAULT_CAPTURED_STATE_DIR = FIXTURE_DIR / "captured" / "live_coach"
DEFAULT_AUDIT_REPORT_JSON = COMBAT_TEACHER_ASSETS_REPORT_JSON
DEFAULT_AUDIT_REPORT_MD = COMBAT_TEACHER_ASSETS_REPORT_MD
DEFAULT_TEACHER_EVAL_REPORT_JSON = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_ENCOUNTER_BENCHMARK_DIR = FIXTURE_DIR / "combat_encounter_benchmarks"
DEFAULT_ENCOUNTER_EVAL_REPORT_JSON = COMBAT_ENCOUNTER_EVAL_REPORT
DEFAULT_ENCOUNTER_QUEUE_DIR = ENCOUNTER_REVIEW_QUEUE_DIR
DEFAULT_LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR
DEFAULT_REPAIR_BENCHMARK_DIR = FIXTURE_DIR / "combat_teacher_repair_benchmarks"
DEFAULT_REPAIR_REPORT_JSON = COMBAT_TEACHER_REPAIR_REPORT_JSON
DEFAULT_REPAIR_REPORT_MD = COMBAT_TEACHER_REPAIR_REPORT_MD
DEFAULT_REPAIR_QUEUE_DIR = TEACHER_REPAIR_QUEUE_DIR
DEFAULT_REPAIR_PROGRESS_JSON = COMBAT_TEACHER_REPAIR_PROGRESS_JSON
DEFAULT_REPAIR_PROGRESS_MD = COMBAT_TEACHER_REPAIR_PROGRESS_MD
DEFAULT_MIN_TRANSITION_ROWS = 16
DEFAULT_MIN_TEACHER_LABEL_ROWS = 16
DEFAULT_MIN_BENCHMARKS = 8


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Refresh combat transition / benchmark / teacher-label assets for STS2."
    )
    parser.add_argument(
        "--session",
        action="append",
        default=[],
        help="Optional transition session JSON file or directory. Can be repeated.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="Only export the newest transition session when rebuilding the transition dataset.",
    )
    parser.add_argument(
        "--rebuild-sessions-from-captured",
        action="store_true",
        help="Replay captured live-coach states into combat transition sessions before export.",
    )
    parser.add_argument(
        "--captured-state-dir",
        action="append",
        default=[],
        help="Captured state file or directory to replay when rebuilding sessions. Can be repeated.",
    )
    parser.add_argument(
        "--replay-latest-only",
        action="store_true",
        help="When rebuilding sessions from captures, only replay the latest capture window.",
    )
    parser.add_argument(
        "--replay-history-context",
        type=int,
        default=20,
        help="Warmup context count used with --replay-latest-only. Default: 20.",
    )
    parser.add_argument(
        "--session-output-dir",
        default=str(DEFAULT_SESSION_OUTPUT_DIR),
        help="Directory for rebuilt combat transition session JSON files.",
    )
    parser.add_argument(
        "--transition-output",
        default=str(DEFAULT_TRANSITION_OUTPUT),
        help="Output path for combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--teacher-output",
        default=str(DEFAULT_TEACHER_OUTPUT),
        help="Output path for combat_teacher_labels.jsonl.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory for combat benchmark fixtures.",
    )
    parser.add_argument(
        "--benchmark-per-tag-limit",
        type=int,
        default=6,
        help="Maximum benchmark fixtures to keep per tag.",
    )
    parser.add_argument(
        "--teacher-min-confidence",
        type=float,
        default=0.6,
        help="Minimum inferred transition confidence to keep when exporting teacher labels.",
    )
    parser.add_argument(
        "--skip-benchmark-refresh",
        action="store_true",
        help="Skip rebuilding combat benchmark fixtures.",
    )
    parser.add_argument(
        "--skip-teacher-export",
        action="store_true",
        help="Skip rebuilding combat_teacher_labels.jsonl.",
    )
    parser.add_argument(
        "--skip-teacher-eval",
        action="store_true",
        help="Skip benchmark evaluation of the current teacher.",
    )
    parser.add_argument(
        "--skip-asset-audit",
        action="store_true",
        help="Skip writing the teacher/transition asset audit reports.",
    )
    parser.add_argument(
        "--skip-repair-benchmark-refresh",
        action="store_true",
        help="Skip building the focused weak-tag repair benchmark bundle after teacher eval.",
    )
    parser.add_argument(
        "--skip-repair-queue-refresh",
        action="store_true",
        help="Skip building the manual review queue for weak-tag repair benchmarks.",
    )
    parser.add_argument(
        "--skip-encounter-benchmark-refresh",
        action="store_true",
        help="Skip rebuilding the authored encounter benchmark pack.",
    )
    parser.add_argument(
        "--skip-encounter-queue-refresh",
        action="store_true",
        help="Skip building the encounter-specific review queue.",
    )
    parser.add_argument(
        "--skip-live-capture-encounter-queue-refresh",
        action="store_true",
        help="Skip building the raw live-capture encounter review queue.",
    )
    parser.add_argument(
        "--keep-stale-benchmarks",
        action="store_true",
        help="Keep existing benchmark JSON files instead of clearing the output directory first.",
    )
    parser.add_argument(
        "--keep-stale-sessions",
        action="store_true",
        help="Keep existing transition session JSON files when rebuilding from captured states.",
    )
    parser.add_argument(
        "--audit-report-json",
        default=str(DEFAULT_AUDIT_REPORT_JSON),
        help="Optional JSON output path for the teacher asset audit report.",
    )
    parser.add_argument(
        "--audit-report-md",
        default=str(DEFAULT_AUDIT_REPORT_MD),
        help="Optional Markdown output path for the teacher asset audit report.",
    )
    parser.add_argument(
        "--teacher-eval-report-json",
        default=str(DEFAULT_TEACHER_EVAL_REPORT_JSON),
        help="Optional JSON output path for the teacher benchmark evaluation report.",
    )
    parser.add_argument(
        "--encounter-benchmark-dir",
        default=str(DEFAULT_ENCOUNTER_BENCHMARK_DIR),
        help="Directory for encounter-specific benchmark fixtures.",
    )
    parser.add_argument(
        "--encounter-eval-report-json",
        default=str(DEFAULT_ENCOUNTER_EVAL_REPORT_JSON),
        help="Optional JSON output path for encounter benchmark evaluation.",
    )
    parser.add_argument(
        "--encounter-queue-dir",
        default=str(DEFAULT_ENCOUNTER_QUEUE_DIR),
        help="Directory for encounter-specific review queue outputs.",
    )
    parser.add_argument(
        "--live-capture-encounter-queue-dir",
        default=str(DEFAULT_LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR),
        help="Directory for raw live-capture encounter review queue outputs.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Encounter profile id to focus when rebuilding encounter assets. Can be repeated.",
    )
    parser.add_argument(
        "--repair-benchmark-dir",
        default=str(DEFAULT_REPAIR_BENCHMARK_DIR),
        help="Directory for focused weak-tag repair benchmark fixtures.",
    )
    parser.add_argument(
        "--repair-report-json",
        default=str(DEFAULT_REPAIR_REPORT_JSON),
        help="Optional JSON output path for the weak-tag repair benchmark report.",
    )
    parser.add_argument(
        "--repair-report-md",
        default=str(DEFAULT_REPAIR_REPORT_MD),
        help="Optional Markdown output path for the weak-tag repair benchmark report.",
    )
    parser.add_argument(
        "--repair-focus-tag",
        action="append",
        default=[],
        help="Explicit weak tag to repair. Can be repeated.",
    )
    parser.add_argument(
        "--repair-queue-dir",
        default=str(DEFAULT_REPAIR_QUEUE_DIR),
        help="Directory for the weak-tag repair review queue outputs.",
    )
    parser.add_argument(
        "--repair-progress-report-json",
        default=str(DEFAULT_REPAIR_PROGRESS_JSON),
        help="Optional JSON output path for the weak-tag repair progress summary.",
    )
    parser.add_argument(
        "--repair-progress-report-md",
        default=str(DEFAULT_REPAIR_PROGRESS_MD),
        help="Optional Markdown output path for the weak-tag repair progress summary.",
    )
    parser.add_argument(
        "--training-ready-min-transition-rows",
        type=int,
        default=DEFAULT_MIN_TRANSITION_ROWS,
        help="Minimum combat transition rows before these assets should be treated as training-ready.",
    )
    parser.add_argument(
        "--training-ready-min-teacher-label-rows",
        type=int,
        default=DEFAULT_MIN_TEACHER_LABEL_ROWS,
        help="Minimum teacher-label rows before they should be treated as training-ready.",
    )
    parser.add_argument(
        "--training-ready-min-benchmarks",
        type=int,
        default=DEFAULT_MIN_BENCHMARKS,
        help="Minimum benchmark fixtures before teacher eval is treated as training-ready evidence.",
    )
    return parser.parse_args()


def run_step(title: str, command: list[str]) -> None:
    print(f"\n=== {title} ===", flush=True)
    print("Command:", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def count_jsonl_rows(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            if raw_line.strip():
                count += 1
    return count


def count_json_files(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for item in path.glob("*.json") if item.is_file())


def load_transition_summary(path: Path) -> dict[str, int]:
    summary = {"rows": 0, "combat_rows": 0}
    if not path.exists():
        return summary
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                continue
            summary["rows"] += 1
            if str(payload.get("previous_screen", "")).upper() == "COMBAT":
                summary["combat_rows"] += 1
    return summary


def clear_json_dir(path: Path) -> int:
    if not path.exists():
        return 0
    removed = 0
    for item in path.glob("*.json"):
        if item.is_file():
            item.unlink()
            removed += 1
    # Drop empty nested directories left by previous experiments if present.
    for child in sorted(path.iterdir(), reverse=True):
        if child.is_dir() and not any(child.iterdir()):
            shutil.rmtree(child)
    return removed


def main() -> int:
    args = parse_args()
    transition_output = Path(args.transition_output).resolve()
    teacher_output = Path(args.teacher_output).resolve()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    session_output_dir = Path(args.session_output_dir).resolve()

    record_transition_script = (SCRIPTS_DIR / "record_combat_transitions.py").resolve()
    export_transition_script = (SCRIPTS_DIR / "export_combat_transition_dataset.py").resolve()
    build_benchmark_script = (SCRIPTS_DIR / "build_combat_benchmark_pool.py").resolve()
    export_teacher_script = (SCRIPTS_DIR / "export_combat_teacher_labels.py").resolve()
    eval_teacher_script = (SCRIPTS_DIR / "evaluate_combat_teacher.py").resolve()
    encounter_benchmark_script = (SCRIPTS_DIR / "build_combat_encounter_benchmarks.py").resolve()
    encounter_queue_script = (SCRIPTS_DIR / "build_combat_encounter_review_queue.py").resolve()
    live_capture_encounter_queue_script = (SCRIPTS_DIR / "build_live_capture_encounter_queue.py").resolve()
    repair_benchmark_script = (SCRIPTS_DIR / "build_combat_teacher_repair_benchmarks.py").resolve()
    repair_queue_script = (SCRIPTS_DIR / "build_combat_teacher_repair_queue.py").resolve()
    repair_progress_script = (SCRIPTS_DIR / "summarize_combat_teacher_repair_progress.py").resolve()
    audit_teacher_assets_script = (SCRIPTS_DIR / "audit_combat_teacher_assets.py").resolve()

    session_inputs = [str(session_path).strip() for session_path in list(args.session or []) if str(session_path).strip()]
    removed_sessions = 0
    if args.rebuild_sessions_from_captured:
        session_output_dir.mkdir(parents=True, exist_ok=True)
        if not args.keep_stale_sessions:
            removed_sessions = clear_json_dir(session_output_dir)
        record_command = [
            sys.executable,
            str(record_transition_script),
            "--output-dir",
            str(session_output_dir),
        ]
        captured_state_inputs = [
            str(item).strip() for item in list(args.captured_state_dir or []) if str(item).strip()
        ]
        if captured_state_inputs:
            for input_path in captured_state_inputs:
                record_command.extend(["--state-dir", input_path])
        else:
            # Force replay mode against captured fixture files; passing only --capture-dir
            # can fall back to live mode when the local game API is available.
            record_command.extend(["--state-dir", str(DEFAULT_CAPTURED_STATE_DIR.resolve())])
        if args.replay_latest_only:
            record_command.append("--latest-only")
            record_command.extend(["--history-context", str(max(1, int(args.replay_history_context or 1)))])
        run_step("Record Combat Transition Sessions From Captures", record_command)
        session_inputs.append(str(session_output_dir))

    export_transition_command = [
        sys.executable,
        str(export_transition_script),
        "--combat-only",
        "--output",
        str(transition_output),
    ]
    for session_path in list(dict.fromkeys(session_inputs)):
        export_transition_command.extend(["--session", str(session_path)])
    if args.latest_only:
        export_transition_command.append("--latest-only")

    run_step("Export Combat Transition Dataset", export_transition_command)

    removed_benchmarks = 0
    if not args.skip_benchmark_refresh:
        benchmark_dir.mkdir(parents=True, exist_ok=True)
        if not args.keep_stale_benchmarks:
            removed_benchmarks = clear_json_dir(benchmark_dir)
        run_step(
            "Build Combat Benchmark Pool",
            [
                sys.executable,
                str(build_benchmark_script),
                "--input",
                str(transition_output),
                "--output-dir",
                str(benchmark_dir),
                "--per-tag-limit",
                str(int(args.benchmark_per_tag_limit)),
                "--min-confidence",
                str(float(args.teacher_min_confidence)),
            ],
        )

    if not args.skip_teacher_export:
        run_step(
            "Export Combat Teacher Labels",
            [
                sys.executable,
                str(export_teacher_script),
                "--input",
                str(transition_output),
                "--output",
                str(teacher_output),
                "--min-confidence",
                str(float(args.teacher_min_confidence)),
            ],
        )

    benchmark_count_before_eval = count_json_files(benchmark_dir)
    teacher_eval_ran = False
    if not args.skip_teacher_eval:
        if benchmark_count_before_eval <= 0:
            print("\n=== Evaluate Combat Teacher ===", flush=True)
            print("Skipping teacher eval: no benchmark JSON files are present.", flush=True)
        else:
            run_step(
                "Evaluate Combat Teacher",
                [
                    sys.executable,
                    str(eval_teacher_script),
                    "--benchmark-dir",
                    str(benchmark_dir),
                    "--report-json",
                    str(Path(args.teacher_eval_report_json).resolve()),
                ],
            )
            teacher_eval_ran = True

    encounter_profile_filters = [str(item).strip() for item in list(args.encounter_profile or []) if str(item).strip()]
    encounter_benchmark_dir = Path(args.encounter_benchmark_dir).resolve()
    encounter_eval_ran = False
    encounter_benchmark_ran = False
    if not args.skip_encounter_benchmark_refresh and encounter_benchmark_script.exists():
        encounter_command = [
            sys.executable,
            str(encounter_benchmark_script),
            "--output-dir",
            str(encounter_benchmark_dir),
        ]
        if args.keep_stale_benchmarks:
            encounter_command.append("--keep-stale")
        for profile in encounter_profile_filters:
            encounter_command.extend(["--encounter-profile", profile])
        run_step("Build Combat Encounter Benchmarks", encounter_command)
        encounter_benchmark_ran = True

    encounter_benchmark_count = count_json_files(encounter_benchmark_dir)
    if encounter_benchmark_count > 0 and eval_teacher_script.exists():
        encounter_eval_command = [
            sys.executable,
            str(eval_teacher_script),
            "--benchmark-dir",
            str(encounter_benchmark_dir),
            "--report-json",
            str(Path(args.encounter_eval_report_json).resolve()),
        ]
        for profile in encounter_profile_filters:
            encounter_eval_command.extend(["--encounter-profile", profile])
        run_step("Evaluate Combat Encounter Benchmarks", encounter_eval_command)
        encounter_eval_ran = True

    encounter_queue_ran = False
    if (
        encounter_benchmark_count > 0
        and not args.skip_encounter_queue_refresh
        and encounter_queue_script.exists()
    ):
        encounter_queue_command = [
            sys.executable,
            str(encounter_queue_script),
            "--benchmark-dir",
            str(encounter_benchmark_dir),
            "--output-dir",
            str(Path(args.encounter_queue_dir).resolve()),
        ]
        for profile in encounter_profile_filters:
            encounter_queue_command.extend(["--encounter-profile", profile])
        run_step("Build Combat Encounter Review Queue", encounter_queue_command)
        encounter_queue_ran = True

    live_capture_encounter_queue_ran = False
    if not args.skip_live_capture_encounter_queue_refresh and live_capture_encounter_queue_script.exists():
        live_capture_queue_command = [
            sys.executable,
            str(live_capture_encounter_queue_script),
            "--capture-dir",
            str(DEFAULT_CAPTURED_STATE_DIR.resolve()),
            "--output-dir",
            str(Path(args.live_capture_encounter_queue_dir).resolve()),
        ]
        for profile in encounter_profile_filters:
            live_capture_queue_command.extend(["--encounter-profile", profile])
        run_step("Build Live Capture Encounter Review Queue", live_capture_queue_command)
        live_capture_encounter_queue_ran = True

    repair_benchmark_ran = False
    if (
        teacher_eval_ran
        and not args.skip_repair_benchmark_refresh
        and repair_benchmark_script.exists()
    ):
        repair_command = [
            sys.executable,
            str(repair_benchmark_script),
            "--input",
            str(transition_output),
            "--eval-report",
            str(Path(args.teacher_eval_report_json).resolve()),
            "--output-dir",
            str(Path(args.repair_benchmark_dir).resolve()),
            "--exclude-benchmark-dir",
            str(benchmark_dir),
        ]
        if str(args.repair_report_json).strip():
            repair_command.extend(["--report-json", str(Path(args.repair_report_json).resolve())])
        if str(args.repair_report_md).strip():
            repair_command.extend(["--report-md", str(Path(args.repair_report_md).resolve())])
        for tag in list(args.repair_focus_tag or []):
            if str(tag).strip():
                repair_command.extend(["--focus-tag", str(tag).strip()])
        run_step("Build Combat Teacher Repair Benchmarks", repair_command)
        repair_benchmark_ran = True

    repair_queue_ran = False
    if (
        repair_benchmark_ran
        and not args.skip_repair_queue_refresh
        and repair_queue_script.exists()
    ):
        run_step(
            "Build Combat Teacher Repair Queue",
            [
                sys.executable,
                str(repair_queue_script),
                "--benchmark-dir",
                str(Path(args.repair_benchmark_dir).resolve()),
                "--output-dir",
                str(Path(args.repair_queue_dir).resolve()),
            ],
        )
        repair_queue_ran = True

    repair_progress_ran = False
    repair_queue_json = Path(args.repair_queue_dir).resolve() / "latest_queue.json"
    if repair_progress_script.exists() and teacher_eval_ran and repair_queue_json.exists():
        progress_command = [
            sys.executable,
            str(repair_progress_script),
            "--queue-file",
            str(repair_queue_json),
            "--benchmark-dir",
            str(benchmark_dir),
            "--repair-benchmark-dir",
            str(Path(args.repair_benchmark_dir).resolve()),
            "--teacher-eval-report",
            str(Path(args.teacher_eval_report_json).resolve()),
            "--training-labels",
            str(teacher_output.with_name(f"{teacher_output.stem}_training.jsonl")),
        ]
        if str(args.repair_progress_report_json).strip():
            progress_command.extend(["--output-json", str(Path(args.repair_progress_report_json).resolve())])
        if str(args.repair_progress_report_md).strip():
            progress_command.extend(["--output-md", str(Path(args.repair_progress_report_md).resolve())])
        run_step("Summarize Combat Teacher Repair Progress", progress_command)
        repair_progress_ran = True

    if not args.skip_asset_audit:
        audit_command = [
            sys.executable,
            str(audit_teacher_assets_script),
            "--transition-input",
            str(transition_output),
            "--teacher-input",
            str(teacher_output),
            "--benchmark-dir",
            str(benchmark_dir),
            "--training-ready-min-transition-rows",
            str(int(args.training_ready_min_transition_rows)),
            "--training-ready-min-teacher-label-rows",
            str(int(args.training_ready_min_teacher_label_rows)),
            "--training-ready-min-benchmarks",
            str(int(args.training_ready_min_benchmarks)),
        ]
        for session_path in list(dict.fromkeys(session_inputs)):
            audit_command.extend(["--session", str(session_path)])
        if args.latest_only:
            audit_command.append("--latest-only")
        if str(args.audit_report_json).strip():
            audit_command.extend(["--report-json", str(Path(args.audit_report_json).resolve())])
        if str(args.audit_report_md).strip():
            audit_command.extend(["--report-md", str(Path(args.audit_report_md).resolve())])
        run_step("Audit Combat Teacher Assets", audit_command)

    transition_summary = load_transition_summary(transition_output)
    benchmark_count = count_json_files(benchmark_dir)
    teacher_label_count = count_jsonl_rows(teacher_output)
    transition_ready = transition_summary["combat_rows"] >= int(args.training_ready_min_transition_rows)
    benchmark_ready = benchmark_count >= int(args.training_ready_min_benchmarks)
    teacher_ready = teacher_label_count >= int(args.training_ready_min_teacher_label_rows)
    training_ready = transition_ready and benchmark_ready and teacher_ready

    print("\nRefresh complete.")
    if args.rebuild_sessions_from_captured:
        print(f"Session output dir: {session_output_dir}")
        print(f"Stale sessions removed: {removed_sessions}")
    print(f"Transition dataset: {transition_output}")
    print(f"Transition rows: {transition_summary['rows']}")
    print(f"Combat transition rows: {transition_summary['combat_rows']}")
    print(f"Benchmark dir: {benchmark_dir}")
    print(f"Benchmarks present: {benchmark_count}")
    print(f"Stale benchmarks removed: {removed_benchmarks}")
    print(f"Teacher labels: {teacher_output}")
    print(f"Teacher label rows: {teacher_label_count}")
    if teacher_eval_ran and str(args.teacher_eval_report_json).strip():
        print(f"Teacher eval JSON report: {Path(args.teacher_eval_report_json).resolve()}")
    if encounter_benchmark_ran or encounter_benchmark_count > 0:
        print(f"Encounter benchmark dir: {encounter_benchmark_dir}")
        print(f"Encounter benchmarks present: {encounter_benchmark_count}")
        if encounter_eval_ran and str(args.encounter_eval_report_json).strip():
            print(f"Encounter eval JSON report: {Path(args.encounter_eval_report_json).resolve()}")
    if encounter_queue_ran:
        encounter_queue_dir = Path(args.encounter_queue_dir).resolve()
        encounter_queue_json = encounter_queue_dir / "latest_queue.json"
        encounter_queue_md = encounter_queue_dir / "latest_queue.md"
        print(f"Encounter queue dir: {encounter_queue_dir}")
        print(f"Encounter queue JSON: {encounter_queue_json}")
        print(f"Encounter queue Markdown: {encounter_queue_md}")
        print(
            "Encounter queue review command: "
            f"{sys.executable} {SCRIPTS_DIR / 'label_live_coach_queue.py'} "
            f"--queue-file {encounter_queue_json}"
        )
        print(
            "Encounter queue apply command: "
            f"{sys.executable} {SCRIPTS_DIR / 'apply_combat_teacher_repair_queue.py'} "
            f"--queue-file {encounter_queue_json}"
        )
    if live_capture_encounter_queue_ran:
        live_capture_queue_dir = Path(args.live_capture_encounter_queue_dir).resolve()
        live_capture_queue_json = live_capture_queue_dir / "latest_queue.json"
        live_capture_queue_md = live_capture_queue_dir / "latest_queue.md"
        print(f"Live capture encounter queue dir: {live_capture_queue_dir}")
        print(f"Live capture encounter queue JSON: {live_capture_queue_json}")
        print(f"Live capture encounter queue Markdown: {live_capture_queue_md}")
        print(
            "Live capture encounter review command: "
            f"{sys.executable} {SCRIPTS_DIR / 'label_live_coach_queue.py'} "
            f"--queue-file {live_capture_queue_json}"
        )
        if (SCRIPTS_DIR / "apply_live_capture_encounter_queue.py").exists():
            print(
                "Live capture encounter apply command: "
                f"{sys.executable} {SCRIPTS_DIR / 'apply_live_capture_encounter_queue.py'} "
                f"--queue-file {live_capture_queue_json} --refresh-after-apply"
            )
    if repair_benchmark_ran:
        print(f"Repair benchmark dir: {Path(args.repair_benchmark_dir).resolve()}")
        if str(args.repair_report_json).strip():
            print(f"Repair benchmark JSON report: {Path(args.repair_report_json).resolve()}")
        if str(args.repair_report_md).strip():
            print(f"Repair benchmark Markdown report: {Path(args.repair_report_md).resolve()}")
    if repair_queue_ran:
        repair_queue_dir = Path(args.repair_queue_dir).resolve()
        repair_queue_md = repair_queue_dir / "latest_queue.md"
        print(f"Repair queue dir: {repair_queue_dir}")
        print(f"Repair queue JSON: {repair_queue_json}")
        print(f"Repair queue Markdown: {repair_queue_md}")
        print(
            "Repair queue review command: "
            f"{sys.executable} {SCRIPTS_DIR / 'label_live_coach_queue.py'} "
            f"--queue-file {repair_queue_json}"
        )
        print(
            "Repair queue apply command: "
            f"{sys.executable} {SCRIPTS_DIR / 'apply_combat_teacher_repair_queue.py'} "
            f"--queue-file {repair_queue_json} --refresh-after-apply"
        )
    if repair_progress_ran:
        if str(args.repair_progress_report_json).strip():
            print(f"Repair progress JSON report: {Path(args.repair_progress_report_json).resolve()}")
        if str(args.repair_progress_report_md).strip():
            print(f"Repair progress Markdown report: {Path(args.repair_progress_report_md).resolve()}")
    if not args.skip_asset_audit:
        if str(args.audit_report_json).strip():
            print(f"Audit JSON report: {Path(args.audit_report_json).resolve()}")
        if str(args.audit_report_md).strip():
            print(f"Audit Markdown report: {Path(args.audit_report_md).resolve()}")
    print("Training readiness:")
    print(
        "  - transition rows: "
        f"{transition_summary['combat_rows']}/{int(args.training_ready_min_transition_rows)} "
        f"ready={transition_ready}"
    )
    print(
        "  - benchmarks: "
        f"{benchmark_count}/{int(args.training_ready_min_benchmarks)} "
        f"ready={benchmark_ready}"
    )
    print(
        "  - teacher labels: "
        f"{teacher_label_count}/{int(args.training_ready_min_teacher_label_rows)} "
        f"ready={teacher_ready}"
    )
    print(f"Assets training-ready: {training_ready}")
    if not training_ready:
        print(
            "Warning: current teacher/transition assets are still below the conservative "
            "training-ready floor and should be treated as evaluation/debug assets first."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
