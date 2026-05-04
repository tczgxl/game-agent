from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import (
    COMBAT_ENCOUNTER_EVAL_REPORT,
    COMBAT_ENCOUNTER_LABELS,
    COMBAT_ENCOUNTER_TRAINING_LABELS,
    COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS,
    COMBAT_LINEAR_CANDIDATE_POLICY,
    COMBAT_LINEAR_POLICY,
    COMBAT_MLP_CANDIDATE_POLICY,
    COMBAT_MLP_POLICY,
    COMBAT_PROMOTION_GAP_REPORT_JSON,
    COMBAT_PROMOTION_GAP_REPORT_MD,
    COMBAT_RL_DATASET,
    COMBAT_TEACHER_EVAL_REPORT,
    COMBAT_TEACHER_LABELS,
    COMBAT_TURN_INTENT_REPORT_JSON,
    COMBAT_TURN_INTENT_REPORT_MD,
    COMBAT_TRANSITION_DATASET,
    LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR,
    OUTCOME_DASHBOARD_DIR,
)

DEFAULT_DATASET = COMBAT_RL_DATASET
DEFAULT_MLP_POLICY = COMBAT_MLP_POLICY
DEFAULT_LINEAR_POLICY = COMBAT_LINEAR_POLICY
DEFAULT_TRANSITION_DATASET = COMBAT_TRANSITION_DATASET
DEFAULT_TEACHER_LABELS = COMBAT_TEACHER_LABELS
DEFAULT_ENCOUNTER_QUEUE_FILE = LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR / "latest_queue.json"
DEFAULT_ENCOUNTER_LABELS = COMBAT_ENCOUNTER_LABELS
DEFAULT_ENCOUNTER_TRAINING_LABELS = COMBAT_ENCOUNTER_TRAINING_LABELS
DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS = COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS
DEFAULT_ENCOUNTER_EVAL_REPORT = COMBAT_ENCOUNTER_EVAL_REPORT
DEFAULT_TEACHER_EVAL_REPORT = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_TURN_INTENT_REPORT_JSON = COMBAT_TURN_INTENT_REPORT_JSON
DEFAULT_TURN_INTENT_REPORT_MD = COMBAT_TURN_INTENT_REPORT_MD
DEFAULT_PROMOTION_GAP_REPORT_JSON = COMBAT_PROMOTION_GAP_REPORT_JSON
DEFAULT_PROMOTION_GAP_REPORT_MD = COMBAT_PROMOTION_GAP_REPORT_MD
DEFAULT_OUTCOME_DASHBOARD_DIR = OUTCOME_DASHBOARD_DIR
DEFAULT_MIN_TEACHER_LABEL_ROWS = 16
DEFAULT_MIN_FILTERED_TEACHER_LABEL_ROWS = 4
DEFAULT_POLICY_MIN_SAMPLES = 128
DEFAULT_POLICY_MIN_PLAY_CARD_ROWS = 64
DEFAULT_PROMOTION_MIN_EVAL_ROWS = DEFAULT_POLICY_MIN_SAMPLES
DEFAULT_PROMOTION_MIN_ACCURACY = 0.55
DEFAULT_PROMOTION_MIN_PAIRWISE_ACCURACY = 0.65
DEFAULT_PROMOTION_MIN_LIVE_CAPTURE_ACCURACY = 0.0
DEFAULT_PROMOTION_MIN_LIVE_CAPTURE_ROWS = 0
DEFAULT_PROMOTION_LIVE_CAPTURE_TAG = "live_coach"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Refresh the STS2 combat RL dataset, train a policy, and run smoke validation."
    )
    parser.add_argument(
        "--dataset-profile",
        choices=("smoke", "captured", "hybrid"),
        default="hybrid",
        help=(
            "Preset dataset scope when --include-smoke/--include-captured are not explicitly set. "
            "hybrid = smoke + captured."
        ),
    )
    parser.add_argument(
        "--include-smoke",
        action="store_true",
        help="Include the built-in smoke fixture during export.",
    )
    parser.add_argument(
        "--include-captured",
        action="store_true",
        help="Include fixtures/captured during export.",
    )
    parser.add_argument(
        "--dataset-output",
        default=str(DEFAULT_DATASET),
        help="Output path for the exported combat dataset JSONL.",
    )
    parser.add_argument(
        "--transition-output",
        default=str(DEFAULT_TRANSITION_DATASET),
        help="Output path for the exported combat transition dataset JSONL.",
    )
    parser.add_argument(
        "--outcome-dashboard-output-dir",
        default=str(DEFAULT_OUTCOME_DASHBOARD_DIR),
        help="Directory where the combat outcome dashboard artifacts will be written.",
    )
    parser.add_argument(
        "--skip-outcome-dashboard",
        action="store_true",
        help="Skip rendering the combat encounter outcome dashboard after transition export.",
    )
    parser.add_argument(
        "--turn-intent-report-output-json",
        default=str(DEFAULT_TURN_INTENT_REPORT_JSON),
        help="Output JSON path for the combat turn-intent slice report.",
    )
    parser.add_argument(
        "--turn-intent-report-output-md",
        default=str(DEFAULT_TURN_INTENT_REPORT_MD),
        help="Output Markdown path for the combat turn-intent slice report.",
    )
    parser.add_argument(
        "--skip-turn-intent-report",
        action="store_true",
        help="Skip rendering the combat turn-intent slice report after dataset export.",
    )
    parser.add_argument(
        "--promotion-gap-report-output-json",
        default=str(DEFAULT_PROMOTION_GAP_REPORT_JSON),
        help="Output JSON path for the combat promotion-gap checklist report.",
    )
    parser.add_argument(
        "--promotion-gap-report-output-md",
        default=str(DEFAULT_PROMOTION_GAP_REPORT_MD),
        help="Output Markdown path for the combat promotion-gap checklist report.",
    )
    parser.add_argument(
        "--promotion-gap-max-items",
        type=int,
        default=8,
        help="Maximum checklist items to keep in the promotion-gap report.",
    )
    parser.add_argument(
        "--skip-promotion-gap-report",
        action="store_true",
        help="Skip rendering the combat promotion-gap checklist report before finishing refresh.",
    )
    parser.add_argument(
        "--rebuild-sessions-from-captured",
        action="store_true",
        help="Replay captured live-coach states into transition sessions before refreshing teacher assets.",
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
        "--teacher-label-output",
        default=str(DEFAULT_TEACHER_LABELS),
        help="Output path for exported combat teacher labels JSONL.",
    )
    parser.add_argument(
        "--include-latest-label-queue",
        action="store_true",
        help="Also load the adapter runtime live_coach_label_queue/latest_queue.json file during dataset export.",
    )
    parser.add_argument(
        "--teacher-labels",
        action="append",
        default=[],
        help="Optional combat_teacher_label JSON/JSONL file or directory to merge into exported training data.",
    )
    parser.add_argument(
        "--include-teacher-labels",
        action="store_true",
        help="Also load the adapter runtime combat_teacher_labels.jsonl file during dataset export if it exists.",
    )
    parser.add_argument(
        "--skip-live-capture-encounter-labels",
        action="store_true",
        help=(
            "Do not auto-merge the adapter runtime combat_live_capture_encounter_labels_training.jsonl file. "
            "By default the refresh pipeline includes that reviewed encounter label set when it exists."
        ),
    )
    parser.add_argument(
        "--high-disagreement-reviewed-labels",
        default=str(DEFAULT_HIGH_DISAGREEMENT_REVIEWED_LABELS),
        help=(
            "Path to reviewed high-disagreement teacher labels JSON/JSONL. "
            "Defaults to the adapter runtime combat_high_disagreement_review_labels.jsonl file."
        ),
    )
    parser.add_argument(
        "--skip-high-disagreement-reviewed-labels",
        action="store_true",
        help=(
            "Do not auto-merge the adapter runtime combat_high_disagreement_review_labels.jsonl file. "
            "By default the refresh pipeline includes this reviewed high-disagreement label set when it exists."
        ),
    )
    parser.add_argument(
        "--skip-live-capture-encounter-refresh",
        action="store_true",
        help=(
            "Skip rebuilding reviewed live-capture encounter labels from the latest encounter queue. "
            "By default refresh re-exports and re-filters that label set when the queue is present."
        ),
    )
    parser.add_argument(
        "--live-capture-encounter-queue-file",
        default=str(DEFAULT_ENCOUNTER_QUEUE_FILE),
        help="Path to runtime combat_live_capture_encounter_queue/latest_queue.json.",
    )
    parser.add_argument(
        "--live-capture-encounter-label-output",
        default=str(DEFAULT_ENCOUNTER_LABELS),
        help="Output path for exported reviewed live-capture encounter labels JSONL.",
    )
    parser.add_argument(
        "--live-capture-encounter-eval-report",
        default=str(DEFAULT_ENCOUNTER_EVAL_REPORT),
        help="Benchmark eval report JSON used to gate reviewed live-capture encounter labels.",
    )
    parser.add_argument(
        "--disable-encounter-pending-auto-labels",
        action="store_true",
        help="Disable guarded auto-export for pending encounter queue rows during refresh.",
    )
    parser.add_argument(
        "--encounter-pending-min-next-distinct-gap",
        type=float,
        default=6.0,
        help="Minimum next_distinct_gap used by guarded pending auto-label export.",
    )
    parser.add_argument(
        "--encounter-pending-min-confidence",
        type=float,
        default=0.35,
        help="Minimum recommendation confidence used by guarded pending auto-label export.",
    )
    parser.add_argument(
        "--encounter-pending-max-equivalent-top-count",
        type=int,
        default=1,
        help="Maximum equivalent top choice count used by guarded pending auto-label export.",
    )
    parser.add_argument(
        "--encounter-pending-allowed-profile",
        action="append",
        default=[],
        help=(
            "Optional encounter profile id allow-list for pending auto-label export. "
            "Can be repeated."
        ),
    )
    parser.add_argument(
        "--label-queue",
        action="append",
        default=[],
        help="Optional labeled queue JSON file or directory to pass through to export_combat_rl_samples.py.",
    )
    parser.add_argument(
        "--policy-kind",
        choices=("mlp", "linear"),
        default="linear",
        help="Which baseline policy to train. Defaults to linear.",
    )
    parser.add_argument(
        "--policy-output",
        default="",
        help="Optional override for the trained candidate policy output path.",
    )
    parser.add_argument(
        "--promote-policy",
        action="store_true",
        help=(
            "After successful validation, copy the trained candidate policy into the default runtime policy path. "
            "By default refresh only produces a candidate artifact and does not overwrite the live runtime policy."
        ),
    )
    parser.add_argument(
        "--promotion-min-eval-rows",
        type=int,
        default=DEFAULT_PROMOTION_MIN_EVAL_ROWS,
        help="Minimum offline-eval rows required before --promote-policy is allowed.",
    )
    parser.add_argument(
        "--promotion-min-accuracy",
        type=float,
        default=DEFAULT_PROMOTION_MIN_ACCURACY,
        help="Minimum offline-eval accuracy required before --promote-policy is allowed.",
    )
    parser.add_argument(
        "--promotion-min-pairwise-accuracy",
        type=float,
        default=DEFAULT_PROMOTION_MIN_PAIRWISE_ACCURACY,
        help="Minimum offline-eval pairwise accuracy required before --promote-policy is allowed.",
    )
    parser.add_argument(
        "--promotion-live-capture-tag",
        default=DEFAULT_PROMOTION_LIVE_CAPTURE_TAG,
        help=(
            "Capture tag key to use for optional live-capture promotion gating "
            "(for example: live_coach, screen_combat, auto_capture)."
        ),
    )
    parser.add_argument(
        "--promotion-min-live-capture-accuracy",
        type=float,
        default=DEFAULT_PROMOTION_MIN_LIVE_CAPTURE_ACCURACY,
        help=(
            "Optional minimum accuracy floor on --promotion-live-capture-tag before "
            "--promote-policy is allowed. Default 0 disables this gate."
        ),
    )
    parser.add_argument(
        "--promotion-min-live-capture-rows",
        type=int,
        default=DEFAULT_PROMOTION_MIN_LIVE_CAPTURE_ROWS,
        help=(
            "Optional minimum evaluated rows on --promotion-live-capture-tag before "
            "--promote-policy is allowed. Default 0 disables this gate."
        ),
    )
    parser.add_argument(
        "--policy-min-samples",
        type=int,
        default=DEFAULT_POLICY_MIN_SAMPLES,
        help="Minimum usable dataset rows required by the policy trainer.",
    )
    parser.add_argument(
        "--policy-min-play-card-samples",
        type=int,
        default=DEFAULT_POLICY_MIN_PLAY_CARD_ROWS,
        help="Minimum usable dataset rows whose teacher action is play_card.",
    )
    parser.add_argument(
        "--allow-small-policy-dataset",
        action="store_true",
        help="Allow policy training to continue even when the trainer's dataset-health floors are missed.",
    )
    parser.add_argument(
        "--teacher-label-weight",
        type=float,
        default=16.0,
        help="Training weight to pass through for rows whose teacher_source=teacher_label_asset.",
    )
    parser.add_argument(
        "--local-teacher-weight",
        type=float,
        default=0.25,
        help="Training weight to pass through for rows whose teacher_source=local_teacher.",
    )
    parser.add_argument(
        "--manual-label-weight",
        type=float,
        default=12.0,
        help="Training weight to pass through for rows whose teacher_source=manual_label_queue.",
    )
    parser.add_argument(
        "--teacher-approved-rank-1-weight",
        type=float,
        default=1.0,
        help="Extra training multiplier for teacher rows whose approved/chosen rank is 1.",
    )
    parser.add_argument(
        "--teacher-approved-rank-2-weight",
        type=float,
        default=1.0,
        help="Extra training multiplier for teacher rows whose approved/chosen rank is 2.",
    )
    parser.add_argument(
        "--teacher-approved-rank-3-weight",
        type=float,
        default=1.0,
        help="Extra training multiplier for teacher rows whose approved/chosen rank is 3.",
    )
    parser.add_argument(
        "--focus-encounter",
        action="append",
        default=[],
        help=(
            "Encounter profile id or encounter signature to emphasize during training. "
            "Can be repeated."
        ),
    )
    parser.add_argument(
        "--focus-encounter-weight",
        type=float,
        default=3.0,
        help="Additional multiplier for rows matching --focus-encounter.",
    )
    parser.add_argument(
        "--low-hp-loss-threshold",
        type=float,
        default=0.12,
        help="Rows at or below this normalized HP loss are treated as high-value lines.",
    )
    parser.add_argument(
        "--low-hp-loss-weight",
        type=float,
        default=2.0,
        help="Multiplier for rows whose normalized HP loss is at or below --low-hp-loss-threshold.",
    )
    parser.add_argument(
        "--high-hp-loss-threshold",
        type=float,
        default=0.30,
        help="Rows at or above this normalized HP loss are treated as poor trades.",
    )
    parser.add_argument(
        "--high-hp-loss-weight",
        type=float,
        default=0.6,
        help="Multiplier for rows whose normalized HP loss is at or above --high-hp-loss-threshold.",
    )
    parser.add_argument(
        "--reward-weight-scale",
        type=float,
        default=0.35,
        help="Scale used to convert turn_reward into training sample weight.",
    )
    parser.add_argument(
        "--intent-zero-loss-weight",
        type=float,
        default=1.15,
        help="Training multiplier for turn_intent_class=output_zero_loss rows.",
    )
    parser.add_argument(
        "--intent-low-loss-weight",
        type=float,
        default=1.05,
        help="Training multiplier for turn_intent_class=output_low_loss rows.",
    )
    parser.add_argument(
        "--intent-mid-loss-weight",
        type=float,
        default=0.95,
        help="Training multiplier for turn_intent_class=output_mid_loss rows.",
    )
    parser.add_argument(
        "--intent-all-in-weight",
        type=float,
        default=0.9,
        help="Training multiplier for turn_intent_class=output_all_in rows.",
    )
    parser.add_argument(
        "--intent-transition-weight",
        type=float,
        default=1.2,
        help="Training multiplier for turn_intent_class=transition_setup rows.",
    )
    parser.add_argument(
        "--intent-cycle-weight",
        type=float,
        default=1.25,
        help="Training multiplier for turn_intent_class=cycle_setup rows.",
    )
    parser.add_argument(
        "--intent-finisher-weight",
        type=float,
        default=1.35,
        help="Training multiplier for turn_intent_class=boss_finisher rows.",
    )
    parser.add_argument(
        "--skip-audit",
        action="store_true",
        help="Skip dataset audit after export.",
    )
    parser.add_argument(
        "--skip-transition-export",
        action="store_true",
        help="Skip refreshing the adapter runtime combat_transition_dataset.jsonl file from recorded transition sessions.",
    )
    parser.add_argument(
        "--skip-teacher-export",
        action="store_true",
        help="Skip refreshing the adapter runtime combat_teacher_labels.jsonl file from transition rows.",
    )
    parser.add_argument(
        "--skip-captured-audit",
        action="store_true",
        help="Skip auditing fixtures/captured before export.",
    )
    parser.add_argument(
        "--skip-eval",
        action="store_true",
        help="Skip policy-vs-dataset evaluation after training.",
    )
    parser.add_argument(
        "--skip-smoke",
        action="store_true",
        help="Skip post-train smoke validation.",
    )
    parser.add_argument(
        "--smoke-force-rl",
        action="store_true",
        help="Also run smoke validation with STS2_RL_MIN_CONFIDENCE=0 to force the RL path.",
    )
    parser.add_argument(
        "--train-arg",
        action="append",
        default=[],
        help="Extra argument to pass to the selected training script. Can be repeated.",
    )
    parser.add_argument(
        "--allow-invalid-rows",
        action="store_true",
        help="Keep exported rows even when they have no candidates or no teacher-mapped candidate.",
    )
    parser.add_argument(
        "--teacher-min-confidence",
        type=float,
        default=0.6,
        help="Minimum inferred transition confidence when exporting combat teacher labels.",
    )
    parser.add_argument(
        "--teacher-label-min-rows",
        type=int,
        default=DEFAULT_MIN_TEACHER_LABEL_ROWS,
        help=(
            "Minimum teacher-label rows before they are merged into the main training dataset. "
            "Below this floor they are refreshed but skipped by default."
        ),
    )
    parser.add_argument(
        "--allow-small-teacher-label-set",
        action="store_true",
        help="Allow teacher labels to be merged into the training dataset even when below the minimum row floor.",
    )
    parser.add_argument(
        "--allow-ungated-teacher-labels",
        action="store_true",
        help="Merge refreshed teacher labels directly without benchmark-tag quality gating.",
    )
    parser.add_argument(
        "--teacher-tag-min-accuracy",
        type=float,
        default=0.75,
        help="Minimum benchmark accuracy required for a teacher decision tag to be merged into training.",
    )
    parser.add_argument(
        "--teacher-tag-min-cases",
        type=int,
        default=4,
        help="Minimum benchmark case count required for a teacher decision tag to be merged into training.",
    )
    parser.add_argument(
        "--teacher-training-min-rows",
        type=int,
        default=DEFAULT_MIN_FILTERED_TEACHER_LABEL_ROWS,
        help="Minimum filtered teacher-label rows required after quality gating before training merge.",
    )
    return parser.parse_args()


