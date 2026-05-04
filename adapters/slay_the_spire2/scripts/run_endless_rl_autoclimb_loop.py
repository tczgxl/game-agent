from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ADAPTER_DIR.parent.parent
DEFAULT_CAPTURE_ROOT = ADAPTER_DIR / "fixtures" / "captured" / "live_training_runs"
LIVE_TRAINING_LOOP_SCRIPT = SCRIPTS_DIR / "run_live_training_loop.py"
REFRESH_PIPELINE_SCRIPT = SCRIPTS_DIR / "refresh_combat_rl_pipeline.py"
OUTCOME_DASHBOARD_SCRIPT = SCRIPTS_DIR / "render_combat_outcome_dashboard.py"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import AUTO_CLIMB_LOOP_DIR


DEFAULT_LOOP_ROOT = AUTO_CLIMB_LOOP_DIR


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run STS2 live autoplay one run at a time, keep capturing data, and periodically refresh the combat RL policy."
        )
    )
    parser.add_argument(
        "--loop-root",
        default=str(DEFAULT_LOOP_ROOT),
        help="Directory used to store this loop session's summaries and per-run outputs.",
    )
    parser.add_argument(
        "--loop-name",
        default="",
        help="Optional fixed loop session name. Defaults to auto_loop_YYYYMMDD_HHMMSS.",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=0,
        help="How many runs to execute. Use 0 for an endless unattended loop.",
    )
    parser.add_argument(
        "--train-every",
        type=int,
        default=5,
        help="Refresh and retrain the combat policy every N finished runs. Use 0 to disable auto-refresh training.",
    )
    parser.add_argument(
        "--sleep-between-runs",
        type=float,
        default=2.0,
        help="Seconds to wait between run iterations.",
    )
    parser.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=3,
        help="Stop the unattended loop after this many consecutive failed run iterations.",
    )
    parser.add_argument(
        "--combat-mode",
        choices=("local", "rl", "teacher", "hybrid"),
        default="hybrid",
        help="Combat planner mode forwarded to run_live_training_loop.py.",
    )
    parser.add_argument(
        "--policy-kind",
        choices=("linear", "mlp"),
        default="linear",
        help="Policy family used during periodic refresh training.",
    )
    parser.add_argument(
        "--combat-policy",
        default="",
        help="Optional explicit runtime combat policy path forwarded to the live training loop.",
    )
    parser.add_argument(
        "--autoplayer-max-steps",
        type=int,
        default=0,
        help="Optional hard action cap per autoplay run. 0 means unlimited.",
    )
    parser.add_argument(
        "--autoplayer-ignore-unsupported",
        action="store_true",
        help="Forward --ignore-unsupported to the live autoplay run.",
    )
    parser.add_argument(
        "--capture-all-scenes",
        action="store_true",
        help="Forward --capture-all-scenes to the live training loop.",
    )
    parser.add_argument(
        "--promote-policy",
        action="store_true",
        help="Promote the refreshed candidate policy into the runtime policy on training rounds.",
    )
    parser.add_argument(
        "--focus-encounter",
        action="append",
        default=[],
        help="Encounter profile id or encounter signature to emphasize during refresh training. Can be repeated.",
    )
    parser.add_argument(
        "--run-loop-arg",
        action="append",
        default=[],
        help="Raw extra argument forwarded to run_live_training_loop.py. Can be repeated.",
    )
    parser.add_argument(
        "--refresh-arg",
        action="append",
        default=[],
        help="Raw extra argument forwarded to refresh_combat_rl_pipeline.py. Can be repeated.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the composed commands without executing them.",
    )
    return parser.parse_args()


def quote_command(command: list[str]) -> str:
    return subprocess.list2cmdline([str(item) for item in command])


def ensure_directory(path: Path, *, dry_run: bool) -> None:
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def run_command(command: list[str], *, title: str, dry_run: bool) -> int:
    print("")
    print(f"== {title} ==")
    print("Command:", quote_command(command), flush=True)
    if dry_run:
        return 0
    process = subprocess.run(command)
    return int(process.returncode or 0)


