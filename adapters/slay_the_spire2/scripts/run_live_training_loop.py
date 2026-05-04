from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
CAPTURED_ROOT = ADAPTER_DIR / "fixtures" / "captured"
DEFAULT_CAPTURE_ROOT = CAPTURED_ROOT / "live_training_runs"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import (
    COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS,
    COMBAT_LINEAR_POLICY,
    COMBAT_MLP_POLICY,
    COMBAT_POLICY_ROUTER,
    COMBAT_RL_DATASET,
    COMBAT_TEACHER_LABELS,
    COMBAT_TEACHER_TRAINING_LABELS,
    COMBAT_ENCOUNTER_TRAINING_LABELS,
    HIGH_DISAGREEMENT_QUEUE_DIR,
    LIVE_TRAINING_BACKUP_DIR,
    LIVE_TRAINING_CANDIDATE_POLICY_DIR,
    LIVE_TRAINING_DATASET_DIR,
    LIVE_TRAINING_EVAL_REPORT_DIR,
    LIVE_TRAINING_RUN_SUMMARY_DIR,
)

DEFAULT_RUN_ROOT = LIVE_TRAINING_RUN_SUMMARY_DIR
DEFAULT_DATASET_OUTPUT = COMBAT_RL_DATASET
DEFAULT_RUNTIME_TEACHER_LABELS = COMBAT_TEACHER_LABELS
DEFAULT_RUNTIME_TRAINING_SAFE_TEACHER_LABELS = COMBAT_TEACHER_TRAINING_LABELS
DEFAULT_REVIEWED_ENCOUNTER_TRAINING_LABELS = COMBAT_ENCOUNTER_TRAINING_LABELS
DEFAULT_HIGH_DISAGREEMENT_QUEUE_DIR = HIGH_DISAGREEMENT_QUEUE_DIR
DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS = COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS
DEFAULT_LINEAR_POLICY = COMBAT_LINEAR_POLICY
DEFAULT_MLP_POLICY = COMBAT_MLP_POLICY
DEFAULT_ROUTER_POLICY = COMBAT_POLICY_ROUTER

COACH_SCRIPT = SCRIPTS_DIR / "live_combat_coach.py"
AUTOPLAYER_SCRIPT = SCRIPTS_DIR / "run_live_autoplayer.py"
RECORD_TRANSITIONS_SCRIPT = SCRIPTS_DIR / "record_combat_transitions.py"
EXPORT_TRANSITIONS_SCRIPT = SCRIPTS_DIR / "export_combat_transition_dataset.py"
EXPORT_TEACHER_LABELS_SCRIPT = SCRIPTS_DIR / "export_combat_teacher_labels.py"
EXPORT_RL_SAMPLES_SCRIPT = SCRIPTS_DIR / "export_combat_rl_samples.py"
BUILD_HIGH_DISAGREEMENT_QUEUE_SCRIPT = SCRIPTS_DIR / "build_combat_high_disagreement_review_queue.py"
TRAIN_LINEAR_SCRIPT = SCRIPTS_DIR / "train_combat_linear_ranker.py"
TRAIN_MLP_SCRIPT = SCRIPTS_DIR / "train_combat_mlp_ranker.py"
OUTCOME_DASHBOARD_SCRIPT = SCRIPTS_DIR / "render_combat_outcome_dashboard.py"
EVAL_POLICY_SCRIPT = SCRIPTS_DIR / "evaluate_combat_rl_policy.py"
SMOKE_POLICY_SCRIPT = SCRIPTS_DIR / "smoke_fast_decisions.py"

DEFAULT_PROMOTION_MIN_EVAL_ROWS = 128
DEFAULT_PROMOTION_MIN_ACCURACY = 0.55
DEFAULT_PROMOTION_MIN_PAIRWISE_ACCURACY = 0.65


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def default_policy_output_path(policy_kind: str) -> Path:
    normalized = str(policy_kind or "").strip().lower()
    if normalized == "linear":
        return DEFAULT_LINEAR_POLICY.resolve()
    return DEFAULT_MLP_POLICY.resolve()