def run_step(title: str, command: list[str], env: dict[str, str] | None = None) -> None:
    print(f"\n=== {title} ===", flush=True)
    print("Command:", " ".join(command), flush=True)
    subprocess.run(command, check=True, env=env)


def build_policy_output(args: argparse.Namespace) -> Path:
    if args.policy_output:
        return Path(args.policy_output).resolve()
    if args.policy_kind == "linear":
        return COMBAT_LINEAR_CANDIDATE_POLICY.resolve()
    return COMBAT_MLP_CANDIDATE_POLICY.resolve()


def build_runtime_policy_path(args: argparse.Namespace) -> Path:
    if args.policy_kind == "linear":
        return DEFAULT_LINEAR_POLICY.resolve()
    return DEFAULT_MLP_POLICY.resolve()


def count_jsonl_rows(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            if raw_line.strip():
                count += 1
    return count


def count_teacher_label_records(path: Path) -> int:
    resolved = path.resolve()
    if not resolved.exists():
        return 0
    if resolved.is_dir():
        total = 0
        for item in resolved.rglob("*"):
            if item.is_file() and item.suffix.lower() in {".json", ".jsonl"}:
                total += count_teacher_label_records(item)
        return total
    if resolved.suffix.lower() == ".jsonl":
        return count_jsonl_rows(resolved)
    if resolved.suffix.lower() != ".json":
        return 0
    payload = json.loads(resolved.read_text(encoding="utf-8-sig"))
    if isinstance(payload, list):
        return sum(1 for item in payload if isinstance(item, dict))
    if isinstance(payload, dict):
        return 1
    return 0


def load_json_object(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return payload


def write_json_object(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def summarize_eval_report(report: dict[str, Any]) -> dict[str, Any]:
    summary = {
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
    tag_rows = [
        item
        for item in list(report.get("accuracy_by_capture_tag", []) or [])
        if isinstance(item, dict) and int(item.get("total", 0) or 0) >= 10
    ]
    summary["weak_capture_tags"] = [
        {
            "key": str(item.get("key", "") or "unknown"),
            "accuracy": round(float(item.get("accuracy", 0.0) or 0.0), 6),
            "total": int(item.get("total", 0) or 0),
        }
        for item in sorted(tag_rows, key=lambda row: (float(row.get("accuracy", 0.0) or 0.0), -int(row.get("total", 0) or 0)))[:8]
    ]
    capture_tag_metrics: dict[str, dict[str, Any]] = {}
    for item in list(report.get("accuracy_by_capture_tag", []) or []):
        if not isinstance(item, dict):
            continue
        key = str(item.get("key", "") or "unknown")
        capture_tag_metrics[key] = {
            "key": key,
            "accuracy": round(float(item.get("accuracy", 0.0) or 0.0), 6),
            "total": int(item.get("total", 0) or 0),
            "correct": int(item.get("correct", 0) or 0),
        }
    summary["capture_tag_metrics"] = capture_tag_metrics
    live_capture = dict(capture_tag_metrics.get("live_coach", {}) or {})
    summary["live_capture_accuracy"] = float(live_capture.get("accuracy", 0.0) or 0.0)
    summary["live_capture_rows"] = int(live_capture.get("total", 0) or 0)
    encounter_rows = [
        item
        for item in list(report.get("accuracy_by_encounter_signature", []) or [])
        if isinstance(item, dict) and int(item.get("total", 0) or 0) >= 10
    ]
    summary["weak_encounter_signatures"] = [
        {
            "key": str(item.get("key", "") or "unknown"),
            "accuracy": round(float(item.get("accuracy", 0.0) or 0.0), 6),
            "total": int(item.get("total", 0) or 0),
        }
        for item in sorted(
            encounter_rows,
            key=lambda row: (float(row.get("accuracy", 0.0) or 0.0), -int(row.get("total", 0) or 0)),
        )[:8]
    ]
    return summary


def attach_policy_refresh_metadata(path: Path, refresh_summary: dict[str, Any]) -> None:
    if not path.exists() or path.suffix.lower() != ".json":
        return
    payload = load_json_object(path)
    metadata = dict(payload.get("metadata", {}) or {})
    metadata["refresh_summary"] = refresh_summary
    payload["metadata"] = metadata
    write_json_object(path, payload)


def compute_allowed_teacher_tags(
    report: dict[str, Any],
    *,
    min_tag_accuracy: float,
    min_tag_cases: int,
) -> list[str]:
    by_tag = report.get("by_tag", {}) if isinstance(report.get("by_tag"), dict) else {}
    allowed: list[str] = []
    for tag, stats in sorted(by_tag.items()):
        if not isinstance(stats, dict):
            continue
        total = int(stats.get("total", 0) or 0)
        accuracy = float(stats.get("accuracy", 0.0) or 0.0)
        if total < int(min_tag_cases):
            continue
        if accuracy < float(min_tag_accuracy):
            continue
        allowed.append(str(tag))
    return allowed


def update_stage(stages: dict[str, Any], stage_key: str, *, status: str, **fields: Any) -> dict[str, Any]:
    stage = dict(stages.get(stage_key, {}) or {})
    stage["status"] = status
    for key, value in fields.items():
        if value is not None:
            stage[key] = value
    stages[stage_key] = stage
    return stage


def run_tracked_step(
    stages: dict[str, Any],
    stage_key: str,
    title: str,
    command: list[str],
    *,
    env: dict[str, str] | None = None,
) -> None:
    update_stage(stages, stage_key, status="running", title=title, command=" ".join(command))
    try:
        run_step(title, command, env=env)
    except subprocess.CalledProcessError as error:
        update_stage(
            stages,
            stage_key,
            status="failed",
            title=title,
            command=" ".join([str(item) for item in list(error.cmd or command)]),
            return_code=int(error.returncode or 1),
        )
        raise
    update_stage(stages, stage_key, status="succeeded", title=title, command=" ".join(command))


def evaluate_promotion_gate(
    *,
    trainer_dataset_summary: dict[str, Any],
    offline_eval_summary: dict[str, Any] | None,
    smoke_validated: bool,
    min_eval_rows: int,
    min_accuracy: float,
    min_pairwise_accuracy: float,
    live_capture_tag: str,
    min_live_capture_accuracy: float,
    min_live_capture_rows: int,
) -> dict[str, Any]:
    reasons: list[str] = []
    trainer_health = dict(trainer_dataset_summary.get("health", {}) or {})
    trainer_health_status = str(trainer_health.get("status", "unknown") or "unknown").strip().lower()
    if not trainer_dataset_summary:
        reasons.append("trainer metadata is missing dataset_summary, so policy health could not be verified")
    elif trainer_health_status != "ok":
        health_errors = list(trainer_health.get("errors", []) or [])
        if health_errors:
            reasons.append("; ".join(str(item) for item in health_errors if str(item).strip()))
        else:
            reasons.append(f"trainer reported dataset_health={trainer_health_status}")

    if offline_eval_summary is None:
        reasons.append("offline eval report is missing or was skipped")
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
        capture_tag_metrics = (
            offline_eval_summary.get("capture_tag_metrics", {})
            if isinstance(offline_eval_summary.get("capture_tag_metrics"), dict)
            else {}
        )
        live_capture_key = str(live_capture_tag or "live_coach").strip() or "live_coach"
        live_capture_metrics = (
            capture_tag_metrics.get(live_capture_key, {})
            if isinstance(capture_tag_metrics.get(live_capture_key), dict)
            else {}
        )
        live_capture_accuracy = float(live_capture_metrics.get("accuracy", 0.0) or 0.0)
        live_capture_rows = int(live_capture_metrics.get("total", 0) or 0)
        if max(0, int(min_live_capture_rows)) > 0 and live_capture_rows < max(0, int(min_live_capture_rows)):
            reasons.append(
                f"offline eval {live_capture_key} rows below promotion floor "
                f"({live_capture_rows} < {max(0, int(min_live_capture_rows))})"
            )
        if float(min_live_capture_accuracy) > 0.0 and live_capture_accuracy < float(min_live_capture_accuracy):
            reasons.append(
                f"offline eval {live_capture_key} accuracy below promotion floor "
                f"({live_capture_accuracy:.4f} < {float(min_live_capture_accuracy):.4f})"
            )

    if not smoke_validated:
        reasons.append("smoke validation did not run, so promotion is blocked")

    return {
        "status": "ok" if not reasons else "blocked",
        "reasons": reasons,
        "trainer_dataset_health": trainer_health_status,
        "min_eval_rows": max(1, int(min_eval_rows)),
        "min_accuracy": float(min_accuracy),
        "min_pairwise_accuracy": float(min_pairwise_accuracy),
        "live_capture_tag": str(live_capture_tag or "live_coach"),
        "min_live_capture_accuracy": float(min_live_capture_accuracy),
        "min_live_capture_rows": max(0, int(min_live_capture_rows)),
        "smoke_validated": bool(smoke_validated),
    }


def main() -> int:
    args = parse_args()
    started_at = datetime.now(timezone.utc).isoformat()
    stages: dict[str, Any] = {}
    dataset_output = Path(args.dataset_output).resolve()
    transition_output = Path(args.transition_output).resolve()
    outcome_dashboard_output_dir = Path(args.outcome_dashboard_output_dir).resolve()
    turn_intent_report_output_json = Path(args.turn_intent_report_output_json).resolve()
    turn_intent_report_output_md = Path(args.turn_intent_report_output_md).resolve()
    promotion_gap_report_output_json = Path(args.promotion_gap_report_output_json).resolve()
    promotion_gap_report_output_md = Path(args.promotion_gap_report_output_md).resolve()
    teacher_label_output = Path(args.teacher_label_output).resolve()
    encounter_queue_path = Path(args.live_capture_encounter_queue_file).resolve()
    encounter_label_output = Path(args.live_capture_encounter_label_output).resolve()
    encounter_training_output = encounter_label_output.with_name(
        f"{encounter_label_output.stem}_training.jsonl"
    )
    high_disagreement_reviewed_labels_path = Path(args.high_disagreement_reviewed_labels).resolve()
    encounter_eval_report_path = Path(args.live_capture_encounter_eval_report).resolve()
    teacher_eval_report_path = (
        transition_output.with_name(f"{transition_output.stem}_teacher_eval_report.json")
        if (
            transition_output != DEFAULT_TRANSITION_DATASET.resolve()
            or teacher_label_output != DEFAULT_TEACHER_LABELS.resolve()
        )
        else DEFAULT_TEACHER_EVAL_REPORT.resolve()
    )
    filtered_teacher_label_output = teacher_label_output.with_name(f"{teacher_label_output.stem}_training.jsonl")
    candidate_policy_output = build_policy_output(args)
    runtime_policy_output = build_runtime_policy_path(args)
    eval_report_output = candidate_policy_output.with_name(f"{candidate_policy_output.stem}_eval_report.json")
    refresh_summary_output = candidate_policy_output.with_name(f"{candidate_policy_output.stem}_refresh_summary.json")
    if args.promote_policy and args.skip_smoke:
        raise ValueError("--promote-policy requires smoke validation; remove --skip-smoke or disable promotion.")
    if args.promote_policy and args.skip_eval:
        raise ValueError("--promote-policy requires offline eval; remove --skip-eval or disable promotion.")
    if args.rebuild_sessions_from_captured and args.skip_transition_export:
        raise ValueError(
            "--rebuild-sessions-from-captured requires transition export; remove --skip-transition-export."
        )

    export_script = (SCRIPTS_DIR / "export_combat_rl_samples.py").resolve()
    transition_script = (SCRIPTS_DIR / "export_combat_transition_dataset.py").resolve()
    outcome_dashboard_script = (SCRIPTS_DIR / "render_combat_outcome_dashboard.py").resolve()
    turn_intent_report_script = (SCRIPTS_DIR / "render_combat_turn_intent_report.py").resolve()
    promotion_gap_report_script = (SCRIPTS_DIR / "render_combat_promotion_gap_report.py").resolve()
    teacher_script = (SCRIPTS_DIR / "export_combat_teacher_labels.py").resolve()
    encounter_export_script = (SCRIPTS_DIR / "export_live_capture_encounter_labels.py").resolve()
    teacher_refresh_script = (SCRIPTS_DIR / "refresh_combat_teacher_assets.py").resolve()
    filter_teacher_labels_script = (SCRIPTS_DIR / "filter_combat_teacher_labels.py").resolve()
    audit_script = (SCRIPTS_DIR / "audit_combat_rl_dataset.py").resolve()
    audit_captured_script = (SCRIPTS_DIR / "audit_captured_fixtures.py").resolve()
    eval_script = (SCRIPTS_DIR / "evaluate_combat_rl_policy.py").resolve()
    smoke_script = (SCRIPTS_DIR / "smoke_fast_decisions.py").resolve()
    train_script = (
        (SCRIPTS_DIR / "train_combat_linear_ranker.py").resolve()
        if args.policy_kind == "linear"
        else (SCRIPTS_DIR / "train_combat_mlp_ranker.py").resolve()
    )

    explicit_scope = bool(args.include_smoke or args.include_captured)
    if explicit_scope:
        include_smoke = bool(args.include_smoke)
        include_captured = bool(args.include_captured)
    else:
        include_smoke = args.dataset_profile in {"smoke", "hybrid"}
        include_captured = args.dataset_profile in {"captured", "hybrid"}

    export_command = [sys.executable, str(export_script), "--output", str(dataset_output)]
    if include_smoke:
        export_command.append("--include-smoke")
    if include_captured:
        export_command.append("--include-captured")
    if args.include_latest_label_queue:
        export_command.append("--include-latest-label-queue")
    for label_queue_path in list(args.label_queue or []):
        if str(label_queue_path).strip():
            export_command.extend(["--label-queue", str(label_queue_path)])
    if not args.allow_invalid_rows:
        export_command.extend(
            [
                "--drop-rows-without-candidates",
                "--drop-rows-without-teacher-candidate",
            ]
        )

    if not args.skip_captured_audit and audit_captured_script.exists():
        run_tracked_step(
            stages,
            "audit_captured_fixtures",
            "Audit Captured Fixtures",
            [sys.executable, str(audit_captured_script)],
        )
    elif args.skip_captured_audit:
        update_stage(stages, "audit_captured_fixtures", status="skipped", reason="--skip-captured-audit")
    else:
        update_stage(stages, "audit_captured_fixtures", status="skipped", reason="audit_captured_fixtures.py is missing")

    if args.rebuild_sessions_from_captured and teacher_refresh_script.exists():
        teacher_refresh_command = [
            sys.executable,
            str(teacher_refresh_script),
            "--transition-output",
            str(transition_output),
            "--teacher-output",
            str(teacher_label_output),
            "--teacher-min-confidence",
            str(args.teacher_min_confidence),
            "--teacher-eval-report-json",
            str(teacher_eval_report_path),
        ]
        if (
            transition_output != DEFAULT_TRANSITION_DATASET.resolve()
            or teacher_label_output != DEFAULT_TEACHER_LABELS.resolve()
        ):
            teacher_refresh_command.extend(
                [
                    "--audit-report-json",
                    str(transition_output.with_name(f"{transition_output.stem}_teacher_assets_report.json")),
                    "--audit-report-md",
                    str(transition_output.with_name(f"{transition_output.stem}_teacher_assets_report.md")),
                ]
            )
        if args.skip_teacher_export:
            teacher_refresh_command.append("--skip-teacher-export")
        if args.replay_latest_only:
            teacher_refresh_command.append("--replay-latest-only")
            teacher_refresh_command.extend(["--replay-history-context", str(max(1, int(args.replay_history_context or 1)))])
        for captured_state_dir in list(args.captured_state_dir or []):
            if str(captured_state_dir).strip():
                teacher_refresh_command.extend(["--captured-state-dir", str(captured_state_dir)])
        teacher_refresh_command.append("--rebuild-sessions-from-captured")
        run_tracked_step(stages, "refresh_teacher_assets", "Refresh Combat Teacher Assets", teacher_refresh_command)
    elif args.rebuild_sessions_from_captured:
        update_stage(stages, "refresh_teacher_assets", status="skipped", reason="refresh_combat_teacher_assets.py is missing")
    else:
        update_stage(stages, "refresh_teacher_assets", status="skipped", reason="--rebuild-sessions-from-captured not requested")

    if not args.skip_transition_export and not args.rebuild_sessions_from_captured and transition_script.exists():
        run_tracked_step(
            stages,
            "export_transition_dataset",
            "Export Combat Transition Dataset",
            [
                sys.executable,
                str(transition_script),
                "--output",
                str(transition_output),
                "--combat-only",
            ],
        )
        if transition_output.exists():
            update_stage(
                stages,
                "export_transition_dataset",
                status="succeeded",
                rows_written=int(count_jsonl_rows(transition_output) or 0),
                output=str(transition_output),
            )
    elif args.skip_transition_export:
        update_stage(stages, "export_transition_dataset", status="skipped", reason="--skip-transition-export")
    elif args.rebuild_sessions_from_captured:
        update_stage(stages, "export_transition_dataset", status="skipped", reason="transition export is handled inside teacher asset refresh")
    else:
        update_stage(stages, "export_transition_dataset", status="skipped", reason="export_combat_transition_dataset.py is missing")

    if not args.skip_teacher_export and not args.rebuild_sessions_from_captured and teacher_script.exists():
        if not transition_output.exists():
            raise FileNotFoundError(
                f"Teacher label export requires a transition dataset at {transition_output}. "
                "Run transition export first or pass --skip-teacher-export."
            )
        run_tracked_step(
            stages,
            "export_teacher_labels",
            "Export Combat Teacher Labels",
            [
                sys.executable,
                str(teacher_script),
                "--input",
                str(transition_output),
                "--output",
                str(teacher_label_output),
                "--min-confidence",
                str(args.teacher_min_confidence),
            ],
        )
        update_stage(
            stages,
            "export_teacher_labels",
            status="succeeded",
            rows_written=int(count_teacher_label_records(teacher_label_output) or 0),
            output=str(teacher_label_output),
        )
    elif args.skip_teacher_export:
        update_stage(stages, "export_teacher_labels", status="skipped", reason="--skip-teacher-export")
    elif args.rebuild_sessions_from_captured:
        update_stage(stages, "export_teacher_labels", status="skipped", reason="teacher export is handled inside teacher asset refresh")
    else:
        update_stage(stages, "export_teacher_labels", status="skipped", reason="export_combat_teacher_labels.py is missing")

    if not args.skip_outcome_dashboard and transition_output.exists() and outcome_dashboard_script.exists():
        run_tracked_step(
            stages,
            "render_outcome_dashboard",
            "Render Combat Outcome Dashboard",
            [
                sys.executable,
                str(outcome_dashboard_script),
                "--input",
                str(transition_output),
                "--output-dir",
                str(outcome_dashboard_output_dir),
                "--title",
                "STS2 Combat Outcome Dashboard",
            ],
        )
        update_stage(
            stages,
            "render_outcome_dashboard",
            status="succeeded",
            output_dir=str(outcome_dashboard_output_dir),
        )
    elif args.skip_outcome_dashboard:
        update_stage(stages, "render_outcome_dashboard", status="skipped", reason="--skip-outcome-dashboard")
    elif not transition_output.exists():
        update_stage(stages, "render_outcome_dashboard", status="skipped", reason="transition dataset is missing")
    else:
        update_stage(stages, "render_outcome_dashboard", status="skipped", reason="render_combat_outcome_dashboard.py is missing")

    encounter_teacher_label_paths: list[Path] = []
    encounter_label_warning = ""
    encounter_label_row_count = 0
    if not args.skip_live_capture_encounter_refresh:
        if not encounter_queue_path.exists():
            encounter_label_warning = (
                "Reviewed encounter queue is missing at "
                f"{encounter_queue_path}; skipping encounter-label refresh."
            )
        elif not encounter_export_script.exists():
            encounter_label_warning = (
                "Encounter-label export script is missing; skipping reviewed encounter-label refresh."
            )
        elif not filter_teacher_labels_script.exists():
            encounter_label_warning = (
                "Teacher-label filter script is missing; skipping reviewed encounter-label refresh."
            )
        elif not encounter_eval_report_path.exists():
            encounter_label_warning = (
                "Encounter benchmark eval report is missing at "
                f"{encounter_eval_report_path}; skipping reviewed encounter-label refresh."
            )
        elif not transition_output.exists():
            encounter_label_warning = (
                "Transition dataset is missing, so reviewed encounter labels cannot attach encounter outcome data."
            )
        else:
            encounter_export_command = [
                sys.executable,
                str(encounter_export_script),
                "--queue-file",
                str(encounter_queue_path),
                "--output",
                str(encounter_label_output),
                "--transition-dataset",
                str(transition_output),
            ]
            if not args.disable_encounter_pending_auto_labels:
                encounter_export_command.extend(
                    [
                        "--allow-pending-auto-labels",
                        "--auto-update-queue-label-state",
                        "--auto-label-status",
                        "auto_labeled",
                        "--auto-label-reviewer",
                        "refresh_auto_pending_gate",
                        "--pending-min-next-distinct-gap",
                        str(float(args.encounter_pending_min_next_distinct_gap)),
                        "--pending-min-confidence",
                        str(float(args.encounter_pending_min_confidence)),
                        "--pending-max-equivalent-top-count",
                        str(max(1, int(args.encounter_pending_max_equivalent_top_count))),
                    ]
                )
                for pending_profile in list(args.encounter_pending_allowed_profile or []):
                    if str(pending_profile).strip():
                        encounter_export_command.extend(
                            ["--pending-allowed-profile", str(pending_profile).strip()]
                        )
            run_tracked_step(
                stages,
                "export_encounter_teacher_labels",
                "Export Live Capture Encounter Labels",
                encounter_export_command,
            )
            run_tracked_step(
                stages,
                "filter_encounter_teacher_labels",
                "Filter Live Capture Encounter Labels For Training",
                [
                    sys.executable,
                    str(filter_teacher_labels_script),
                    "--input",
                    str(encounter_label_output),
                    "--eval-report",
                    str(encounter_eval_report_path),
                    "--output",
                    str(encounter_training_output),
                    "--min-tag-accuracy",
                    str(float(args.teacher_tag_min_accuracy)),
                    "--min-tag-cases",
                    str(int(args.teacher_tag_min_cases)),
                ],
            )
            encounter_label_row_count = count_teacher_label_records(encounter_training_output)
            if encounter_label_row_count <= 0:
                encounter_label_warning = (
                    "Reviewed encounter labels were refreshed, but no training-safe rows remained after gating."
                )
            update_stage(
                stages,
                "filter_encounter_teacher_labels",
                status="succeeded",
                rows_written=int(encounter_label_row_count),
                output=str(encounter_training_output),
            )
    else:
        update_stage(
            stages,
            "export_encounter_teacher_labels",
            status="skipped",
            reason="--skip-live-capture-encounter-refresh",
        )
        update_stage(
            stages,
            "filter_encounter_teacher_labels",
            status="skipped",
            reason="--skip-live-capture-encounter-refresh",
        )
    if encounter_label_warning and not args.skip_live_capture_encounter_refresh:
        update_stage(
            stages,
            "export_encounter_teacher_labels",
            status="blocked",
            reason=encounter_label_warning,
        )
        update_stage(
            stages,
            "filter_encounter_teacher_labels",
            status="blocked",
            reason=encounter_label_warning,
        )

    if not args.skip_live_capture_encounter_labels and encounter_training_output.exists():
        encounter_teacher_label_paths.append(encounter_training_output.resolve())
    high_disagreement_teacher_label_paths: list[Path] = []
    if not args.skip_high_disagreement_reviewed_labels and high_disagreement_reviewed_labels_path.exists():
        high_disagreement_teacher_label_paths.append(high_disagreement_reviewed_labels_path.resolve())

    teacher_label_inputs: list[Path] = list(encounter_teacher_label_paths) + list(high_disagreement_teacher_label_paths)
    if args.include_teacher_labels:
        teacher_label_inputs.append(teacher_label_output)
    for teacher_label_path in list(args.teacher_labels or []):
        if str(teacher_label_path).strip():
            teacher_label_inputs.append(Path(str(teacher_label_path)).resolve())
    teacher_label_inputs = list(dict.fromkeys(path.resolve() for path in teacher_label_inputs))
    encounter_teacher_label_path_set = {path.resolve() for path in encounter_teacher_label_paths}
    high_disagreement_teacher_label_path_set = {path.resolve() for path in high_disagreement_teacher_label_paths}
    teacher_label_row_count = sum(count_teacher_label_records(path) for path in teacher_label_inputs)
    encounter_teacher_label_row_count = sum(
        count_teacher_label_records(path) for path in teacher_label_inputs if path.resolve() in encounter_teacher_label_path_set
    )
    high_disagreement_teacher_label_row_count = sum(
        count_teacher_label_records(path)
        for path in teacher_label_inputs
        if path.resolve() in high_disagreement_teacher_label_path_set
    )
    teacher_labels_enabled_for_training = False
    teacher_label_training_row_count = 0
    encounter_teacher_label_training_row_count = 0
    high_disagreement_teacher_label_training_row_count = 0
    teacher_label_allowed_tags: list[str] = []
    teacher_label_warning = ""
    teacher_label_gate_blocked_all = False
    if teacher_label_inputs:
        minimum_rows = int(args.teacher_label_min_rows)
        if teacher_label_row_count >= minimum_rows or args.allow_small_teacher_label_set:
            training_inputs = list(teacher_label_inputs)
            if args.include_teacher_labels and teacher_label_output.resolve() in training_inputs and not args.allow_ungated_teacher_labels:
                if not teacher_eval_report_path.exists():
                    training_inputs = [path for path in training_inputs if path.resolve() != teacher_label_output.resolve()]
                    teacher_label_warning = (
                        "Teacher labels were refreshed but benchmark eval report is missing at "
                        f"{teacher_eval_report_path}; skipping auto-merged teacher labels. "
                        "Pass --allow-ungated-teacher-labels to override."
                    )
                elif not filter_teacher_labels_script.exists():
                    training_inputs = [path for path in training_inputs if path.resolve() != teacher_label_output.resolve()]
                    teacher_label_warning = (
                        "Teacher labels were refreshed but the training gate script is missing; "
                        "skipping auto-merged teacher labels."
                    )
                else:
                    run_tracked_step(
                        stages,
                        "filter_teacher_labels_for_training",
                        "Filter Combat Teacher Labels For Training",
                        [
                            sys.executable,
                            str(filter_teacher_labels_script),
                            "--input",
                            str(teacher_label_output),
                            "--eval-report",
                            str(teacher_eval_report_path),
                            "--output",
                            str(filtered_teacher_label_output),
                            "--min-tag-accuracy",
                            str(float(args.teacher_tag_min_accuracy)),
                            "--min-tag-cases",
                            str(int(args.teacher_tag_min_cases)),
                        ],
                    )
                    teacher_label_allowed_tags = compute_allowed_teacher_tags(
                        load_json_object(teacher_eval_report_path),
                        min_tag_accuracy=float(args.teacher_tag_min_accuracy),
                        min_tag_cases=int(args.teacher_tag_min_cases),
                    )
                    filtered_row_count = count_teacher_label_records(filtered_teacher_label_output)
                    minimum_filtered_rows = int(args.teacher_training_min_rows)
                    if filtered_row_count == 0:
                        teacher_label_gate_blocked_all = True
                    if filtered_row_count >= minimum_filtered_rows or args.allow_small_teacher_label_set:
                        training_inputs = [
                            filtered_teacher_label_output if path.resolve() == teacher_label_output.resolve() else path
                            for path in training_inputs
                        ]
                    else:
                        training_inputs = [path for path in training_inputs if path.resolve() != teacher_label_output.resolve()]
                        if teacher_label_gate_blocked_all and not teacher_label_allowed_tags:
                            teacher_label_warning = (
                                "Teacher labels were refreshed, but the current generic-teacher quality gate did not "
                                "allow any decision tag into main training. Continuing the pipeline without "
                                "auto-merged teacher labels. "
                                f"Current gate: min_tag_accuracy={float(args.teacher_tag_min_accuracy):.2f}, "
                                f"min_tag_cases={int(args.teacher_tag_min_cases)}. "
                                "Pass --allow-small-teacher-label-set or --allow-ungated-teacher-labels to override."
                            )
                        else:
                            teacher_label_warning = (
                                "Teacher labels passed the raw row floor but the benchmark-gated subset is still too small "
                                f"for training ({filtered_row_count} < {minimum_filtered_rows}); "
                                "skipping auto-merged teacher labels. "
                                "Pass --allow-small-teacher-label-set or --allow-ungated-teacher-labels to override."
                            )
                    update_stage(
                        stages,
                        "filter_teacher_labels_for_training",
                        status="succeeded",
                        rows_written=int(filtered_row_count),
                        output=str(filtered_teacher_label_output),
                    )
            training_inputs = list(dict.fromkeys(path.resolve() for path in training_inputs))
            teacher_label_training_row_count = sum(count_teacher_label_records(path) for path in training_inputs)
            encounter_teacher_label_training_row_count = sum(
                count_teacher_label_records(path)
                for path in training_inputs
                if path.resolve() in encounter_teacher_label_path_set
            )
            high_disagreement_teacher_label_training_row_count = sum(
                count_teacher_label_records(path)
                for path in training_inputs
                if path.resolve() in high_disagreement_teacher_label_path_set
            )
            if teacher_label_training_row_count > 0:
                teacher_labels_enabled_for_training = True
                if teacher_label_gate_blocked_all and encounter_teacher_label_training_row_count > 0 and not teacher_label_warning:
                    teacher_label_warning = (
                        "Generic teacher labels were blocked by the current quality gate, so the refresh pipeline "
                        "continued with reviewed encounter-specific training labels only."
                    )
                for teacher_label_path in training_inputs:
                    export_command.extend(["--teacher-labels", str(teacher_label_path)])
            elif not teacher_label_warning:
                if teacher_label_gate_blocked_all:
                    teacher_label_warning = (
                        "Teacher labels were refreshed, but all of them were blocked by the current "
                        "generic-teacher quality gate. Continuing without teacher-label merge."
                    )
                else:
                    teacher_label_warning = (
                        "Teacher labels were refreshed but no training-safe teacher rows remained after quality gating."
                    )
        else:
            teacher_label_warning = (
                "Teacher labels were refreshed but are below the minimum row floor for main training "
                f"({teacher_label_row_count} < {minimum_rows}); skipping teacher-label merge. "
                "Pass --allow-small-teacher-label-set to override."
            )
    else:
        update_stage(
            stages,
            "filter_teacher_labels_for_training",
            status="skipped",
            reason="No teacher-label inputs were present for generic training gating.",
        )
    if teacher_label_warning and teacher_label_inputs:
        current_status = str(
            dict(stages.get("filter_teacher_labels_for_training", {}) or {}).get("status", "unknown") or "unknown"
        )
        if current_status != "succeeded":
            update_stage(
                stages,
                "filter_teacher_labels_for_training",
                status="blocked",
                reason=teacher_label_warning,
            )

    run_tracked_step(stages, "export_combat_dataset", "Export Combat Dataset", export_command)

    if not args.skip_audit:
        run_tracked_step(
            stages,
            "audit_combat_dataset",
            "Audit Combat Dataset",
            [sys.executable, str(audit_script), "--input", str(dataset_output)],
        )
    else:
        update_stage(stages, "audit_combat_dataset", status="skipped", reason="--skip-audit")
    if not args.skip_turn_intent_report and turn_intent_report_script.exists():
        run_tracked_step(
            stages,
            "render_turn_intent_report",
            "Render Combat Turn Intent Report",
            [
                sys.executable,
                str(turn_intent_report_script),
                "--input",
                str(dataset_output),
                "--output-json",
                str(turn_intent_report_output_json),
                "--output-md",
                str(turn_intent_report_output_md),
            ],
        )
        update_stage(
            stages,
            "render_turn_intent_report",
            status="succeeded",
            output_json=str(turn_intent_report_output_json),
            output_md=str(turn_intent_report_output_md),
        )
    elif args.skip_turn_intent_report:
        update_stage(stages, "render_turn_intent_report", status="skipped", reason="--skip-turn-intent-report")
    else:
        update_stage(stages, "render_turn_intent_report", status="skipped", reason="render_combat_turn_intent_report.py is missing")
    dataset_row_count = count_jsonl_rows(dataset_output)
    update_stage(
        stages,
        "export_combat_dataset",
        status="succeeded",
        rows_written=int(dataset_row_count),
        output=str(dataset_output),
    )

    train_command = [
        sys.executable,
        str(train_script),
        "--input",
        str(dataset_output),
        "--output",
        str(candidate_policy_output),
        "--min-samples",
        str(max(1, int(args.policy_min_samples))),
        "--min-play-card-samples",
        str(max(1, int(args.policy_min_play_card_samples))),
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
    train_command.extend(
        [
            "--reward-weight-scale",
            str(float(args.reward_weight_scale)),
            "--intent-zero-loss-weight",
            str(float(args.intent_zero_loss_weight)),
            "--intent-low-loss-weight",
            str(float(args.intent_low_loss_weight)),
            "--intent-mid-loss-weight",
            str(float(args.intent_mid_loss_weight)),
            "--intent-all-in-weight",
            str(float(args.intent_all_in_weight)),
            "--intent-transition-weight",
            str(float(args.intent_transition_weight)),
            "--intent-cycle-weight",
            str(float(args.intent_cycle_weight)),
            "--intent-finisher-weight",
            str(float(args.intent_finisher_weight)),
            "--teacher-approved-rank-1-weight",
            str(float(args.teacher_approved_rank_1_weight)),
            "--teacher-approved-rank-2-weight",
            str(float(args.teacher_approved_rank_2_weight)),
            "--teacher-approved-rank-3-weight",
            str(float(args.teacher_approved_rank_3_weight)),
        ]
    )
    for focus_encounter in list(args.focus_encounter or []):
        if str(focus_encounter).strip():
            train_command.extend(["--focus-encounter", str(focus_encounter)])
    if args.allow_small_policy_dataset:
        train_command.append("--allow-small-dataset")
    for extra_arg in list(args.train_arg or []):
        if str(extra_arg).strip():
            train_command.append(str(extra_arg))
    run_tracked_step(stages, "train_combat_policy", "Train Combat Policy", train_command)
    trainer_dataset_summary: dict[str, Any] = {}
    if candidate_policy_output.exists() and candidate_policy_output.suffix.lower() == ".json":
        trainer_payload = load_json_object(candidate_policy_output)
        trainer_metadata = dict(trainer_payload.get("metadata", {}) or {})
        trainer_dataset_summary = dict(trainer_metadata.get("dataset_summary", {}) or {})
        trainer_health = dict(trainer_dataset_summary.get("health", {}) or {})
        update_stage(
            stages,
            "train_combat_policy",
            status="succeeded",
            dataset_health=str(trainer_health.get("status", "unknown") or "unknown"),
            sample_count=int(trainer_payload.get("metadata", {}).get("sample_count", 0) or 0)
            if isinstance(trainer_payload.get("metadata"), dict)
            else 0,
        )

    offline_eval_summary: dict[str, Any] | None = None
    if not args.skip_eval and eval_script.exists():
        run_tracked_step(
            stages,
            "evaluate_combat_policy",
            "Evaluate Combat Policy",
            [
                sys.executable,
                str(eval_script),
                "--input",
                str(dataset_output),
                "--policy",
                str(candidate_policy_output),
                "--min-group-size",
                "2",
                "--output-json",
                str(eval_report_output),
            ],
        )
        if eval_report_output.exists():
            offline_eval_summary = summarize_eval_report(load_json_object(eval_report_output))
            update_stage(
                stages,
                "evaluate_combat_policy",
                status="succeeded",
                evaluated=int(offline_eval_summary.get("evaluated", 0) or 0),
                accuracy=float(offline_eval_summary.get("accuracy", 0.0) or 0.0),
                pairwise_accuracy=float(offline_eval_summary.get("pairwise_accuracy", 0.0) or 0.0),
                output=str(eval_report_output),
            )
    elif args.skip_eval:
        update_stage(stages, "evaluate_combat_policy", status="skipped", reason="--skip-eval")
    else:
        update_stage(stages, "evaluate_combat_policy", status="skipped", reason="evaluate_combat_rl_policy.py is missing")

    if not args.skip_smoke:
        run_tracked_step(
            stages,
            "smoke_baseline",
            "Smoke Validation (Baseline)",
            [sys.executable, str(smoke_script)],
        )

        rl_env = os.environ.copy()
        rl_env["STS2_RL_POLICY_PATH"] = str(candidate_policy_output)
        run_tracked_step(
            stages,
            "smoke_rl_enabled",
            "Smoke Validation (RL Enabled)",
            [sys.executable, str(smoke_script)],
            env=rl_env,
        )

        if args.smoke_force_rl:
            forced_env = rl_env.copy()
            forced_env["STS2_RL_MIN_CONFIDENCE"] = "0"
            run_tracked_step(
                stages,
                "smoke_forced_rl",
                "Smoke Validation (Forced RL)",
                [sys.executable, str(smoke_script)],
                env=forced_env,
            )
        else:
            update_stage(stages, "smoke_forced_rl", status="skipped", reason="--smoke-force-rl not requested")
    else:
        update_stage(stages, "smoke_baseline", status="skipped", reason="--skip-smoke")
        update_stage(stages, "smoke_rl_enabled", status="skipped", reason="--skip-smoke")
        update_stage(stages, "smoke_forced_rl", status="skipped", reason="--skip-smoke")

    promotion_gate = evaluate_promotion_gate(
        trainer_dataset_summary=trainer_dataset_summary,
        offline_eval_summary=offline_eval_summary,
        smoke_validated=not bool(args.skip_smoke),
        min_eval_rows=max(1, int(args.promotion_min_eval_rows)),
        min_accuracy=float(args.promotion_min_accuracy),
        min_pairwise_accuracy=float(args.promotion_min_pairwise_accuracy),
        live_capture_tag=str(args.promotion_live_capture_tag or "live_coach"),
        min_live_capture_accuracy=float(args.promotion_min_live_capture_accuracy),
        min_live_capture_rows=max(0, int(args.promotion_min_live_capture_rows)),
    )
    update_stage(
        stages,
        "promotion_gate",
        status=str(promotion_gate.get("status", "unknown") or "unknown"),
        reasons=list(promotion_gate.get("reasons", []) or []),
    )

    promoted = False
    if args.promote_policy:
        if str(promotion_gate.get("status", "")) == "ok":
            runtime_policy_output.parent.mkdir(parents=True, exist_ok=True)
            if candidate_policy_output != runtime_policy_output:
                shutil.copyfile(candidate_policy_output, runtime_policy_output)
            promoted = True
            print(f"Promoted runtime policy: {runtime_policy_output}")
            update_stage(
                stages,
                "promote_policy",
                status="succeeded",
                runtime_policy=str(runtime_policy_output),
            )
        else:
            update_stage(
                stages,
                "promote_policy",
                status="blocked",
                reason="; ".join(str(item) for item in list(promotion_gate.get("reasons", []) or []) if str(item).strip()),
            )
    else:
        update_stage(stages, "promote_policy", status="skipped", reason="--promote-policy not requested")

    refresh_summary: dict[str, Any] = {
        "started_at": started_at,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "policy_kind": str(args.policy_kind),
        "dataset_profile": str(args.dataset_profile),
        "scope": {
            "include_smoke": bool(include_smoke),
            "include_captured": bool(include_captured),
        },
        "dataset": str(dataset_output),
        "dataset_row_count": int(dataset_row_count),
        "transition_dataset": str(transition_output),
        "outcome_dashboard_output_dir": str(outcome_dashboard_output_dir),
        "turn_intent_report_json": str(turn_intent_report_output_json),
        "turn_intent_report_md": str(turn_intent_report_output_md),
        "promotion_gap_report_json": str(promotion_gap_report_output_json),
        "promotion_gap_report_md": str(promotion_gap_report_output_md),
        "teacher_labels": str(teacher_label_output),
        "teacher_label_rows_available": int(teacher_label_row_count),
        "teacher_label_rows_merged": int(teacher_label_training_row_count),
        "encounter_queue_file": str(encounter_queue_path),
        "encounter_label_output": str(encounter_label_output),
        "encounter_label_rows_refreshed": int(encounter_label_row_count),
        "encounter_teacher_label_rows_available": int(encounter_teacher_label_row_count),
        "encounter_teacher_label_rows_merged": int(encounter_teacher_label_training_row_count),
        "encounter_pending_auto_labels_enabled": not bool(args.disable_encounter_pending_auto_labels),
        "encounter_pending_auto_label_min_next_distinct_gap": float(args.encounter_pending_min_next_distinct_gap),
        "encounter_pending_auto_label_min_confidence": float(args.encounter_pending_min_confidence),
        "encounter_pending_auto_label_max_equivalent_top_count": max(
            1, int(args.encounter_pending_max_equivalent_top_count)
        ),
        "encounter_pending_auto_label_allowed_profiles": [
            str(item).strip()
            for item in list(args.encounter_pending_allowed_profile or [])
            if str(item).strip()
        ],
        "high_disagreement_reviewed_labels": str(high_disagreement_reviewed_labels_path),
        "high_disagreement_reviewed_label_rows_available": int(high_disagreement_teacher_label_row_count),
        "high_disagreement_reviewed_label_rows_merged": int(high_disagreement_teacher_label_training_row_count),
        "teacher_labels_enabled_for_training": bool(teacher_labels_enabled_for_training),
        "teacher_training_tags_allowed": list(teacher_label_allowed_tags),
        "candidate_policy": str(candidate_policy_output),
        "runtime_policy_target": str(runtime_policy_output),
        "smoke_validated": not bool(args.skip_smoke),
        "promoted": promoted,
        "policy_min_samples": max(1, int(args.policy_min_samples)),
        "policy_min_play_card_samples": max(1, int(args.policy_min_play_card_samples)),
        "allow_small_policy_dataset": bool(args.allow_small_policy_dataset),
        "promotion_live_capture_tag": str(args.promotion_live_capture_tag or "live_coach"),
        "promotion_min_live_capture_accuracy": float(args.promotion_min_live_capture_accuracy),
        "promotion_min_live_capture_rows": max(0, int(args.promotion_min_live_capture_rows)),
        "teacher_label_weight": float(args.teacher_label_weight),
        "local_teacher_weight": float(args.local_teacher_weight),
        "manual_label_weight": float(args.manual_label_weight),
        "teacher_approved_rank_1_weight": float(args.teacher_approved_rank_1_weight),
        "teacher_approved_rank_2_weight": float(args.teacher_approved_rank_2_weight),
        "teacher_approved_rank_3_weight": float(args.teacher_approved_rank_3_weight),
        "focus_encounters": [str(item) for item in list(args.focus_encounter or []) if str(item).strip()],
        "focus_encounter_weight": float(args.focus_encounter_weight),
        "low_hp_loss_threshold": float(args.low_hp_loss_threshold),
        "low_hp_loss_weight": float(args.low_hp_loss_weight),
        "high_hp_loss_threshold": float(args.high_hp_loss_threshold),
        "high_hp_loss_weight": float(args.high_hp_loss_weight),
        "reward_weight_scale": float(args.reward_weight_scale),
        "intent_zero_loss_weight": float(args.intent_zero_loss_weight),
        "intent_low_loss_weight": float(args.intent_low_loss_weight),
        "intent_mid_loss_weight": float(args.intent_mid_loss_weight),
        "intent_all_in_weight": float(args.intent_all_in_weight),
        "intent_transition_weight": float(args.intent_transition_weight),
        "intent_cycle_weight": float(args.intent_cycle_weight),
        "intent_finisher_weight": float(args.intent_finisher_weight),
        "skip_live_capture_encounter_labels": bool(args.skip_live_capture_encounter_labels),
        "skip_high_disagreement_reviewed_labels": bool(args.skip_high_disagreement_reviewed_labels),
        "stages": stages,
        "promotion_gate": promotion_gate,
        "refresh_summary_path": str(refresh_summary_output),
    }
    if teacher_eval_report_path.exists():
        refresh_summary["teacher_eval_report"] = str(teacher_eval_report_path)
    if (outcome_dashboard_output_dir / "latest.svg").exists():
        refresh_summary["outcome_dashboard_svg"] = str((outcome_dashboard_output_dir / "latest.svg").resolve())
        refresh_summary["outcome_dashboard_html"] = str((outcome_dashboard_output_dir / "index.html").resolve())
    if turn_intent_report_output_json.exists():
        refresh_summary["turn_intent_report_json"] = str(turn_intent_report_output_json)
    if turn_intent_report_output_md.exists():
        refresh_summary["turn_intent_report_md"] = str(turn_intent_report_output_md)
    if teacher_label_warning:
        refresh_summary["teacher_label_warning"] = teacher_label_warning
    if encounter_eval_report_path.exists():
        refresh_summary["encounter_eval_report"] = str(encounter_eval_report_path)
    if encounter_label_warning:
        refresh_summary["encounter_label_warning"] = encounter_label_warning
    if offline_eval_summary is not None:
        refresh_summary["offline_eval"] = offline_eval_summary
        refresh_summary["offline_eval_report"] = str(eval_report_output)
    if trainer_dataset_summary:
        refresh_summary["trainer_dataset_summary"] = trainer_dataset_summary
    refresh_summary["status"] = (
        "blocked"
        if args.promote_policy and str(promotion_gate.get("status", "")) != "ok"
        else "completed"
    )
    write_json_object(refresh_summary_output, refresh_summary)
    if not args.skip_promotion_gap_report and promotion_gap_report_script.exists():
        run_tracked_step(
            stages,
            "render_promotion_gap_report",
            "Render Combat Promotion Gap Report",
            [
                sys.executable,
                str(promotion_gap_report_script),
                "--refresh-summary",
                str(refresh_summary_output),
                "--turn-intent-report",
                str(turn_intent_report_output_json),
                "--encounter-queue-file",
                str(encounter_queue_path),
                "--output-json",
                str(promotion_gap_report_output_json),
                "--output-md",
                str(promotion_gap_report_output_md),
                "--max-items",
                str(max(1, int(args.promotion_gap_max_items))),
            ],
        )
        update_stage(
            stages,
            "render_promotion_gap_report",
            status="succeeded",
            output_json=str(promotion_gap_report_output_json),
            output_md=str(promotion_gap_report_output_md),
        )
    elif args.skip_promotion_gap_report:
        update_stage(stages, "render_promotion_gap_report", status="skipped", reason="--skip-promotion-gap-report")
    else:
        update_stage(
            stages,
            "render_promotion_gap_report",
            status="skipped",
            reason="render_combat_promotion_gap_report.py is missing",
        )

    refresh_summary["stages"] = stages
    promotion_gap_stage = dict(stages.get("render_promotion_gap_report", {}) or {})
    promotion_gap_stage_status = str(promotion_gap_stage.get("status", "") or "").strip().lower()
    if promotion_gap_stage_status == "succeeded" and promotion_gap_report_output_json.exists():
        refresh_summary["promotion_gap_report_json"] = str(promotion_gap_report_output_json)
    if promotion_gap_stage_status == "succeeded" and promotion_gap_report_output_md.exists():
        refresh_summary["promotion_gap_report_md"] = str(promotion_gap_report_output_md)

    write_json_object(refresh_summary_output, refresh_summary)
    attach_policy_refresh_metadata(candidate_policy_output, refresh_summary)
    if promoted and runtime_policy_output != candidate_policy_output:
        attach_policy_refresh_metadata(runtime_policy_output, refresh_summary)

    print("\nRefresh complete.")
    print(f"Dataset profile: {args.dataset_profile}")
    print(f"Scope: smoke={include_smoke} captured={include_captured}")
    print(f"Quality filters enabled: {not args.allow_invalid_rows}")
    print(f"Transition dataset: {transition_output}")
    print(f"Outcome dashboard dir: {outcome_dashboard_output_dir}")
    if (outcome_dashboard_output_dir / "latest.svg").exists():
        print(f"Outcome dashboard svg: {(outcome_dashboard_output_dir / 'latest.svg').resolve()}")
        print(f"Outcome dashboard html: {(outcome_dashboard_output_dir / 'index.html').resolve()}")
    if turn_intent_report_output_json.exists():
        print(f"Turn-intent report json: {turn_intent_report_output_json}")
    if turn_intent_report_output_md.exists():
        print(f"Turn-intent report md: {turn_intent_report_output_md}")
    if promotion_gap_stage_status == "succeeded" and promotion_gap_report_output_json.exists():
        print(f"Promotion-gap report json: {promotion_gap_report_output_json}")
    if promotion_gap_stage_status == "succeeded" and promotion_gap_report_output_md.exists():
        print(f"Promotion-gap report md: {promotion_gap_report_output_md}")
    print(f"Teacher labels: {teacher_label_output}")
    print(f"Teacher label rows available: {teacher_label_row_count}")
    print(f"Teacher label rows merged into training: {teacher_label_training_row_count}")
    print(f"Encounter label queue: {encounter_queue_path}")
    print(f"Encounter label output: {encounter_label_output}")
    print(f"Encounter label rows refreshed: {encounter_label_row_count}")
    print(f"Encounter training labels available: {encounter_teacher_label_row_count}")
    print(f"Encounter training labels merged: {encounter_teacher_label_training_row_count}")
    print(
        "Encounter pending auto-label gate: "
        f"enabled={not bool(args.disable_encounter_pending_auto_labels)} "
        f"min_gap={float(args.encounter_pending_min_next_distinct_gap):.3f} "
        f"min_conf={float(args.encounter_pending_min_confidence):.3f} "
        f"max_equiv_top={max(1, int(args.encounter_pending_max_equivalent_top_count))}"
    )
    if args.encounter_pending_allowed_profile:
        print(
            "Encounter pending auto-label profiles: "
            + ", ".join(str(item).strip() for item in list(args.encounter_pending_allowed_profile or []) if str(item).strip())
        )
    print(f"High-disagreement reviewed labels: {high_disagreement_reviewed_labels_path}")
    print(f"High-disagreement reviewed label rows available: {high_disagreement_teacher_label_row_count}")
    print(f"High-disagreement reviewed label rows merged: {high_disagreement_teacher_label_training_row_count}")
    print(f"Teacher labels merged into training: {teacher_labels_enabled_for_training}")
    if teacher_label_allowed_tags:
        print(f"Teacher training tags allowed: {', '.join(teacher_label_allowed_tags)}")
    elif teacher_label_gate_blocked_all:
        print("Teacher training tags allowed: (none; generic teacher gate blocked this merge)")
    if teacher_eval_report_path.exists():
        print(f"Teacher eval report: {teacher_eval_report_path}")
    if teacher_label_warning:
        print(f"Teacher label warning: {teacher_label_warning}")
    if encounter_eval_report_path.exists():
        print(f"Encounter eval report: {encounter_eval_report_path}")
    if encounter_label_warning:
        print(f"Encounter label warning: {encounter_label_warning}")
    print(f"Dataset: {dataset_output}")
    print(f"Dataset rows: {dataset_row_count}")
    if trainer_dataset_summary:
        print(f"Trainer fixture mix: {trainer_dataset_summary.get('fixture_type_counts', {})}")
        print(f"Trainer teacher sources: {trainer_dataset_summary.get('teacher_source_counts', {})}")
        print(
            "Trainer weighted teacher sources: "
            f"{trainer_dataset_summary.get('weighted_teacher_source_counts', {})}"
        )
        print(f"Trainer hp-loss buckets: {trainer_dataset_summary.get('hp_loss_bucket_counts', {})}")
        print(f"Trainer turn intents: {trainer_dataset_summary.get('turn_intent_counts', {})}")
        print(
            "Trainer turn reward: "
            f"avg={trainer_dataset_summary.get('turn_reward_avg', 0.0)} "
            f"min={trainer_dataset_summary.get('turn_reward_min', 0.0)} "
            f"max={trainer_dataset_summary.get('turn_reward_max', 0.0)}"
        )
        print(f"Trainer encounter outcome rows: {trainer_dataset_summary.get('encounter_outcome_rows', 0)}")
        if args.focus_encounter:
            print(f"Trainer focus encounter rows: {trainer_dataset_summary.get('focus_encounter_rows', 0)}")
        teacher_label_rows = dict(trainer_dataset_summary.get("fixture_type_counts", {}) or {}).get("teacher_label", 0)
        print(f"Trainer usable teacher-label rows: {teacher_label_rows}")
    print(f"Candidate policy: {candidate_policy_output}")
    print(f"Runtime policy target: {runtime_policy_output}")
    print(
        "Training weights: "
        f"teacher_label={float(args.teacher_label_weight):.2f} "
        f"local_teacher={float(args.local_teacher_weight):.2f} "
        f"manual_label={float(args.manual_label_weight):.2f} "
        f"reward_scale={float(args.reward_weight_scale):.2f} "
        f"rank1={float(args.teacher_approved_rank_1_weight):.2f} "
        f"rank2={float(args.teacher_approved_rank_2_weight):.2f} "
        f"rank3={float(args.teacher_approved_rank_3_weight):.2f}"
    )
    if offline_eval_summary is not None:
        print(
            "Offline eval: "
            f"acc={offline_eval_summary.get('accuracy', 0.0):.4f} "
            f"top3={offline_eval_summary.get('top3_accuracy', 0.0):.4f} "
            f"pairwise={offline_eval_summary.get('pairwise_accuracy', 0.0):.4f}"
        )
        capture_tag_metrics = (
            offline_eval_summary.get("capture_tag_metrics", {})
            if isinstance(offline_eval_summary.get("capture_tag_metrics"), dict)
            else {}
        )
        live_capture_key = str(args.promotion_live_capture_tag or "live_coach")
        live_capture_metrics = (
            capture_tag_metrics.get(live_capture_key, {})
            if isinstance(capture_tag_metrics.get(live_capture_key), dict)
            else {}
        )
        print(
            "Offline eval live-capture slice: "
            f"tag={live_capture_key} "
            f"acc={float(live_capture_metrics.get('accuracy', 0.0) or 0.0):.4f} "
            f"rows={int(live_capture_metrics.get('total', 0) or 0)}"
        )
    print(f"Promotion gate: {promotion_gate.get('status', 'unknown')}")
    for reason in list(promotion_gate.get("reasons", []) or []):
        print(f"Promotion gate reason: {reason}")
    print(f"Refresh summary JSON: {refresh_summary_output}")
    print(f"Promoted: {promoted}")
    if args.promote_policy and str(promotion_gate.get("status", "")) != "ok":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