def build_live_run_command(
    args: argparse.Namespace,
    *,
    loop_dir: Path,
    run_name: str,
) -> tuple[list[str], Path]:
    run_root = loop_dir / "live_training_runs"
    summary_path = run_root / run_name / "run_summary.json"
    command = [
        sys.executable,
        str(LIVE_TRAINING_LOOP_SCRIPT),
        "--run-root",
        str(run_root),
        "--capture-root",
        str(DEFAULT_CAPTURE_ROOT),
        "--run-name",
        run_name,
        "--skip-train",
        "--combat-mode",
        args.combat_mode,
        "--policy-kind",
        args.policy_kind,
        "--capture-tag",
        "auto_climb_loop",
        "--capture-tag",
        str(loop_dir.name),
    ]
    if args.capture_all_scenes:
        command.append("--capture-all-scenes")
    if args.autoplayer_ignore_unsupported:
        command.append("--autoplayer-ignore-unsupported")
    if int(args.autoplayer_max_steps) > 0:
        command.extend(["--autoplayer-max-steps", str(int(args.autoplayer_max_steps))])
    if str(args.combat_policy or "").strip():
        command.extend(["--combat-policy", str(Path(args.combat_policy).resolve())])
    for raw_arg in list(args.run_loop_arg or []):
        text = str(raw_arg or "").strip()
        if text:
            command.append(text)
    return command, summary_path


def build_refresh_command(args: argparse.Namespace) -> list[str]:
    command = [
        sys.executable,
        str(REFRESH_PIPELINE_SCRIPT),
        "--dataset-profile",
        "hybrid",
        "--policy-kind",
        args.policy_kind,
    ]
    if args.promote_policy:
        command.append("--promote-policy")
    for encounter in list(args.focus_encounter or []):
        if str(encounter).strip():
            command.extend(["--focus-encounter", str(encounter)])
    for raw_arg in list(args.refresh_arg or []):
        text = str(raw_arg or "").strip()
        if text:
            command.append(text)
    return command


def build_outcome_dashboard_command(loop_dir: Path) -> tuple[list[str], Path]:
    output_dir = loop_dir / "eval_report" / "combat_outcome_dashboard"
    command = [
        sys.executable,
        str(OUTCOME_DASHBOARD_SCRIPT),
        "--input",
        str((loop_dir / "live_training_runs").resolve()),
        "--output-dir",
        str(output_dir.resolve()),
        "--title",
        f"STS2 Auto Climb Outcome Dashboard - {loop_dir.name}",
    ]
    return command, output_dir


def summarize_live_run(summary_path: Path) -> dict[str, Any]:
    payload = load_json(summary_path)
    transition_summary = payload.get("transition_summary", {}) if isinstance(payload.get("transition_summary"), dict) else {}
    teacher_summary = payload.get("teacher_summary", {}) if isinstance(payload.get("teacher_summary"), dict) else {}
    rl_summary = payload.get("rl_summary", {}) if isinstance(payload.get("rl_summary"), dict) else {}
    high_disagreement_summary = payload.get("high_disagreement_summary", {}) if isinstance(payload.get("high_disagreement_summary"), dict) else {}
    return {
        "summary_path": str(summary_path),
        "autoplay_return_code": payload.get("autoplay_return_code"),
        "capture_file_count": payload.get("capture_file_count"),
        "transition_rows": transition_summary.get("rows_written"),
        "complete_encounters": transition_summary.get("complete_encounter_count"),
        "teacher_labels": teacher_summary.get("teacher_labels_written"),
        "teacher_match_rate": teacher_summary.get("teacher_match_rate"),
        "rl_sample_rows": rl_summary.get("rl_sample_rows"),
        "high_disagreement_items": high_disagreement_summary.get("item_count"),
        "high_disagreement_queue": high_disagreement_summary.get("queue_file"),
    }