def default_candidate_policy_output_path(policy_kind: str, run_name: str) -> Path:
    runtime_policy = default_policy_output_path(policy_kind)
    return (LIVE_TRAINING_CANDIDATE_POLICY_DIR / run_name / f"{runtime_policy.stem}_candidate{runtime_policy.suffix}").resolve()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run a full STS2 live loop: auto-capture actionable scenes, autoplay the run, "
            "export combat datasets, train a candidate combat policy, validate it, and only then promote it."
        )
    )
    parser.add_argument(
        "--combat-mode",
        choices=("local", "rl", "teacher", "hybrid"),
        default="hybrid",
        help="Combat planner mode forwarded to run_live_autoplayer.py.",
    )
    parser.add_argument("--coach-poll-seconds", type=float, default=0.8, help="Polling interval for live_combat_coach.py.")
    parser.add_argument(
        "--terminal-capture-grace-seconds",
        type=float,
        default=1.8,
        help="How long to keep the live coach running after autoplay stops so terminal screens can still be captured.",
    )
    parser.add_argument("--autoplayer-poll-seconds", type=float, default=0.6, help="Polling interval for run_live_autoplayer.py.")
    parser.add_argument("--post-action-timeout", type=float, default=2.0, help="Post-action wait forwarded to run_live_autoplayer.py.")
    parser.add_argument("--repeat-guard-seconds", type=float, default=1.2, help="Repeat guard forwarded to run_live_autoplayer.py.")
    parser.add_argument("--autoplayer-max-steps", type=int, default=0, help="Optional autoplay hard step cap. 0 means unlimited.")
    parser.add_argument("--autoplayer-ignore-unsupported", action="store_true", help="Keep polling instead of stopping immediately on unsupported screens.")
    parser.add_argument(
        "--combat-policy",
        default="",
        help=(
            "Optional autoplay RL combat policy path. If omitted, this script prefers the encounter-aware "
            "router policy when present, then falls back to the chosen policy-kind runtime file."
        ),
    )
    parser.add_argument("--combat-policy-min-confidence", type=float, default=0.65, help="Minimum confidence required before the autoplay RL combat step is accepted.")
    parser.add_argument("--combat-teacher-max-candidates", type=int, default=6, help="How many root combat candidates the teacher rollout may expand.")
    parser.add_argument("--combat-teacher-min-preview-confidence", type=float, default=0.72, help="Teacher rollout actions below this preview confidence are rejected back to RL/local fallback.")
    parser.add_argument("--combat-teacher-max-uncertainty", type=float, default=0.4, help="Teacher rollout actions above this uncertainty are rejected back to RL/local fallback.")
    parser.add_argument("--capture-tag", action="append", default=[], help="Extra capture tag forwarded to live_combat_coach.py. Can be repeated.")
    parser.add_argument("--capture-all-scenes", action="store_true", help="Capture all actionable scenes instead of combat-only captures.")
    parser.add_argument("--run-root", default=str(DEFAULT_RUN_ROOT), help="Directory that stores this script's run summaries, per-run sessions, and backups.")
    parser.add_argument("--capture-root", default=str(DEFAULT_CAPTURE_ROOT), help="Default root used to place this run's captured live states.")
    parser.add_argument("--run-name", default="", help="Optional fixed run name. Defaults to run_YYYYMMDD_HHMMSS.")
    parser.add_argument("--capture-dir", default="", help="Optional explicit capture directory. Defaults to <capture-root>/<run-name>/.")
    parser.add_argument("--session-output-dir", default="", help="Optional explicit transition session directory. Defaults to <run-root>/<run-name>/transition_sessions/.")
    parser.add_argument("--transition-output", default="", help="Optional explicit combat_transition_dataset output path. Defaults to <run-root>/<run-name>/combat_transition_dataset.jsonl.")
    parser.add_argument("--teacher-label-output", default="", help="Optional explicit combat_teacher_labels output path. Defaults to <run-root>/<run-name>/combat_teacher_labels.jsonl.")
    parser.add_argument("--dataset-output", default=str(DEFAULT_DATASET_OUTPUT), help="Exported combat RL sample JSONL path used by the trainer.")
    parser.add_argument("--teacher-min-confidence", type=float, default=0.6, help="Minimum inferred-action confidence required before exporting teacher labels.")
    parser.add_argument(
        "--skip-high-disagreement-queue",
        action="store_true",
        help="Skip building the adapter runtime combat_high_disagreement_review_queue/latest_queue.json file after transition export.",
    )
    parser.add_argument(
        "--high-disagreement-output-dir",
        default=str(DEFAULT_HIGH_DISAGREEMENT_QUEUE_DIR),
        help="Output directory for the auto-built high-disagreement combat review queue.",
    )
    parser.add_argument(
        "--high-disagreement-max-items",
        type=int,
        default=40,
        help="Maximum number of prioritized high-disagreement queue items to write.",
    )
    parser.add_argument(
        "--high-disagreement-per-encounter-limit",
        type=int,
        default=16,
        help="Maximum number of high-disagreement queue items kept per encounter signature.",
    )
    parser.add_argument(
        "--high-disagreement-include-routine",
        action="store_true",
        help="Also keep routine non-disagreement rows in the generated high-disagreement queue.",
    )
    parser.add_argument("--skip-postprocess", action="store_true", help="Only run live capture + autoplay. Skip transition export, dataset export, and training.")
    parser.add_argument("--skip-train", action="store_true", help="Run exports but skip policy training.")
    parser.add_argument("--skip-smoke-fixtures", action="store_true", help="Do not include the built-in smoke fixture during RL sample export.")
    parser.add_argument("--skip-global-captured", action="store_true", help="Do not include the global fixtures/captured corpus during RL sample export.")
    parser.add_argument(
        "--full-dataset-rebuild",
        action="store_true",
        help=(
            "Force RL sample export to rescan the full fixtures/captured corpus instead of incrementally "
            "merging the existing dataset output."
        ),
    )
    parser.add_argument("--skip-latest-label-queue", action="store_true", help="Do not merge the adapter runtime live_coach_label_queue/latest_queue.json file into RL sample export.")
    parser.add_argument("--extra-label-queue", action="append", default=[], help="Extra labeled queue JSON/JSONL path or directory to merge into RL sample export. Can be repeated.")
    parser.add_argument("--extra-teacher-labels", action="append", default=[], help="Extra combat_teacher_label JSON/JSONL path or directory to merge into RL sample export. Can be repeated.")
    parser.add_argument(
        "--skip-reviewed-encounter-labels",
        action="store_true",
        help="Do not auto-merge the adapter runtime combat_live_capture_encounter_labels_training.jsonl file into RL sample export.",
    )
    parser.add_argument(
        "--skip-high-disagreement-reviewed-labels",
        action="store_true",
        help="Do not auto-merge the adapter runtime combat_high_disagreement_review_labels.jsonl file into RL sample export.",
    )
    parser.add_argument(
        "--skip-training-safe-teacher-labels",
        action="store_true",
        help="Do not auto-merge the adapter runtime combat_teacher_labels_training.jsonl file into RL sample export.",
    )
    parser.add_argument(
        "--include-raw-runtime-teacher-labels",
        action="store_true",
        help="Also merge the adapter runtime combat_teacher_labels.jsonl file directly. Off by default because this file is not benchmark-gated.",
    )
    parser.add_argument(
        "--include-current-run-teacher-labels",
        action="store_true",
        help="Also merge the current run's freshly exported teacher labels directly. Off by default because they are not benchmark-gated.",
    )
    parser.add_argument(
        "--policy-kind",
        choices=("linear", "mlp"),
        default="mlp",
        help="Policy trainer to use. Defaults to mlp so the refreshed runtime policy matches current autoplay defaults.",
    )
    parser.add_argument(
        "--policy-output",
        default="",
        help=(
            "Optional explicit candidate policy output path. "
            "Defaults to a per-run *_candidate.json artifact under the run directory."
        ),
    )
    parser.add_argument(
        "--runtime-policy-output",
        default="",
        help=(
            "Optional explicit live runtime policy target used for post-validation promotion. "
            "Defaults to the chosen runtime policy file for --policy-kind."
        ),
    )
    parser.add_argument("--policy-min-samples", type=int, default=128, help="Minimum usable rows required by the trainer.")
    parser.add_argument("--policy-min-play-card-samples", type=int, default=64, help="Minimum usable rows whose teacher action is play_card.")
    parser.add_argument("--allow-small-dataset", action="store_true", help="Allow training to continue even when dataset-health floors are missed.")
    parser.add_argument("--skip-eval", action="store_true", help="Skip offline evaluation of the trained candidate policy.")
    parser.add_argument("--skip-smoke-validation", action="store_true", help="Skip smoke validation of the trained candidate policy.")
    parser.add_argument("--smoke-force-rl", action="store_true", help="Also run smoke validation with STS2_RL_MIN_CONFIDENCE=0 to force the RL path.")
    parser.add_argument("--skip-promote", action="store_true", help="Keep the trained candidate artifact but do not copy it into the live runtime policy path.")
    parser.add_argument("--promotion-min-eval-rows", type=int, default=DEFAULT_PROMOTION_MIN_EVAL_ROWS, help="Minimum offline-eval rows required before promotion.")
    parser.add_argument("--promotion-min-accuracy", type=float, default=DEFAULT_PROMOTION_MIN_ACCURACY, help="Minimum offline-eval accuracy required before promotion.")
    parser.add_argument("--promotion-min-pairwise-accuracy", type=float, default=DEFAULT_PROMOTION_MIN_PAIRWISE_ACCURACY, help="Minimum offline-eval pairwise accuracy required before promotion.")
    parser.add_argument("--teacher-label-weight", type=float, default=16.0, help="Training weight for rows whose teacher_source=teacher_label_asset.")
    parser.add_argument("--local-teacher-weight", type=float, default=0.25, help="Training weight for rows whose teacher_source=local_teacher.")
    parser.add_argument("--manual-label-weight", type=float, default=12.0, help="Training weight for rows whose teacher_source=manual_label_queue.")
    parser.add_argument("--focus-encounter", action="append", default=[], help="Encounter profile id or encounter signature to emphasize during training. Can be repeated.")
    parser.add_argument("--focus-encounter-weight", type=float, default=3.0, help="Additional multiplier for rows matching --focus-encounter.")
    parser.add_argument("--low-hp-loss-threshold", type=float, default=0.12, help="Rows at or below this normalized HP loss are treated as high-value lines.")
    parser.add_argument("--low-hp-loss-weight", type=float, default=2.0, help="Multiplier for rows whose normalized HP loss is at or below --low-hp-loss-threshold.")
    parser.add_argument("--high-hp-loss-threshold", type=float, default=0.30, help="Rows at or above this normalized HP loss are treated as poor trades.")
    parser.add_argument("--high-hp-loss-weight", type=float, default=0.6, help="Multiplier for rows whose normalized HP loss is at or above --high-hp-loss-threshold.")
    parser.add_argument("--train-arg", action="append", default=[], help="Raw extra argument passed through to the selected trainer. Example: --train-arg=--epochs --train-arg=900")
    parser.add_argument("--dry-run", action="store_true", help="Print the composed commands and planned paths without running them.")
    return parser.parse_args()


def quote_command(command: list[str]) -> str:
    return subprocess.list2cmdline([str(item) for item in command])


def print_stage(title: str) -> None:
    print("")
    print(f"== {title} ==")
    sys.stdout.flush()


def ensure_directory(path: Path, *, dry_run: bool) -> None:
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)


def path_is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


class PipelineGateError(RuntimeError):
    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def update_stage(summary: dict[str, Any], stage_key: str, *, status: str, **fields: Any) -> dict[str, Any]:
    stages = summary.setdefault("stages", {})
    stage = dict(stages.get(stage_key, {}) or {})
    stage["status"] = status
    for key, value in fields.items():
        if value is not None:
            stage[key] = value
    stages[stage_key] = stage
    return stage


def run_tracked_batch_command(
    summary: dict[str, Any],
    stage_key: str,
    command: list[str],
    *,
    title: str,
    dry_run: bool,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    quoted_command = quote_command(command)
    update_stage(
        summary,
        stage_key,
        status="dry_run" if dry_run else "running",
        title=title,
        command=quoted_command,
    )
    try:
        result = run_batch_command(command, title=title, dry_run=dry_run, env=env)
    except subprocess.CalledProcessError as error:
        failed_command = quote_command([str(item) for item in list(error.cmd or command)])
        update_stage(
            summary,
            stage_key,
            status="failed",
            title=title,
            command=failed_command,
            return_code=int(error.returncode or 1),
        )
        raise
    update_stage(
        summary,
        stage_key,
        status="dry_run" if dry_run else "succeeded",
        title=title,
        command=quoted_command,
    )
    return result


def restore_policy_from_backup(backup_path: Path, policy_output: Path, *, dry_run: bool) -> None:
    if dry_run or not backup_path.is_file():
        return
    policy_output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_path, policy_output)


def evaluate_rl_dataset_gate(
    rl_summary: dict[str, Any],
    *,
    min_samples: int,
    min_play_card_samples: int,
    allow_small_dataset: bool,
) -> dict[str, Any]:
    row_count = int(rl_summary.get("rl_sample_rows", 0) or 0)
    teacher_action_counts = dict(rl_summary.get("teacher_action_counts", {}) or {})
    play_card_count = int(teacher_action_counts.get("play_card", 0) or 0)

    errors: list[str] = []
    if row_count < max(1, int(min_samples)):
        errors.append(
            f"exported RL dataset rows below minimum floor ({row_count} < {max(1, int(min_samples))})"
        )
    if play_card_count < max(1, int(min_play_card_samples)):
        errors.append(
            "play_card supervision rows below minimum floor "
            f"({play_card_count} < {max(1, int(min_play_card_samples))})"
        )

    status = "ok"
    if errors:
        status = "override" if allow_small_dataset else "blocked"
    reason = "; ".join(errors)
    return {
        "status": status,
        "reason": reason,
        "errors": errors,
        "row_count": row_count,
        "play_card_count": play_card_count,
        "min_samples": max(1, int(min_samples)),
        "min_play_card_samples": max(1, int(min_play_card_samples)),
        "allow_small_dataset": bool(allow_small_dataset),
    }


def evaluate_policy_gate(policy_summary: dict[str, Any]) -> dict[str, Any]:
    if not policy_summary:
        return {
            "status": "blocked",
            "reason": "trained policy output is missing or unreadable after training",
            "errors": ["trained policy output is missing or unreadable after training"],
            "dataset_health": "missing",
            "sample_count": 0,
        }

    errors = list(policy_summary.get("dataset_health_errors", []) or [])
    dataset_health = str(policy_summary.get("dataset_health", "unknown") or "unknown").strip().lower()
    sample_count = int(policy_summary.get("sample_count", 0) or 0)

    if sample_count <= 0:
        errors.append("trained policy metadata has no usable sample_count")
    if dataset_health != "ok":
        errors.insert(0, f"trainer reported dataset_health={dataset_health}")

    reason = "; ".join(dict.fromkeys(str(item) for item in errors if str(item).strip()))
    return {
        "status": "ok" if not errors else "blocked",
        "reason": reason,
        "errors": errors,
        "dataset_health": dataset_health,
        "sample_count": sample_count,
    }


