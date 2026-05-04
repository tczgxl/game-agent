from __future__ import annotations

import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402


def _runtime_subdir(*parts: str) -> Path:
    return Path(project_config.get_adapter_runtime_subdir(str(ADAPTER_DIR), *parts, create=True))


RUNTIME_DIR = Path(project_config.get_adapter_runtime_dir(str(ADAPTER_DIR), create=True))

DATASET_DIR = _runtime_subdir("dataset")
CANDIDATE_POLICY_DIR = _runtime_subdir("candidate_policy")
PROMOTED_POLICY_DIR = _runtime_subdir("promoted_policy")
EVAL_REPORT_DIR = _runtime_subdir("eval_report")
QUEUE_DIR = _runtime_subdir("queue")
RUN_SUMMARY_DIR = _runtime_subdir("run_summary")
BACKUPS_DIR = _runtime_subdir("backups")

BACKEND_REPORT_DIR = _runtime_subdir("eval_report", "backend_reports")
TRUE_RL_BRIDGE_REPORT_DIR = _runtime_subdir("eval_report", "true_rl_bridge_reports")
LIVE_COACH_SESSION_DIR = _runtime_subdir("run_summary", "live_coach_sessions")
TRANSITION_SESSION_DIR = _runtime_subdir("run_summary", "combat_transition_sessions")
AUTO_CLIMB_LOOP_DIR = _runtime_subdir("run_summary", "auto_climb_loops")
GUIDED_TRAINING_PACK_DIR = _runtime_subdir("run_summary", "guided_training_packs")
LIVE_TRAINING_DATASET_DIR = _runtime_subdir("dataset", "live_training_runs")
LIVE_TRAINING_RUN_SUMMARY_DIR = _runtime_subdir("run_summary", "live_training_runs")
LIVE_TRAINING_CANDIDATE_POLICY_DIR = _runtime_subdir("candidate_policy", "live_training_runs")
LIVE_TRAINING_EVAL_REPORT_DIR = _runtime_subdir("eval_report", "live_training_runs")
LIVE_TRAINING_BACKUP_DIR = _runtime_subdir("backups", "live_training_runs")
OUTCOME_DASHBOARD_DIR = _runtime_subdir("eval_report", "combat_outcome_dashboard")
PARITY_CASE_DIR = _runtime_subdir("eval_report", "combat_parity_cases")
PARITY_REPORT_DIR = _runtime_subdir("eval_report", "combat_parity_reports")

LIVE_COACH_LABEL_QUEUE_DIR = _runtime_subdir("queue", "live_coach_label_queue")
LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR = _runtime_subdir("queue", "combat_live_capture_encounter_queue")
HIGH_DISAGREEMENT_QUEUE_DIR = _runtime_subdir("queue", "combat_high_disagreement_review_queue")
ENCOUNTER_REVIEW_QUEUE_DIR = _runtime_subdir("queue", "combat_encounter_review_queue")
TEACHER_REPAIR_QUEUE_DIR = _runtime_subdir("queue", "combat_teacher_repair_queue")
ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR = _runtime_subdir("queue", "encounter_teacher_review_queue")

COMBAT_RL_DATASET = DATASET_DIR / "combat_rl_samples.jsonl"
COMBAT_TRANSITION_DATASET = DATASET_DIR / "combat_transition_dataset.jsonl"
COMBAT_TEACHER_LABELS = DATASET_DIR / "combat_teacher_labels.jsonl"
COMBAT_TEACHER_TRAINING_LABELS = DATASET_DIR / "combat_teacher_labels_training.jsonl"
COMBAT_ENCOUNTER_LABELS = DATASET_DIR / "combat_live_capture_encounter_labels.jsonl"
COMBAT_ENCOUNTER_TRAINING_LABELS = DATASET_DIR / "combat_live_capture_encounter_labels_training.jsonl"
COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS = DATASET_DIR / "combat_high_disagreement_review_labels.jsonl"

COMBAT_LINEAR_POLICY = PROMOTED_POLICY_DIR / "combat_linear_ranker_policy.json"
COMBAT_MLP_POLICY = PROMOTED_POLICY_DIR / "combat_mlp_ranker_policy.json"
COMBAT_LAGAVULIN_POLICY = PROMOTED_POLICY_DIR / "combat_mlp_ranker_policy_lagavulin_setup_window.json"
COMBAT_POLICY_ROUTER = PROMOTED_POLICY_DIR / "combat_policy_router.py"
COMBAT_LINEAR_CANDIDATE_POLICY = CANDIDATE_POLICY_DIR / "combat_linear_ranker_policy_candidate.json"
COMBAT_MLP_CANDIDATE_POLICY = CANDIDATE_POLICY_DIR / "combat_mlp_ranker_policy_candidate.json"
COMBAT_LAGAVULIN_CANDIDATE_POLICY = CANDIDATE_POLICY_DIR / "combat_mlp_ranker_policy_lagavulin_setup_window_candidate.json"