def main() -> int:
    args = parse_args()
    loop_name = str(args.loop_name or "").strip() or f"auto_loop_{timestamp_slug()}"
    loop_dir = Path(args.loop_root).resolve() / loop_name
    ensure_directory(loop_dir, dry_run=bool(args.dry_run))
    ensure_directory(loop_dir / "live_training_runs", dry_run=bool(args.dry_run))

    session_summary_path = loop_dir / "loop_summary.json"
    session_summary: dict[str, Any] = {
        "loop_name": loop_name,
        "loop_dir": str(loop_dir),
        "outcome_dashboard_dir": str((loop_dir / "eval_report" / "combat_outcome_dashboard").resolve()),
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "iterations_limit": int(args.iterations),
        "train_every": int(args.train_every),
        "combat_mode": args.combat_mode,
        "policy_kind": args.policy_kind,
        "promote_policy": bool(args.promote_policy),
        "runs": [],
        "refresh_runs": [],
    }

    consecutive_failures = 0
    iteration = 0
    try:
        while True:
            iteration += 1
            if int(args.iterations) > 0 and iteration > int(args.iterations):
                break

            run_name = f"run_{iteration:04d}_{timestamp_slug()}"
            live_run_command, summary_path = build_live_run_command(
                args,
                loop_dir=loop_dir,
                run_name=run_name,
            )
            live_return_code = run_command(
                live_run_command,
                title=f"Live Run {iteration}",
                dry_run=bool(args.dry_run),
            )
            run_summary = summarize_live_run(summary_path)
            run_entry = {
                "iteration": iteration,
                "run_name": run_name,
                "return_code": live_return_code,
                "finished_at": datetime.now().isoformat(timespec="seconds"),
                "summary": run_summary,
            }
            session_summary["runs"].append(run_entry)

            autoplay_return_code = run_summary.get("autoplay_return_code")
            capture_file_count = run_summary.get("capture_file_count")
            run_failed = bool(live_return_code) or bool(autoplay_return_code) or not capture_file_count
            if run_failed:
                consecutive_failures += 1
                print(
                    f"Run {iteration} flagged as failed. consecutive_failures={consecutive_failures}",
                    flush=True,
                )
            else:
                consecutive_failures = 0

            should_refresh = (
                int(args.train_every) > 0
                and iteration % int(args.train_every) == 0
            )
            if should_refresh:
                refresh_command = build_refresh_command(args)
                refresh_return_code = run_command(
                    refresh_command,
                    title=f"Refresh Policy After Run {iteration}",
                    dry_run=bool(args.dry_run),
                )
                session_summary["refresh_runs"].append(
                    {
                        "after_iteration": iteration,
                        "return_code": refresh_return_code,
                        "finished_at": datetime.now().isoformat(timespec="seconds"),
                        "command": quote_command(refresh_command),
                    }
                )
                if refresh_return_code != 0:
                    consecutive_failures += 1
                    print(
                        f"Refresh after run {iteration} failed. consecutive_failures={consecutive_failures}",
                        flush=True,
                    )

            if OUTCOME_DASHBOARD_SCRIPT.exists():
                dashboard_command, dashboard_dir = build_outcome_dashboard_command(loop_dir)
                dashboard_return_code = run_command(
                    dashboard_command,
                    title=f"Update Outcome Dashboard After Run {iteration}",
                    dry_run=bool(args.dry_run),
                )
                session_summary["outcome_dashboard"] = {
                    "output_dir": str(dashboard_dir.resolve()),
                    "svg_file": str((dashboard_dir / "latest.svg").resolve()),
                    "html_file": str((dashboard_dir / "index.html").resolve()),
                    "return_code": dashboard_return_code,
                }

            if not args.dry_run:
                session_summary["updated_at"] = datetime.now().isoformat(timespec="seconds")
                session_summary_path.write_text(
                    json.dumps(session_summary, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

            if consecutive_failures >= max(1, int(args.max_consecutive_failures)):
                print(
                    f"Stopping auto-climb loop after {consecutive_failures} consecutive failed iterations.",
                    flush=True,
                )
                session_summary["stopped_reason"] = "max_consecutive_failures"
                break

            sleep_seconds = max(0.0, float(args.sleep_between_runs))
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)
    except KeyboardInterrupt:
        session_summary["stopped_reason"] = "keyboard_interrupt"
        if not args.dry_run:
            session_summary_path.write_text(
                json.dumps(session_summary, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return 130

    session_summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    if not args.dry_run:
        session_summary_path.write_text(
            json.dumps(session_summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print("")
    print("Auto-climb loop finished.")
    print(f"loop_dir={loop_dir}")
    print(f"loop_summary={session_summary_path}")
    if isinstance(session_summary.get("outcome_dashboard"), dict):
        print(f"outcome_dashboard_svg={session_summary['outcome_dashboard'].get('svg_file', '')}")
        print(f"outcome_dashboard_html={session_summary['outcome_dashboard'].get('html_file', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