def evaluate_promotion_gate(
    *,
    policy_gate: dict[str, Any] | None,
    offline_eval_summary: dict[str, Any] | None,
    smoke_validated: bool,
    min_eval_rows: int,
    min_accuracy: float,
    min_pairwise_accuracy: float,
) -> dict[str, Any]:
    reasons: list[str] = []
    if isinstance(policy_gate, dict) and str(policy_gate.get("status", "") or "").strip().lower() != "ok":
        reason = str(policy_gate.get("reason", "") or "").strip()
        if reason:
            reasons.append(reason)
        else:
            reasons.append("candidate policy failed the post-train policy health gate")

    if offline_eval_summary is None:
        reasons.append("offline eval report is missing or was skipped")
        evaluated = 0
        accuracy = 0.0
        pairwise_accuracy = 0.0
    else:
        evaluated = int(offline_eval_summary.get("evaluated", 0) or 0)
        accuracy = float(offline_eval_summary.get("accuracy", 0.0) or 0.0)
        pairwise_accuracy = float(offline_eval_summary.get("pairwise_accuracy", 0.0) or 0.0)
        if evaluated < max(1, int(min_eval_rows)):
            reasons.append(
                f"offline eval rows below promotion floor ({evaluated} < {max(1, int(min_eval_rows))})"
            )
        if accuracy < float(min_accuracy):
            reasons.append(
                f"offline eval accuracy below promotion floor ({accuracy:.4f} < {float(min_accuracy):.4f})"
            )
        if pairwise_accuracy < float(min_pairwise_accuracy):
            reasons.append(
                "offline eval pairwise_accuracy below promotion floor "
                f"({pairwise_accuracy:.4f} < {float(min_pairwise_accuracy):.4f})"
            )

    if not smoke_validated:
        reasons.append("smoke validation did not complete successfully, so promotion is blocked")

    return {
        "status": "ok" if not reasons else "blocked",
        "reason": "; ".join(reasons),
        "reasons": reasons,
        "evaluated": evaluated,
        "accuracy": round(float(accuracy), 6),
        "pairwise_accuracy": round(float(pairwise_accuracy), 6),
        "smoke_validated": bool(smoke_validated),
        "min_eval_rows": max(1, int(min_eval_rows)),
        "min_accuracy": float(min_accuracy),
        "min_pairwise_accuracy": float(min_pairwise_accuracy),
    }


def build_layout(args: argparse.Namespace) -> dict[str, Path]:
    run_name = str(args.run_name or "").strip() or f"run_{timestamp_slug()}"
    run_root = Path(args.run_root).resolve()
    run_dir = run_root / run_name
    capture_root = Path(args.capture_root).resolve()
    capture_dir = Path(args.capture_dir).resolve() if str(args.capture_dir).strip() else (capture_root / run_name)
    session_dir = Path(args.session_output_dir).resolve() if str(args.session_output_dir).strip() else (run_dir / "transition_sessions")
    transition_output = (
        Path(args.transition_output).resolve()
        if str(args.transition_output).strip()
        else (LIVE_TRAINING_DATASET_DIR / run_name / "combat_transition_dataset.jsonl")
    )
    teacher_label_output = (
        Path(args.teacher_label_output).resolve()
        if str(args.teacher_label_output).strip()
        else (LIVE_TRAINING_DATASET_DIR / run_name / "combat_teacher_labels.jsonl")
    )
    dataset_output = Path(args.dataset_output).resolve()
    runtime_policy_output = (
        Path(args.runtime_policy_output).resolve()
        if str(args.runtime_policy_output).strip()
        else default_policy_output_path(args.policy_kind)
    )
    candidate_policy_output = (
        Path(args.policy_output).resolve()
        if str(args.policy_output).strip()
        else default_candidate_policy_output_path(args.policy_kind, run_name)
    )
    high_disagreement_output_dir = Path(args.high_disagreement_output_dir).resolve()
    eval_report_dir = LIVE_TRAINING_EVAL_REPORT_DIR / run_name
    backups_dir = LIVE_TRAINING_BACKUP_DIR / run_name
    return {
        "run_dir": run_dir,
        "capture_dir": capture_dir,
        "session_dir": session_dir,
        "transition_output": transition_output,
        "teacher_label_output": teacher_label_output,
        "dataset_output": dataset_output,
        "candidate_policy_output": candidate_policy_output,
        "runtime_policy_output": runtime_policy_output,
        "high_disagreement_output_dir": high_disagreement_output_dir,
        "outcome_dashboard_dir": eval_report_dir / "combat_outcome_dashboard",
        "artifacts_dir": run_dir / "artifacts",
        "backups_dir": backups_dir,
        "summary_path": run_dir / "run_summary.json",
        "eval_report_output": eval_report_dir / "candidate_eval_report.json",
    }


def choose_autoplay_policy_path(args: argparse.Namespace, runtime_policy_output: Path) -> str:
    if str(args.combat_policy or "").strip():
        return str(Path(args.combat_policy).resolve())
    if DEFAULT_ROUTER_POLICY.is_file():
        return str(DEFAULT_ROUTER_POLICY.resolve())
    if runtime_policy_output.is_file():
        return str(runtime_policy_output.resolve())
    for candidate in (default_policy_output_path(args.policy_kind), DEFAULT_MLP_POLICY.resolve(), DEFAULT_LINEAR_POLICY.resolve()):
        if candidate.is_file():
            return str(candidate.resolve())
    return ""


def build_coach_command(args: argparse.Namespace, capture_dir: Path) -> list[str]:
    command = [
        sys.executable,
        str(COACH_SCRIPT),
        "--auto-capture",
        "--poll-seconds",
        str(args.coach_poll_seconds),
        "--capture-dir",
        str(capture_dir),
    ]
    if not args.capture_all_scenes:
        command.append("--only-combat")
    for tag in list(args.capture_tag or []):
        if str(tag).strip():
            command.extend(["--capture-tag", str(tag)])
    command.extend(["--capture-tag", "autoplay_training_loop"])
    return command


def build_autoplayer_command(args: argparse.Namespace, *, combat_policy_path: str) -> list[str]:
    command = [
        sys.executable,
        str(AUTOPLAYER_SCRIPT),
        "--combat-mode",
        args.combat_mode,
        "--poll-seconds",
        str(args.autoplayer_poll_seconds),
        "--post-action-timeout",
        str(args.post_action_timeout),
        "--repeat-guard-seconds",
        str(args.repeat_guard_seconds),
        "--combat-policy-min-confidence",
        str(args.combat_policy_min_confidence),
        "--combat-teacher-max-candidates",
        str(args.combat_teacher_max_candidates),
        "--combat-teacher-min-preview-confidence",
        str(args.combat_teacher_min_preview_confidence),
        "--combat-teacher-max-uncertainty",
        str(args.combat_teacher_max_uncertainty),
    ]
    if int(args.autoplayer_max_steps) > 0:
        command.extend(["--max-steps", str(int(args.autoplayer_max_steps))])
    if args.autoplayer_ignore_unsupported:
        command.append("--ignore-unsupported")
    if str(combat_policy_path).strip():
        command.extend(["--combat-policy", str(combat_policy_path)])
    return command


def terminate_process(process: subprocess.Popen[str] | None, *, label: str) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    print(f"{label} stopped.", flush=True)


def run_live_loop(
    coach_command: list[str],
    autoplay_command: list[str],
    *,
    dry_run: bool,
    terminal_capture_grace_seconds: float,
) -> int:
    print_stage("Live Loop")
    print("Coach command:", quote_command(coach_command), flush=True)
    print("Autoplay command:", quote_command(autoplay_command), flush=True)
    if dry_run:
        return 0

    coach_process: subprocess.Popen[str] | None = None
    autoplay_process: subprocess.Popen[str] | None = None
    autoplay_return_code = 0
    try:
        coach_process = subprocess.Popen(coach_command)
        time.sleep(1.0)
        autoplay_process = subprocess.Popen(autoplay_command)
        autoplay_return_code = int(autoplay_process.wait() or 0)
        grace_seconds = max(0.0, float(terminal_capture_grace_seconds))
        if grace_seconds > 0:
            print(
                f"Waiting {grace_seconds:.1f}s for terminal capture before stopping the live coach...",
                flush=True,
            )
            time.sleep(grace_seconds)
        return autoplay_return_code
    finally:
        terminate_process(autoplay_process, label="Autoplay")
        terminate_process(coach_process, label="Live coach capture")


def run_batch_command(
    command: list[str],
    *,
    title: str,
    dry_run: bool,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    print_stage(title)
    print("Command:", quote_command(command), flush=True)
    if dry_run:
        return None

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if result.stdout:
        print(result.stdout.rstrip(), flush=True)
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr, flush=True)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )
    return result


def count_json_files(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for item in path.rglob("*.json") if item.is_file())


def backup_existing_policy(policy_output: Path, backups_dir: Path, *, dry_run: bool) -> Path | None:
    if not policy_output.is_file():
        return None
    backup_path = backups_dir / f"{policy_output.stem}_before_{timestamp_slug()}{policy_output.suffix}"
    if dry_run:
        return backup_path
    backups_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(policy_output, backup_path)
    return backup_path