COMBAT_TEACHER_EVAL_REPORT = EVAL_REPORT_DIR / "combat_teacher_eval_report.json"
COMBAT_ENCOUNTER_EVAL_REPORT = EVAL_REPORT_DIR / "combat_encounter_eval_report.json"
COMBAT_TEACHER_ASSETS_REPORT_JSON = EVAL_REPORT_DIR / "combat_teacher_assets_report.json"
COMBAT_TEACHER_ASSETS_REPORT_MD = EVAL_REPORT_DIR / "combat_teacher_assets_report.md"
COMBAT_TEACHER_REPAIR_REPORT_JSON = EVAL_REPORT_DIR / "combat_teacher_repair_benchmarks_report.json"
COMBAT_TEACHER_REPAIR_REPORT_MD = EVAL_REPORT_DIR / "combat_teacher_repair_benchmarks_report.md"
COMBAT_TEACHER_REPAIR_PROGRESS_JSON = EVAL_REPORT_DIR / "combat_teacher_repair_progress_report.json"
COMBAT_TEACHER_REPAIR_PROGRESS_MD = EVAL_REPORT_DIR / "combat_teacher_repair_progress_report.md"
COMBAT_TURN_INTENT_REPORT_JSON = EVAL_REPORT_DIR / "combat_turn_intent_report.json"
COMBAT_TURN_INTENT_REPORT_MD = EVAL_REPORT_DIR / "combat_turn_intent_report.md"
COMBAT_PROMOTION_GAP_REPORT_JSON = EVAL_REPORT_DIR / "combat_promotion_gap_report.json"
COMBAT_PROMOTION_GAP_REPORT_MD = EVAL_REPORT_DIR / "combat_promotion_gap_report.md"

BACKEND_SYSTEM_SUMMARY = RUN_SUMMARY_DIR / "backend_system_last_run.json"
OW_COMBAT_RL_SYSTEM_SUMMARY = RUN_SUMMARY_DIR / "ow_combat_rl_system_last_run.json"
SESSION_SUMMARY = RUN_SUMMARY_DIR / "session_summary.json"


__all__ = [
    "ADAPTER_DIR",
    "BACKEND_REPORT_DIR",
    "BACKEND_SYSTEM_SUMMARY",
    "BACKUPS_DIR",
    "CANDIDATE_POLICY_DIR",
    "AUTO_CLIMB_LOOP_DIR",
    "COMBAT_ENCOUNTER_EVAL_REPORT",
    "COMBAT_ENCOUNTER_LABELS",
    "COMBAT_ENCOUNTER_TRAINING_LABELS",
    "COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS",
    "COMBAT_LAGAVULIN_CANDIDATE_POLICY",
    "COMBAT_LAGAVULIN_POLICY",
    "COMBAT_LINEAR_CANDIDATE_POLICY",
    "COMBAT_LINEAR_POLICY",
    "COMBAT_MLP_CANDIDATE_POLICY",
    "COMBAT_MLP_POLICY",
    "COMBAT_POLICY_ROUTER",
    "COMBAT_PROMOTION_GAP_REPORT_JSON",
    "COMBAT_PROMOTION_GAP_REPORT_MD",
    "COMBAT_RL_DATASET",
    "COMBAT_TEACHER_ASSETS_REPORT_JSON",
    "COMBAT_TEACHER_ASSETS_REPORT_MD",
    "COMBAT_TEACHER_EVAL_REPORT",
    "COMBAT_TEACHER_LABELS",
    "COMBAT_TEACHER_REPAIR_PROGRESS_JSON",
    "COMBAT_TEACHER_REPAIR_PROGRESS_MD",
    "COMBAT_TEACHER_REPAIR_REPORT_JSON",
    "COMBAT_TEACHER_REPAIR_REPORT_MD",
    "COMBAT_TURN_INTENT_REPORT_JSON",
    "COMBAT_TURN_INTENT_REPORT_MD",
    "COMBAT_TEACHER_TRAINING_LABELS",
    "COMBAT_TRANSITION_DATASET",
    "DATASET_DIR",
    "ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR",
    "ENCOUNTER_REVIEW_QUEUE_DIR",
    "EVAL_REPORT_DIR",
    "GUIDED_TRAINING_PACK_DIR",
    "HIGH_DISAGREEMENT_QUEUE_DIR",
    "LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR",
    "LIVE_COACH_LABEL_QUEUE_DIR",
    "LIVE_COACH_SESSION_DIR",
    "LIVE_TRAINING_BACKUP_DIR",
    "LIVE_TRAINING_CANDIDATE_POLICY_DIR",
    "LIVE_TRAINING_DATASET_DIR",
    "LIVE_TRAINING_EVAL_REPORT_DIR",
    "LIVE_TRAINING_RUN_SUMMARY_DIR",
    "OUTCOME_DASHBOARD_DIR",
    "OW_COMBAT_RL_SYSTEM_SUMMARY",
    "PARITY_CASE_DIR",
    "PARITY_REPORT_DIR",
    "PROMOTED_POLICY_DIR",
    "QUEUE_DIR",
    "RUN_SUMMARY_DIR",
    "RUNTIME_DIR",
    "SESSION_SUMMARY",
    "TEACHER_REPAIR_QUEUE_DIR",
    "TRANSITION_SESSION_DIR",
    "TRUE_RL_BRIDGE_REPORT_DIR",
]