def snapshot_file(source: Path, destination: Path, *, dry_run: bool) -> None:
    if not source.is_file() or dry_run:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def iter_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def summarize_transition_dataset(path: Path) -> dict[str, Any]:
    rows = iter_jsonl(path)
    action_counts: dict[str, int] = {}
    encounter_outcomes: dict[str, dict[str, Any]] = {}
    for row in rows:
        action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
        action_name = str(action.get("action_name", "unknown") or "unknown")
        action_counts[action_name] = int(action_counts.get(action_name, 0) or 0) + 1

        encounter_outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
        encounter_id = str(encounter_outcome.get("encounter_id", "") or "").strip()
        if encounter_id:
            encounter_outcomes[encounter_id] = encounter_outcome

    complete_outcomes = [
        item
        for item in encounter_outcomes.values()
        if isinstance(item, dict) and bool(item.get("complete"))
    ]
    complete_outcomes.sort(
        key=lambda item: (
            int(item.get("encounter_index", 0) or 0),
            str(item.get("encounter_id", "") or ""),
        )
    )
    return {
        "rows_written": len(rows),
        "action_counts": action_counts,
        "encounter_count": len(encounter_outcomes),
        "complete_encounter_count": len(complete_outcomes),
        "complete_encounters": [
            {
                "result": item.get("result"),
                "encounter_signature": item.get("encounter_signature"),
                "normalized_hp_loss": item.get("normalized_hp_loss"),
                "start_hp": item.get("start_hp"),
                "final_hp": item.get("final_hp"),
                "steps": item.get("steps"),
            }
            for item in complete_outcomes[:12]
        ],
    }


def summarize_teacher_labels(path: Path) -> dict[str, Any]:
    rows = iter_jsonl(path)
    match_count = 0
    decision_tag_counts: dict[str, int] = {}
    for row in rows:
        teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
        if bool(teacher.get("matches_expected")):
            match_count += 1
        expected_action = row.get("expected_action", {}) if isinstance(row.get("expected_action"), dict) else {}
        for tag in list(expected_action.get("decision_tags", []) or []):
            normalized = str(tag or "").strip()
            if normalized:
                decision_tag_counts[normalized] = int(decision_tag_counts.get(normalized, 0) or 0) + 1
    return {
        "teacher_labels_written": len(rows),
        "teacher_match_count": match_count,
        "teacher_match_rate": round((match_count / len(rows)), 6) if rows else 0.0,
        "decision_tag_counts": decision_tag_counts,
    }


def summarize_rl_samples(path: Path) -> dict[str, Any]:
    rows = iter_jsonl(path)
    teacher_source_counts: dict[str, int] = {}
    teacher_action_counts: dict[str, int] = {}
    target_source_counts: dict[str, int] = {}
    encounter_outcome_rows = 0
    reviewed_encounter_rows = 0
    for row in rows:
        metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
        teacher_source = str(metadata.get("teacher_source", "unknown") or "unknown")
        teacher_source_counts[teacher_source] = int(teacher_source_counts.get(teacher_source, 0) or 0) + 1
        teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
        teacher_action = str(teacher.get("action_name", "unknown") or "unknown")
        teacher_action_counts[teacher_action] = int(teacher_action_counts.get(teacher_action, 0) or 0) + 1
        if isinstance(metadata.get("encounter_outcome"), dict) and metadata.get("encounter_outcome"):
            encounter_outcome_rows += 1
        if str(metadata.get("teacher_encounter_profile_id", "") or "").strip():
            reviewed_encounter_rows += 1
        targets = row.get("targets", {}) if isinstance(row.get("targets"), dict) else {}
        target_source = str(targets.get("target_source", "none") or "none")
        target_source_counts[target_source] = int(target_source_counts.get(target_source, 0) or 0) + 1
    return {
        "rl_sample_rows": len(rows),
        "teacher_source_counts": teacher_source_counts,
        "teacher_action_counts": teacher_action_counts,
        "target_source_counts": target_source_counts,
        "encounter_outcome_rows": encounter_outcome_rows,
        "reviewed_encounter_rows": reviewed_encounter_rows,
    }


def summarize_high_disagreement_queue(output_dir: Path) -> dict[str, Any]:
    queue_path = output_dir / "latest_queue.json"
    if not queue_path.is_file():
        return {}
    payload = json.loads(queue_path.read_text(encoding="utf-8-sig"))
    items = payload.get("items", []) if isinstance(payload, dict) and isinstance(payload.get("items"), list) else []
    summary = payload.get("summary", {}) if isinstance(payload, dict) and isinstance(payload.get("summary"), dict) else {}
    return {
        "queue_file": str(queue_path),
        "item_count": len([item for item in items if isinstance(item, dict)]),
        "written_category_counts": dict(summary.get("written_category_counts", {}) or {}),
        "total_category_counts": dict(summary.get("total_category_counts", {}) or {}),
        "capture_matches": summary.get("capture_matches"),
        "rows_seen": summary.get("rows_seen"),
    }


def summarize_outcome_dashboard(output_dir: Path) -> dict[str, Any]:
    summary_path = output_dir / "latest.json"
    if not summary_path.is_file():
        return {}
    payload = json.loads(summary_path.read_text(encoding="utf-8-sig"))
    overall = payload.get("overall", {}) if isinstance(payload.get("overall"), dict) else {}
    return {
        "output_dir": str(output_dir),
        "summary_file": str(summary_path),
        "svg_file": str((output_dir / "latest.svg").resolve()),
        "html_file": str((output_dir / "index.html").resolve()),
        "sample_count": int(overall.get("samples", 0) or 0),
        "win_rate": overall.get("win_rate"),
        "loss_rate": overall.get("loss_rate"),
        "truncated_rate": overall.get("truncated_rate"),
    }


def summarize_policy(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    metadata = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
    dataset_summary = metadata.get("dataset_summary", {}) if isinstance(metadata.get("dataset_summary"), dict) else {}
    health = dataset_summary.get("health", {}) if isinstance(dataset_summary.get("health"), dict) else {}
    return {
        "policy_type": payload.get("type"),
        "policy_name": payload.get("name"),
        "sample_count": metadata.get("sample_count"),
        "train_accuracy": metadata.get("train_accuracy"),
        "avg_loss": metadata.get("avg_loss"),
        "dataset_health": health.get("status"),
        "dataset_health_errors": list(health.get("errors", []) or []),
        "teacher_action_counts": dict(dataset_summary.get("teacher_action_counts", {}) or {}),
        "teacher_source_counts": dict(dataset_summary.get("teacher_source_counts", {}) or {}),
        "hp_loss_bucket_counts": dict(dataset_summary.get("hp_loss_bucket_counts", {}) or {}),
        "encounter_outcome_rows": dataset_summary.get("encounter_outcome_rows"),
        "focus_encounter_rows": dataset_summary.get("focus_encounter_rows"),
    }


def summarize_eval_report(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "rows": int(report.get("rows", 0) or 0),
        "evaluated": int(report.get("evaluated", 0) or 0),
        "correct": int(report.get("correct", 0) or 0),
        "accuracy": round(float(report.get("accuracy", 0.0) or 0.0), 6),
        "top3_accuracy": round(float(report.get("top3_accuracy", 0.0) or 0.0), 6),
        "pairwise_accuracy": round(float(report.get("pairwise_accuracy", 0.0) or 0.0), 6),
        "avg_regret_weighted_error": round(float(report.get("avg_regret_weighted_error", 0.0) or 0.0), 6),
        "skipped": int(report.get("skipped", 0) or 0),
        "invalid_scores": int(report.get("invalid_scores", 0) or 0),
    }


def build_record_command(layout: dict[str, Path]) -> list[str]:
    return [
        sys.executable,
        str(RECORD_TRANSITIONS_SCRIPT),
        "--state-dir",
        str(layout["capture_dir"]),
        "--output-dir",
        str(layout["session_dir"]),
    ]


def build_transition_export_command(layout: dict[str, Path]) -> list[str]:
    return [
        sys.executable,
        str(EXPORT_TRANSITIONS_SCRIPT),
        "--session",
        str(layout["session_dir"]),
        "--output",
        str(layout["transition_output"]),
        "--combat-only",
    ]


def build_outcome_dashboard_command(layout: dict[str, Path]) -> list[str]:
    return [
        sys.executable,
        str(OUTCOME_DASHBOARD_SCRIPT),
        "--input",
        str(layout["transition_output"]),
        "--output-dir",
        str(layout["outcome_dashboard_dir"]),
        "--title",
        f"STS2 Live Run Outcome Dashboard - {layout['run_dir'].name}",
    ]


def build_teacher_export_command(args: argparse.Namespace, layout: dict[str, Path]) -> list[str]:
    return [
        sys.executable,
        str(EXPORT_TEACHER_LABELS_SCRIPT),
        "--input",
        str(layout["transition_output"]),
        "--output",
        str(layout["teacher_label_output"]),
        "--min-confidence",
        str(args.teacher_min_confidence),
    ]


def build_rl_sample_export_command(
    args: argparse.Namespace,
    layout: dict[str, Path],
    *,
    include_current_capture_dir: bool,
) -> list[str]:
    dataset_output_exists = layout["dataset_output"].is_file()
    command = [
        sys.executable,
        str(EXPORT_RL_SAMPLES_SCRIPT),
        "--output",
        str(layout["dataset_output"]),
        "--drop-rows-without-candidates",
        "--drop-rows-without-teacher-candidate",
    ]
    if not args.skip_smoke_fixtures:
        command.append("--include-smoke")
    include_global_captured = (
        not args.skip_global_captured
        and (bool(args.full_dataset_rebuild) or not dataset_output_exists)
    )
    if include_global_captured:
        command.append("--include-captured")
    elif dataset_output_exists:
        command.append("--merge-existing-output")
    if include_current_capture_dir:
        command.extend(["--input", str(layout["capture_dir"])])
    if not args.skip_latest_label_queue:
        command.append("--include-latest-label-queue")
    for queue_path in list(args.extra_label_queue or []):
        if str(queue_path).strip():
            command.extend(["--label-queue", str(Path(queue_path).resolve())])

    teacher_label_paths: list[Path] = []
    if not args.skip_reviewed_encounter_labels and DEFAULT_REVIEWED_ENCOUNTER_TRAINING_LABELS.is_file():
        teacher_label_paths.append(DEFAULT_REVIEWED_ENCOUNTER_TRAINING_LABELS.resolve())
    if not args.skip_high_disagreement_reviewed_labels and DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS.is_file():
        teacher_label_paths.append(DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS.resolve())
    if not args.skip_training_safe_teacher_labels and DEFAULT_RUNTIME_TRAINING_SAFE_TEACHER_LABELS.is_file():
        teacher_label_paths.append(DEFAULT_RUNTIME_TRAINING_SAFE_TEACHER_LABELS.resolve())
    runtime_teacher_labels = DEFAULT_RUNTIME_TEACHER_LABELS.resolve()
    if args.include_raw_runtime_teacher_labels and runtime_teacher_labels.is_file():
        teacher_label_paths.append(runtime_teacher_labels)
    if args.include_current_run_teacher_labels and layout["teacher_label_output"].is_file():
        teacher_label_paths.append(layout["teacher_label_output"].resolve())
    for raw_path in list(args.extra_teacher_labels or []):
        if str(raw_path).strip():
            teacher_label_paths.append(Path(raw_path).resolve())

    seen: set[str] = set()
    for teacher_label_path in teacher_label_paths:
        normalized = str(teacher_label_path.resolve()).lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        command.extend(["--teacher-labels", str(teacher_label_path.resolve())])
    return command


def build_high_disagreement_queue_command(args: argparse.Namespace, layout: dict[str, Path]) -> list[str]:
    command = [
        sys.executable,
        str(BUILD_HIGH_DISAGREEMENT_QUEUE_SCRIPT),
        "--transition-dataset",
        str(layout["transition_output"]),
        "--output-dir",
        str(layout["high_disagreement_output_dir"]),
        "--capture-dir",
        str(CAPTURED_ROOT.resolve()),
        "--global-policy",
        str(DEFAULT_MLP_POLICY.resolve()),
        "--router-policy",
        str(DEFAULT_ROUTER_POLICY.resolve()),
        "--max-items",
        str(int(args.high_disagreement_max_items)),
        "--per-encounter-limit",
        str(int(args.high_disagreement_per_encounter_limit)),
    ]
    if args.high_disagreement_include_routine:
        command.append("--include-routine")
    return command


def build_train_command(args: argparse.Namespace, layout: dict[str, Path]) -> list[str]:
    train_script = TRAIN_LINEAR_SCRIPT if str(args.policy_kind).lower() == "linear" else TRAIN_MLP_SCRIPT
    command = [
        sys.executable,
        str(train_script),
        "--input",
        str(layout["dataset_output"]),
        "--output",
        str(layout["candidate_policy_output"]),
        "--min-samples",
        str(int(args.policy_min_samples)),
        "--min-play-card-samples",
        str(int(args.policy_min_play_card_samples)),
        "--teacher-label-weight",
        str(float(args.teacher_label_weight)),
        "--local-teacher-weight",
        str(float(args.local_teacher_weight)),
        "--manual-label-weight",
        str(float(args.manual_label_weight)),
        "--focus-encounter-weight",
        str(float(args.focus_encounter_weight)),
        "--low-hp-loss-threshold",
        str(float(args.low_hp_loss_threshold)),
        "--low-hp-loss-weight",
        str(float(args.low_hp_loss_weight)),
        "--high-hp-loss-threshold",
        str(float(args.high_hp_loss_threshold)),
        "--high-hp-loss-weight",
        str(float(args.high_hp_loss_weight)),
    ]
    if args.allow_small_dataset:
        command.append("--allow-small-dataset")
    for encounter in list(args.focus_encounter or []):
        if str(encounter).strip():
            command.extend(["--focus-encounter", str(encounter)])
    for raw_arg in list(args.train_arg or []):
        text = str(raw_arg or "").strip()
        if text:
            command.append(text)
    return command


def build_eval_command(layout: dict[str, Path]) -> list[str]:
    return [
        sys.executable,
        str(EVAL_POLICY_SCRIPT),
        "--input",
        str(layout["dataset_output"]),
        "--policy",
        str(layout["candidate_policy_output"]),
        "--min-group-size",
        "2",
        "--output-json",
        str(layout["eval_report_output"]),
    ]


def print_final_summary(summary: dict[str, Any]) -> None:
    print_stage("Run Summary")
    print(f"run_dir={summary.get('run_dir', '')}")
    print(f"capture_dir={summary.get('capture_dir', '')}")
    print(f"autoplay_policy_path={summary.get('autoplay_policy_path', '')}")
    print(f"candidate_policy_output={summary.get('candidate_policy_output', summary.get('policy_output', ''))}")
    print(f"runtime_policy_output={summary.get('runtime_policy_output', '')}")
    print(f"autoplay_return_code={summary.get('autoplay_return_code')}")
    if summary.get("overall_status") is not None:
        print(f"overall_status={summary.get('overall_status')}")
    if summary.get("blocked_stage"):
        print(f"blocked_stage={summary.get('blocked_stage')}")
    if summary.get("blocked_reason"):
        print(f"blocked_reason={summary.get('blocked_reason')}")
    capture_file_count = summary.get("capture_file_count")
    if capture_file_count is not None:
        print(f"capture_files={capture_file_count}")

    transition_summary = summary.get("transition_summary", {}) if isinstance(summary.get("transition_summary"), dict) else {}
    if transition_summary:
        print(
            "transition_rows="
            f"{transition_summary.get('rows_written', 0)}"
            f" encounters={transition_summary.get('encounter_count', 0)}"
            f" complete={transition_summary.get('complete_encounter_count', 0)}"
        )
        for item in list(transition_summary.get("complete_encounters", []) or [])[:6]:
            print(
                "  encounter="
                f"{item.get('encounter_signature', '')} "
                f"result={item.get('result', '')} "
                f"hp_loss={item.get('normalized_hp_loss')} "
                f"start_hp={item.get('start_hp')} "
                f"final_hp={item.get('final_hp')} "
                f"steps={item.get('steps')}"
            )

    outcome_dashboard = summary.get("outcome_dashboard", {}) if isinstance(summary.get("outcome_dashboard"), dict) else {}
    if outcome_dashboard:
        print(f"outcome_dashboard_svg={outcome_dashboard.get('svg_file', '')}")
        print(f"outcome_dashboard_html={outcome_dashboard.get('html_file', '')}")
        print(f"outcome_dashboard_samples={outcome_dashboard.get('sample_count', 0)}")

    teacher_summary = summary.get("teacher_summary", {}) if isinstance(summary.get("teacher_summary"), dict) else {}
    if teacher_summary:
        print(
            "teacher_labels="
            f"{teacher_summary.get('teacher_labels_written', 0)} "
            f"match_rate={teacher_summary.get('teacher_match_rate', 0.0):.3f}"
        )

    rl_summary = summary.get("rl_summary", {}) if isinstance(summary.get("rl_summary"), dict) else {}
    if rl_summary:
        print(f"rl_sample_rows={rl_summary.get('rl_sample_rows', 0)}")
        teacher_actions = rl_summary.get("teacher_action_counts", {})
        if teacher_actions:
            print(f"rl_teacher_actions={teacher_actions}")
        teacher_sources = rl_summary.get("teacher_source_counts", {})
        if teacher_sources:
            print(f"rl_teacher_sources={teacher_sources}")
        target_sources = rl_summary.get("target_source_counts", {})
        if target_sources:
            print(f"rl_target_sources={target_sources}")
        print(f"rl_encounter_outcome_rows={rl_summary.get('encounter_outcome_rows', 0)}")
        print(f"rl_reviewed_encounter_rows={rl_summary.get('reviewed_encounter_rows', 0)}")

    high_disagreement_summary = summary.get("high_disagreement_summary", {}) if isinstance(summary.get("high_disagreement_summary"), dict) else {}
    if high_disagreement_summary:
        queue_file = str(high_disagreement_summary.get("queue_file", "") or "")
        item_count = int(high_disagreement_summary.get("item_count", 0) or 0)
        print(f"high_disagreement_queue={queue_file}")
        print(f"high_disagreement_items={item_count}")
        written_categories = high_disagreement_summary.get("written_category_counts", {})
        if written_categories:
            print(f"high_disagreement_categories={written_categories}")
        if queue_file and item_count > 0:
            review_command = quote_command(
                [
                    sys.executable,
                    str((SCRIPTS_DIR / "label_live_coach_queue.py").resolve()),
                    "--queue-file",
                    queue_file,
                ]
            )
            export_reviewed_labels_command = quote_command(
                [
                    sys.executable,
                    str((SCRIPTS_DIR / "export_live_capture_encounter_labels.py").resolve()),
                    "--queue-file",
                    queue_file,
                    "--output",
                    str(DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS.resolve()),
                    "--transition-dataset",
                    str(Path(str(summary.get("transition_output", "") or "")).resolve()),
                ]
            )
            refresh_command = quote_command(
                [
                    sys.executable,
                    str((SCRIPTS_DIR / "refresh_combat_rl_pipeline.py").resolve()),
                    "--dataset-profile",
                    "hybrid",
                ]
            )
            print(f"next_review_command={review_command}")
            print(f"next_export_reviewed_labels_command={export_reviewed_labels_command}")
            print(f"next_refresh_command={refresh_command}")

    policy_summary = summary.get("policy_summary", {}) if isinstance(summary.get("policy_summary"), dict) else {}
    if policy_summary:
        print(
            "policy="
            f"{policy_summary.get('policy_name', '')} "
            f"type={policy_summary.get('policy_type', '')} "
            f"samples={policy_summary.get('sample_count')} "
            f"train_accuracy={policy_summary.get('train_accuracy')} "
            f"dataset_health={policy_summary.get('dataset_health')}"
        )
        if policy_summary.get("dataset_health_errors"):
            print(f"policy_dataset_health_errors={policy_summary.get('dataset_health_errors')}")
    offline_eval = summary.get("offline_eval", {}) if isinstance(summary.get("offline_eval"), dict) else {}
    if offline_eval:
        print(
            "offline_eval="
            f"rows={offline_eval.get('evaluated', 0)} "
            f"acc={offline_eval.get('accuracy', 0.0)} "
            f"pairwise={offline_eval.get('pairwise_accuracy', 0.0)}"
        )
    promotion_gate = summary.get("promotion_gate", {}) if isinstance(summary.get("promotion_gate"), dict) else {}
    if promotion_gate:
        print(f"promotion_gate={promotion_gate.get('status', 'unknown')}")
        if promotion_gate.get("reason"):
            print(f"promotion_reason={promotion_gate.get('reason')}")
    if summary.get("promoted") is not None:
        print(f"promoted={summary.get('promoted')}")

    stages = summary.get("stages", {}) if isinstance(summary.get("stages"), dict) else {}
    for stage_key in (
        "live_loop",
        "record_transitions",
        "export_transition_dataset",
        "render_outcome_dashboard",
        "export_teacher_labels",
        "export_rl_samples",
        "dataset_gate",
        "build_high_disagreement_queue",
        "policy_backup",
        "train_policy",
        "evaluate_policy",
        "smoke_baseline",
        "smoke_rl_enabled",
        "smoke_forced_rl",
        "policy_gate",
        "promotion_gate",
        "promote_policy",
        "snapshot_artifacts",
    ):
        stage = stages.get(stage_key, {}) if isinstance(stages.get(stage_key), dict) else {}
        if stage:
            print(f"stage_{stage_key}={stage.get('status', 'unknown')}")


def save_summary(summary_path: Path, summary: dict[str, Any], *, dry_run: bool) -> None:
    if dry_run:
        return
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    args = parse_args()
    layout = build_layout(args)
    if layout["candidate_policy_output"].resolve() == layout["runtime_policy_output"].resolve():
        raise ValueError(
            "candidate policy output must differ from the runtime promotion target. "
            "Use --policy-output for the candidate artifact and --runtime-policy-output for the live policy path."
        )

    for key in ("run_dir", "capture_dir", "session_dir", "artifacts_dir", "backups_dir"):
        ensure_directory(layout[key], dry_run=bool(args.dry_run))
    ensure_directory(layout["candidate_policy_output"].parent, dry_run=bool(args.dry_run))
    ensure_directory(layout["transition_output"].parent, dry_run=bool(args.dry_run))
    ensure_directory(layout["teacher_label_output"].parent, dry_run=bool(args.dry_run))
    ensure_directory(layout["eval_report_output"].parent, dry_run=bool(args.dry_run))

    autoplay_policy_path = choose_autoplay_policy_path(args, layout["runtime_policy_output"])
    coach_command = build_coach_command(args, layout["capture_dir"])
    autoplay_command = build_autoplayer_command(args, combat_policy_path=autoplay_policy_path)

    summary: dict[str, Any] = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "run_dir": str(layout["run_dir"]),
        "capture_dir": str(layout["capture_dir"]),
        "session_dir": str(layout["session_dir"]),
        "transition_output": str(layout["transition_output"]),
        "teacher_label_output": str(layout["teacher_label_output"]),
        "dataset_output": str(layout["dataset_output"]),
        "policy_output": str(layout["candidate_policy_output"]),
        "candidate_policy_output": str(layout["candidate_policy_output"]),
        "runtime_policy_output": str(layout["runtime_policy_output"]),
        "eval_report_output": str(layout["eval_report_output"]),
        "high_disagreement_output_dir": str(layout["high_disagreement_output_dir"]),
        "outcome_dashboard_output_dir": str(layout["outcome_dashboard_dir"]),
        "combat_mode": args.combat_mode,
        "autoplay_policy_path": autoplay_policy_path,
        "dry_run": bool(args.dry_run),
        "skip_postprocess": bool(args.skip_postprocess),
        "skip_train": bool(args.skip_train),
        "skip_eval": bool(args.skip_eval),
        "skip_smoke_validation": bool(args.skip_smoke_validation),
        "skip_promote": bool(args.skip_promote),
        "promoted": False,
        "overall_status": "running",
        "commands": {
            "coach": quote_command(coach_command),
            "autoplay": quote_command(autoplay_command),
        },
    }

    print("STS2 one-click live training loop", flush=True)
    print(f"run_dir={layout['run_dir']}", flush=True)
    print(f"capture_dir={layout['capture_dir']}", flush=True)
    print(f"session_dir={layout['session_dir']}", flush=True)
    print(f"dataset_output={layout['dataset_output']}", flush=True)
    print(f"candidate_policy_output={layout['candidate_policy_output']}", flush=True)
    print(f"runtime_policy_output={layout['runtime_policy_output']}", flush=True)
    print(f"high_disagreement_output_dir={layout['high_disagreement_output_dir']}", flush=True)
    print(f"outcome_dashboard_output_dir={layout['outcome_dashboard_dir']}", flush=True)

    try:
        autoplay_return_code = run_live_loop(
            coach_command,
            autoplay_command,
            dry_run=bool(args.dry_run),
            terminal_capture_grace_seconds=float(args.terminal_capture_grace_seconds),
        )
    except KeyboardInterrupt:
        print("Stopping live training loop...", flush=True)
        return 130

    summary["autoplay_return_code"] = autoplay_return_code
    update_stage(
        summary,
        "live_loop",
        status="succeeded" if autoplay_return_code == 0 else "failed",
        command=summary["commands"]["autoplay"],
        return_code=autoplay_return_code,
    )
    capture_file_count = count_json_files(layout["capture_dir"])
    summary["capture_file_count"] = capture_file_count
    update_stage(
        summary,
        "capture_scan",
        status="dry_run" if bool(args.dry_run) else "succeeded",
        capture_file_count=capture_file_count,
    )

    if args.skip_postprocess:
        update_stage(summary, "postprocess", status="skipped", reason="--skip-postprocess")
        summary["overall_status"] = "completed" if autoplay_return_code == 0 else "completed_with_live_loop_failure"
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        save_summary(layout["summary_path"], summary, dry_run=bool(args.dry_run))
        print_final_summary(summary)
        return 0

    try:
        has_current_capture_files = capture_file_count > 0
        will_include_global_captured = (
            not args.skip_global_captured
            and (bool(args.full_dataset_rebuild) or not layout["dataset_output"].is_file())
        )
        include_current_capture_dir = (
            has_current_capture_files
            and (
                args.skip_global_captured
                or not will_include_global_captured
                or not path_is_under(layout["capture_dir"], CAPTURED_ROOT)
            )
        )
        teacher_labels_ready = False
        policy_backup_path: Path | None = None
        offline_eval_summary: dict[str, Any] | None = None
        policy_gate: dict[str, Any] | None = None
        promotion_gate: dict[str, Any] | None = None
        smoke_validated = False

        if has_current_capture_files:
            record_command = build_record_command(layout)
            summary["commands"]["record_transitions"] = quote_command(record_command)
            run_tracked_batch_command(
                summary,
                "record_transitions",
                record_command,
                title="Replay Captures Into Transition Sessions",
                dry_run=bool(args.dry_run),
            )

            transition_command = build_transition_export_command(layout)
            summary["commands"]["export_transition_dataset"] = quote_command(transition_command)
            run_tracked_batch_command(
                summary,
                "export_transition_dataset",
                transition_command,
                title="Export Transition Dataset",
                dry_run=bool(args.dry_run),
            )
            if not args.dry_run:
                if not layout["transition_output"].is_file():
                    raise PipelineGateError(
                        "export_transition_dataset",
                        "transition export finished without writing a dataset file",
                    )
                transition_summary = summarize_transition_dataset(layout["transition_output"])
                summary["transition_summary"] = transition_summary
                update_stage(
                    summary,
                    "export_transition_dataset",
                    status="succeeded",
                    rows_written=int(transition_summary.get("rows_written", 0) or 0),
                    encounter_count=int(transition_summary.get("encounter_count", 0) or 0),
                    complete_encounter_count=int(transition_summary.get("complete_encounter_count", 0) or 0),
                )
                if int(transition_summary.get("rows_written", 0) or 0) <= 0:
                    raise PipelineGateError(
                        "export_transition_dataset",
                        "transition export produced 0 rows, so downstream teacher export and training are blocked",
                    )

            if OUTCOME_DASHBOARD_SCRIPT.exists():
                outcome_dashboard_command = build_outcome_dashboard_command(layout)
                summary["commands"]["render_outcome_dashboard"] = quote_command(outcome_dashboard_command)
                run_tracked_batch_command(
                    summary,
                    "render_outcome_dashboard",
                    outcome_dashboard_command,
                    title="Render Combat Outcome Dashboard",
                    dry_run=bool(args.dry_run),
                )
                if not args.dry_run and layout["outcome_dashboard_dir"].is_dir():
                    outcome_dashboard = summarize_outcome_dashboard(layout["outcome_dashboard_dir"])
                    if outcome_dashboard:
                        summary["outcome_dashboard"] = outcome_dashboard
                        update_stage(
                            summary,
                            "render_outcome_dashboard",
                            status="succeeded",
                            sample_count=int(outcome_dashboard.get("sample_count", 0) or 0),
                            summary_file=str(outcome_dashboard.get("summary_file", "") or ""),
                        )
            else:
                update_stage(
                    summary,
                    "render_outcome_dashboard",
                    status="skipped",
                    reason="render_combat_outcome_dashboard.py is missing",
                )

            teacher_command = build_teacher_export_command(args, layout)
            summary["commands"]["export_teacher_labels"] = quote_command(teacher_command)
            run_tracked_batch_command(
                summary,
                "export_teacher_labels",
                teacher_command,
                title="Export Teacher Labels",
                dry_run=bool(args.dry_run),
            )
            if args.dry_run:
                teacher_labels_ready = True
            elif layout["teacher_label_output"].is_file():
                teacher_labels_ready = True
                teacher_summary = summarize_teacher_labels(layout["teacher_label_output"])
                summary["teacher_summary"] = teacher_summary
                update_stage(
                    summary,
                    "export_teacher_labels",
                    status="succeeded",
                    teacher_labels_written=int(teacher_summary.get("teacher_labels_written", 0) or 0),
                    teacher_match_rate=float(teacher_summary.get("teacher_match_rate", 0.0) or 0.0),
                )
            else:
                update_stage(
                    summary,
                    "export_teacher_labels",
                    status="blocked",
                    reason="teacher export finished without writing a teacher-label file",
                )
        else:
            print_stage("Replay Captures Into Transition Sessions")
            print("No new capture JSON files were found for this run, so transition replay and teacher-label export were skipped.", flush=True)
            no_capture_reason = (
                "No new capture JSON files were found for this run."
            )
            update_stage(summary, "record_transitions", status="skipped", reason=no_capture_reason)
            update_stage(summary, "export_transition_dataset", status="skipped", reason=no_capture_reason)
            update_stage(summary, "render_outcome_dashboard", status="skipped", reason=no_capture_reason)
            update_stage(summary, "export_teacher_labels", status="skipped", reason=no_capture_reason)

        rl_export_command = build_rl_sample_export_command(
            args,
            layout,
            include_current_capture_dir=include_current_capture_dir,
        )
        summary["commands"]["export_rl_samples"] = quote_command(rl_export_command)
        run_tracked_batch_command(
            summary,
            "export_rl_samples",
            rl_export_command,
            title="Export RL Samples",
            dry_run=bool(args.dry_run),
        )
        if not args.dry_run:
            if not layout["dataset_output"].is_file():
                raise PipelineGateError(
                    "export_rl_samples",
                    "RL sample export finished without writing a dataset file",
                )
            rl_summary = summarize_rl_samples(layout["dataset_output"])
            summary["rl_summary"] = rl_summary
            update_stage(
                summary,
                "export_rl_samples",
                status="succeeded",
                rl_sample_rows=int(rl_summary.get("rl_sample_rows", 0) or 0),
                play_card_rows=int(
                    dict(rl_summary.get("teacher_action_counts", {}) or {}).get("play_card", 0) or 0
                ),
            )
            dataset_gate = evaluate_rl_dataset_gate(
                rl_summary,
                min_samples=max(1, int(args.policy_min_samples)),
                min_play_card_samples=max(1, int(args.policy_min_play_card_samples)),
                allow_small_dataset=bool(args.allow_small_dataset),
            )
            summary["dataset_gate"] = dataset_gate
            update_stage(
                summary,
                "dataset_gate",
                status=str(dataset_gate.get("status", "unknown") or "unknown"),
                reason=str(dataset_gate.get("reason", "") or ""),
                row_count=int(dataset_gate.get("row_count", 0) or 0),
                play_card_count=int(dataset_gate.get("play_card_count", 0) or 0),
            )
            if str(dataset_gate.get("status", "")) == "blocked":
                raise PipelineGateError("dataset_gate", str(dataset_gate.get("reason", "") or "dataset gate blocked"))
        else:
            update_stage(
                summary,
                "dataset_gate",
                status="dry_run",
                reason="RL dataset gate is evaluated after export and is not materialized during dry-run.",
            )

        if has_current_capture_files and not args.skip_high_disagreement_queue:
            high_disagreement_command = build_high_disagreement_queue_command(args, layout)
            summary["commands"]["build_high_disagreement_queue"] = quote_command(high_disagreement_command)
            run_tracked_batch_command(
                summary,
                "build_high_disagreement_queue",
                high_disagreement_command,
                title="Build High-Disagreement Review Queue",
                dry_run=bool(args.dry_run),
            )
            if not args.dry_run:
                summary["high_disagreement_summary"] = summarize_high_disagreement_queue(layout["high_disagreement_output_dir"])
        elif args.skip_high_disagreement_queue:
            update_stage(
                summary,
                "build_high_disagreement_queue",
                status="skipped",
                reason="--skip-high-disagreement-queue",
            )
        else:
            update_stage(
                summary,
                "build_high_disagreement_queue",
                status="skipped",
                reason="No new capture JSON files were found for this run.",
            )

        if not args.skip_train:
            train_command = build_train_command(args, layout)
            summary["commands"]["train_policy"] = quote_command(train_command)
            run_tracked_batch_command(
                summary,
                "train_policy",
                train_command,
                title="Train Policy",
                dry_run=bool(args.dry_run),
            )
            if not args.dry_run:
                if not layout["candidate_policy_output"].is_file():
                    raise PipelineGateError(
                        "train_policy",
                        "policy training finished without writing a policy artifact",
                    )
                summary["policy_summary"] = summarize_policy(layout["candidate_policy_output"])
                policy_gate = evaluate_policy_gate(summary["policy_summary"])
                summary["policy_gate"] = policy_gate
                update_stage(
                    summary,
                    "policy_gate",
                    status=str(policy_gate.get("status", "unknown") or "unknown"),
                    reason=str(policy_gate.get("reason", "") or ""),
                    dataset_health=str(policy_gate.get("dataset_health", "") or ""),
                    sample_count=int(policy_gate.get("sample_count", 0) or 0),
                )
                if str(policy_gate.get("status", "")) != "ok":
                    blocked_policy_artifact = (
                        layout["artifacts_dir"]
                        / f"{layout['candidate_policy_output'].stem}_blocked{layout['candidate_policy_output'].suffix}"
                    )
                    snapshot_file(layout["candidate_policy_output"], blocked_policy_artifact, dry_run=False)
                    summary["blocked_policy_artifact"] = str(blocked_policy_artifact)
                    raise PipelineGateError(
                        "policy_gate",
                        str(policy_gate.get("reason", "") or "policy gate blocked the trained artifact"),
                    )
            else:
                update_stage(
                    summary,
                    "policy_gate",
                    status="dry_run",
                    reason="Post-train policy health gate is not materialized during dry-run.",
                )

            if not args.skip_eval and EVAL_POLICY_SCRIPT.exists():
                eval_command = build_eval_command(layout)
                summary["commands"]["evaluate_policy"] = quote_command(eval_command)
                run_tracked_batch_command(
                    summary,
                    "evaluate_policy",
                    eval_command,
                    title="Evaluate Candidate Policy",
                    dry_run=bool(args.dry_run),
                )
                if not args.dry_run and layout["eval_report_output"].is_file():
                    offline_eval_summary = summarize_eval_report(
                        json.loads(layout["eval_report_output"].read_text(encoding="utf-8-sig"))
                    )
                    summary["offline_eval"] = offline_eval_summary
                    summary["offline_eval_report"] = str(layout["eval_report_output"])
                    update_stage(
                        summary,
                        "evaluate_policy",
                        status="succeeded",
                        evaluated=int(offline_eval_summary.get("evaluated", 0) or 0),
                        accuracy=float(offline_eval_summary.get("accuracy", 0.0) or 0.0),
                        pairwise_accuracy=float(offline_eval_summary.get("pairwise_accuracy", 0.0) or 0.0),
                    )
            elif args.skip_eval:
                update_stage(summary, "evaluate_policy", status="skipped", reason="--skip-eval")
            else:
                update_stage(
                    summary,
                    "evaluate_policy",
                    status="skipped",
                    reason="evaluate_combat_rl_policy.py is missing",
                )

            if not args.skip_smoke_validation and SMOKE_POLICY_SCRIPT.exists():
                baseline_smoke_command = [sys.executable, str(SMOKE_POLICY_SCRIPT)]
                summary["commands"]["smoke_baseline"] = quote_command(baseline_smoke_command)
                run_tracked_batch_command(
                    summary,
                    "smoke_baseline",
                    baseline_smoke_command,
                    title="Smoke Validation (Baseline)",
                    dry_run=bool(args.dry_run),
                )

                rl_env = os.environ.copy()
                rl_env["STS2_RL_POLICY_PATH"] = str(layout["candidate_policy_output"])
                rl_smoke_command = [sys.executable, str(SMOKE_POLICY_SCRIPT)]
                summary["commands"]["smoke_rl_enabled"] = quote_command(rl_smoke_command)
                run_tracked_batch_command(
                    summary,
                    "smoke_rl_enabled",
                    rl_smoke_command,
                    title="Smoke Validation (Candidate RL Enabled)",
                    dry_run=bool(args.dry_run),
                    env=rl_env,
                )

                if args.smoke_force_rl:
                    forced_env = rl_env.copy()
                    forced_env["STS2_RL_MIN_CONFIDENCE"] = "0"
                    summary["commands"]["smoke_forced_rl"] = quote_command(rl_smoke_command)
                    run_tracked_batch_command(
                        summary,
                        "smoke_forced_rl",
                        rl_smoke_command,
                        title="Smoke Validation (Forced Candidate RL)",
                        dry_run=bool(args.dry_run),
                        env=forced_env,
                    )
                else:
                    update_stage(summary, "smoke_forced_rl", status="skipped", reason="--smoke-force-rl not requested")

                smoke_validated = not bool(args.dry_run)
            elif args.skip_smoke_validation:
                update_stage(summary, "smoke_baseline", status="skipped", reason="--skip-smoke-validation")
                update_stage(summary, "smoke_rl_enabled", status="skipped", reason="--skip-smoke-validation")
                update_stage(summary, "smoke_forced_rl", status="skipped", reason="--skip-smoke-validation")
            else:
                update_stage(
                    summary,
                    "smoke_baseline",
                    status="skipped",
                    reason="smoke_fast_decisions.py is missing",
                )
                update_stage(
                    summary,
                    "smoke_rl_enabled",
                    status="skipped",
                    reason="smoke_fast_decisions.py is missing",
                )
                update_stage(
                    summary,
                    "smoke_forced_rl",
                    status="skipped",
                    reason="smoke_fast_decisions.py is missing",
                )

            if args.dry_run:
                update_stage(
                    summary,
                    "promotion_gate",
                    status="dry_run",
                    reason="Promotion gate is evaluated after train/eval/smoke outputs are materialized.",
                )
                update_stage(
                    summary,
                    "policy_backup",
                    status="dry_run",
                    reason="Promotion backup is taken only if promotion is attempted.",
                )
                update_stage(summary, "promote_policy", status="dry_run", reason="Promotion is not performed during dry-run.")
            else:
                promotion_gate = evaluate_promotion_gate(
                    policy_gate=policy_gate,
                    offline_eval_summary=offline_eval_summary,
                    smoke_validated=smoke_validated,
                    min_eval_rows=max(1, int(args.promotion_min_eval_rows)),
                    min_accuracy=float(args.promotion_min_accuracy),
                    min_pairwise_accuracy=float(args.promotion_min_pairwise_accuracy),
                )
                summary["promotion_gate"] = promotion_gate
                update_stage(
                    summary,
                    "promotion_gate",
                    status=str(promotion_gate.get("status", "unknown") or "unknown"),
                    reason=str(promotion_gate.get("reason", "") or ""),
                    evaluated=int(promotion_gate.get("evaluated", 0) or 0),
                    accuracy=float(promotion_gate.get("accuracy", 0.0) or 0.0),
                    pairwise_accuracy=float(promotion_gate.get("pairwise_accuracy", 0.0) or 0.0),
                )

                if args.skip_promote:
                    update_stage(summary, "policy_backup", status="skipped", reason="--skip-promote")
                    update_stage(summary, "promote_policy", status="skipped", reason="--skip-promote")
                elif str(promotion_gate.get("status", "")) != "ok":
                    update_stage(
                        summary,
                        "policy_backup",
                        status="skipped",
                        reason="Promotion gate blocked runtime overwrite.",
                    )
                    update_stage(
                        summary,
                        "promote_policy",
                        status="blocked",
                        reason=str(promotion_gate.get("reason", "") or "promotion gate blocked"),
                    )
                    raise PipelineGateError(
                        "promotion_gate",
                        str(promotion_gate.get("reason", "") or "promotion gate blocked"),
                    )
                else:
                    policy_backup_path = backup_existing_policy(
                        layout["runtime_policy_output"],
                        layout["backups_dir"],
                        dry_run=False,
                    )
                    if policy_backup_path is not None:
                        print_stage("Policy Backup")
                        print(f"backup_path={policy_backup_path}", flush=True)
                        summary["policy_backup_path"] = str(policy_backup_path)
                        update_stage(
                            summary,
                            "policy_backup",
                            status="succeeded",
                            backup_path=str(policy_backup_path),
                        )
                    else:
                        update_stage(
                            summary,
                            "policy_backup",
                            status="skipped",
                            reason="No existing runtime policy file was present to back up.",
                        )
                    layout["runtime_policy_output"].parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(layout["candidate_policy_output"], layout["runtime_policy_output"])
                    summary["promoted"] = True
                    update_stage(
                        summary,
                        "promote_policy",
                        status="succeeded",
                        source=str(layout["candidate_policy_output"]),
                        target=str(layout["runtime_policy_output"]),
                    )
        else:
            update_stage(summary, "policy_backup", status="skipped", reason="--skip-train")
            update_stage(summary, "train_policy", status="skipped", reason="--skip-train")
            update_stage(summary, "evaluate_policy", status="skipped", reason="--skip-train")
            update_stage(summary, "smoke_baseline", status="skipped", reason="--skip-train")
            update_stage(summary, "smoke_rl_enabled", status="skipped", reason="--skip-train")
            update_stage(summary, "smoke_forced_rl", status="skipped", reason="--skip-train")
            update_stage(summary, "policy_gate", status="skipped", reason="--skip-train")
            update_stage(summary, "promotion_gate", status="skipped", reason="--skip-train")
            update_stage(summary, "promote_policy", status="skipped", reason="--skip-train")

        if not args.dry_run:
            snapshot_file(layout["transition_output"], layout["artifacts_dir"] / layout["transition_output"].name, dry_run=False)
            snapshot_file(layout["teacher_label_output"], layout["artifacts_dir"] / layout["teacher_label_output"].name, dry_run=False)
            snapshot_file(layout["dataset_output"], layout["artifacts_dir"] / layout["dataset_output"].name, dry_run=False)
            if has_current_capture_files and not args.skip_high_disagreement_queue:
                snapshot_file(
                    layout["high_disagreement_output_dir"] / "latest_queue.json",
                    layout["artifacts_dir"] / "combat_high_disagreement_latest_queue.json",
                    dry_run=False,
                )
                snapshot_file(
                    layout["high_disagreement_output_dir"] / "latest_queue.md",
                    layout["artifacts_dir"] / "combat_high_disagreement_latest_queue.md",
                    dry_run=False,
                )
            if not args.skip_train:
                snapshot_file(
                    layout["candidate_policy_output"],
                    layout["artifacts_dir"] / layout["candidate_policy_output"].name,
                    dry_run=False,
                )
                snapshot_file(
                    layout["eval_report_output"],
                    layout["artifacts_dir"] / layout["eval_report_output"].name,
                    dry_run=False,
                )
                if bool(summary.get("promoted")):
                    snapshot_file(
                        layout["runtime_policy_output"],
                        layout["artifacts_dir"] / layout["runtime_policy_output"].name,
                        dry_run=False,
                    )
            update_stage(summary, "snapshot_artifacts", status="succeeded", artifacts_dir=str(layout["artifacts_dir"]))
        else:
            update_stage(summary, "snapshot_artifacts", status="dry_run", artifacts_dir=str(layout["artifacts_dir"]))

        if not args.dry_run:
            if has_current_capture_files and layout["transition_output"].is_file() and "transition_summary" not in summary:
                summary["transition_summary"] = summarize_transition_dataset(layout["transition_output"])
            if layout["outcome_dashboard_dir"].is_dir() and "outcome_dashboard" not in summary:
                summary["outcome_dashboard"] = summarize_outcome_dashboard(layout["outcome_dashboard_dir"])
            if teacher_labels_ready and layout["teacher_label_output"].is_file() and "teacher_summary" not in summary:
                summary["teacher_summary"] = summarize_teacher_labels(layout["teacher_label_output"])
            if layout["dataset_output"].is_file() and "rl_summary" not in summary:
                summary["rl_summary"] = summarize_rl_samples(layout["dataset_output"])
            if has_current_capture_files and not args.skip_high_disagreement_queue and "high_disagreement_summary" not in summary:
                summary["high_disagreement_summary"] = summarize_high_disagreement_queue(layout["high_disagreement_output_dir"])
            if not args.skip_train and layout["candidate_policy_output"].is_file() and "policy_summary" not in summary:
                summary["policy_summary"] = summarize_policy(layout["candidate_policy_output"])
    except PipelineGateError as error:
        update_stage(summary, error.stage, status="blocked", reason=error.reason)
        summary["blocked_stage"] = error.stage
        summary["blocked_reason"] = error.reason
        summary["overall_status"] = "blocked"
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        save_summary(layout["summary_path"], summary, dry_run=bool(args.dry_run))
        print_stage("Run Blocked")
        print(f"stage={error.stage}", flush=True)
        print(f"reason={error.reason}", flush=True)
        return 2
    except subprocess.CalledProcessError as error:
        summary["failed_command"] = quote_command([str(item) for item in list(error.cmd or [])])
        summary["failed_return_code"] = int(error.returncode or 1)
        summary["overall_status"] = "failed"
        summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
        save_summary(layout["summary_path"], summary, dry_run=bool(args.dry_run))
        print_stage("Run Failed")
        print(f"command={summary['failed_command']}", flush=True)
        print(f"return_code={summary['failed_return_code']}", flush=True)
        return int(error.returncode or 1)

    summary["overall_status"] = "completed" if autoplay_return_code == 0 else "completed_with_live_loop_failure"
    summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    save_summary(layout["summary_path"], summary, dry_run=bool(args.dry_run))
    print_final_summary(summary)

    if autoplay_return_code != 0:
        print("")
        print(f"Autoplay ended with non-zero code {autoplay_return_code}, but postprocess/training still completed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
