from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
PROFILE_PATH = Path(__file__).resolve().with_name("profiles.json")

if str(ADAPTER_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTER_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from scripts.runtime_layout import OW_COMBAT_RL_SYSTEM_SUMMARY, TRUE_RL_BRIDGE_REPORT_DIR
from system_support import (
    append_flag,
    append_repeated_values,
    append_value,
    load_profile_definitions,
    print_profiles as render_profiles,
    run_command,
    write_summary,
)

DEFAULT_BRIDGE_REPORT_DIR = TRUE_RL_BRIDGE_REPORT_DIR
DEFAULT_SUMMARY_OUTPUT = OW_COMBAT_RL_SYSTEM_SUMMARY


def _require_text(profile_name: str, payload: dict[str, Any], key: str) -> str:
    text = str(payload.get(key, "") or "").strip()
    if not text:
        raise ValueError(f"RL profile `{profile_name}` is missing non-empty `{key}`.")
    return text


def _validate_bool_dict(profile_name: str, payload: dict[str, Any], keys: tuple[str, ...], *, scope: str) -> None:
    for key in keys:
        if key in payload and not isinstance(payload[key], bool):
            raise ValueError(f"RL profile `{profile_name}` field `{scope}.{key}` must be a boolean.")


def _validate_numeric_dict(profile_name: str, payload: dict[str, Any], keys: tuple[str, ...], *, scope: str) -> None:
    for key in keys:
        if key not in payload:
            continue
        value = payload[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"RL profile `{profile_name}` field `{scope}.{key}` must be numeric.")


def _validate_list_dict(profile_name: str, payload: dict[str, Any], keys: tuple[str, ...], *, scope: str) -> None:
    for key in keys:
        if key in payload and not isinstance(payload[key], list):
            raise ValueError(f"RL profile `{profile_name}` field `{scope}.{key}` must be a list.")


def _normalize_rl_profile(profile_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {
        "description": _require_text(profile_name, payload, "description"),
    }

    bridge = payload.get("bridge", {})
    if bridge is None:
        bridge = {}
    if not isinstance(bridge, dict):
        raise ValueError(f"RL profile `{profile_name}` field `bridge` must be a dict or null.")
    _validate_bool_dict(profile_name, bridge, ("latest_only",), scope="bridge")
    _validate_numeric_dict(profile_name, bridge, ("history_context", "limit"), scope="bridge")
    normalized["bridge"] = dict(bridge)

    refresh = payload.get("refresh", {})
    if refresh is None:
        normalized["refresh"] = None
        return normalized
    if not isinstance(refresh, dict):
        raise ValueError(f"RL profile `{profile_name}` field `refresh` must be a dict or null.")

    if "dataset_profile" in refresh and str(refresh["dataset_profile"]).strip() not in {"smoke", "captured", "hybrid"}:
        raise ValueError(f"RL profile `{profile_name}` field `refresh.dataset_profile` is invalid.")
    if "policy_kind" in refresh and str(refresh["policy_kind"]).strip() not in {"mlp", "linear"}:
        raise ValueError(f"RL profile `{profile_name}` field `refresh.policy_kind` is invalid.")

    _validate_bool_dict(
        profile_name,
        refresh,
        (
            "include_latest_label_queue",
            "rebuild_sessions_from_captured",
            "allow_small_teacher_label_set",
            "allow_ungated_teacher_labels",
        ),
        scope="refresh",
    )
    _validate_numeric_dict(
        profile_name,
        refresh,
        (
            "teacher_min_confidence",
            "teacher_label_weight",
            "manual_label_weight",
            "local_teacher_weight",
            "teacher_label_min_rows",
            "teacher_training_min_rows",
            "teacher_tag_min_accuracy",
            "teacher_tag_min_cases",
            "focus_encounter_weight",
            "low_hp_loss_threshold",
            "low_hp_loss_weight",
            "high_hp_loss_threshold",
            "high_hp_loss_weight",
        ),
        scope="refresh",
    )
    _validate_list_dict(profile_name, refresh, ("train_args", "focus_encounters"), scope="refresh")
    normalized["refresh"] = dict(refresh)
    return normalized


PROFILE_DEFINITIONS = load_profile_definitions(
    PROFILE_PATH,
    empty_message=f"No usable profiles found in {PROFILE_PATH}",
    validator=_normalize_rl_profile,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the OW STS2 combat RL system. This wraps true-RL bridge validation, "
            "teacher/corpus refresh, candidate-ranker training, and smoke gating."
        )
    )
    parser.add_argument("--profile", choices=tuple(sorted(PROFILE_DEFINITIONS)), default="incremental")
    parser.add_argument("--list-profiles", action="store_true", help="Print available system profiles and exit.")
    parser.add_argument("--skip-bridge-check", action="store_true", help="Skip validate_true_rl_bridge.py before training.")
    parser.add_argument(
        "--bridge-capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Capture directory used for the bridge audit step.",
    )
    parser.add_argument("--bridge-latest-only", action="store_true", help="Force the bridge audit to report only the latest capture window.")
    parser.add_argument("--bridge-history-context", type=int, default=0, help="Override history context used with --bridge-latest-only.")
    parser.add_argument("--bridge-limit", type=int, default=0, help="Optional max number of bridge-audit fixtures to scan.")
    parser.add_argument(
        "--bridge-output-dir",
        default=str(DEFAULT_BRIDGE_REPORT_DIR),
        help="Directory for true-RL bridge readiness reports.",
    )
    parser.add_argument("--dataset-profile", choices=("smoke", "captured", "hybrid"), default="", help="Optional override for refresh dataset scope.")
    parser.add_argument("--policy-kind", choices=("mlp", "linear"), default="", help="Optional override for the trained policy kind.")
    parser.add_argument("--policy-output", default="", help="Optional explicit candidate policy output path.")
    parser.add_argument("--promote-policy", action="store_true", help="Promote the trained candidate policy into the runtime policy path after smoke validation.")
    parser.add_argument("--skip-smoke", action="store_true", help="Skip smoke validation after training.")
    parser.add_argument("--skip-eval", action="store_true", help="Skip offline dataset evaluation after training.")
    parser.add_argument("--smoke-force-rl", action="store_true", help="Also run smoke validation with RL forced on.")
    parser.add_argument("--allow-small-policy-dataset", action="store_true", help="Allow training to continue below the usual dataset-health floor.")
    parser.add_argument("--focus-encounter", action="append", default=[], help="Encounter profile id or signature to emphasize during training. Can be repeated.")
    parser.add_argument("--train-arg", action="append", default=[], help="Extra raw trainer arguments passed through to the underlying trainer.")
    parser.add_argument("--extra-refresh-arg", action="append", default=[], help="Extra raw arguments forwarded to refresh_combat_rl_pipeline.py.")
    parser.add_argument(
        "--summary-output",
        default=str(DEFAULT_SUMMARY_OUTPUT),
        help="Path for the run summary JSON written by this wrapper.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned commands without executing them.")
    return parser.parse_args()


def print_profiles() -> None:
    render_profiles("Available OW combat RL profiles:", PROFILE_DEFINITIONS)


def _count_json_files(root: Path) -> int:
    if not root.is_dir():
        return 0
    return sum(1 for item in root.rglob("*.json") if item.is_file())


def build_bridge_command(args: argparse.Namespace, profile: dict[str, Any]) -> tuple[list[str] | None, str]:
    if args.skip_bridge_check:
        return None, "skip_bridge_check_requested"

    capture_dir = Path(args.bridge_capture_dir).resolve()
    capture_count = _count_json_files(capture_dir)
    if capture_count <= 0:
        return None, f"no_json_captures_under:{capture_dir}"

    bridge = dict(profile.get("bridge", {}) or {})
    validate_script = (SCRIPTS_DIR / "validate_true_rl_bridge.py").resolve()
    command = [
        sys.executable,
        str(validate_script),
        "--capture-dir",
        str(capture_dir),
        "--output-dir",
        str(Path(args.bridge_output_dir).resolve()),
    ]

    latest_only = bool(bridge.get("latest_only", False) or args.bridge_latest_only)
    history_context = int(args.bridge_history_context or 0) or int(bridge.get("history_context", 0) or 0)
    limit = int(args.bridge_limit or 0) or int(bridge.get("limit", 0) or 0)

    if latest_only:
        command.append("--latest-only")
        append_value(command, "--history-context", max(1, history_context or 20))
    if limit > 0:
        append_value(command, "--limit", limit)
    return command, f"captures_found:{capture_count}"


def _collect_focus_encounters(profile_refresh: dict[str, Any], args: argparse.Namespace) -> list[str]:
    combined: list[str] = []
    seen: set[str] = set()
    for value in list(profile_refresh.get("focus_encounters", []) or []) + list(args.focus_encounter or []):
        text = str(value or "").strip()
        normalized = text.lower()
        if not text or normalized in seen:
            continue
        seen.add(normalized)
        combined.append(text)
    return combined


def build_refresh_command(args: argparse.Namespace, profile: dict[str, Any]) -> list[str] | None:
    refresh = profile.get("refresh")
    if not isinstance(refresh, dict):
        return None

    refresh_script = (SCRIPTS_DIR / "refresh_combat_rl_pipeline.py").resolve()
    command = [sys.executable, str(refresh_script)]

    dataset_profile = str(args.dataset_profile or refresh.get("dataset_profile", "hybrid")).strip()
    policy_kind = str(args.policy_kind or refresh.get("policy_kind", "mlp")).strip()
    append_value(command, "--dataset-profile", dataset_profile)
    append_value(command, "--policy-kind", policy_kind)

    if args.policy_output:
        append_value(command, "--policy-output", str(Path(args.policy_output).resolve()))

    append_flag(command, bool(refresh.get("include_latest_label_queue", False)), "--include-latest-label-queue")
    append_flag(command, bool(refresh.get("rebuild_sessions_from_captured", False)), "--rebuild-sessions-from-captured")
    append_flag(command, bool(args.promote_policy), "--promote-policy")
    append_flag(command, bool(args.skip_smoke), "--skip-smoke")
    append_flag(command, bool(args.skip_eval), "--skip-eval")
    append_flag(command, bool(args.smoke_force_rl), "--smoke-force-rl")
    append_flag(command, bool(args.allow_small_policy_dataset), "--allow-small-policy-dataset")
    append_flag(command, bool(refresh.get("allow_small_teacher_label_set", False)), "--allow-small-teacher-label-set")
    append_flag(command, bool(refresh.get("allow_ungated_teacher_labels", False)), "--allow-ungated-teacher-labels")

    for flag, key in (
        ("--teacher-min-confidence", "teacher_min_confidence"),
        ("--teacher-label-weight", "teacher_label_weight"),
        ("--manual-label-weight", "manual_label_weight"),
        ("--local-teacher-weight", "local_teacher_weight"),
        ("--teacher-label-min-rows", "teacher_label_min_rows"),
        ("--teacher-training-min-rows", "teacher_training_min_rows"),
        ("--teacher-tag-min-accuracy", "teacher_tag_min_accuracy"),
        ("--teacher-tag-min-cases", "teacher_tag_min_cases"),
        ("--focus-encounter-weight", "focus_encounter_weight"),
        ("--low-hp-loss-threshold", "low_hp_loss_threshold"),
        ("--low-hp-loss-weight", "low_hp_loss_weight"),
        ("--high-hp-loss-threshold", "high_hp_loss_threshold"),
        ("--high-hp-loss-weight", "high_hp_loss_weight")
    ):
        if key in refresh:
            append_value(command, flag, refresh[key])

    focus_encounters = _collect_focus_encounters(refresh, args)
    append_repeated_values(command, "--focus-encounter", focus_encounters)

    train_args = [str(item) for item in list(refresh.get("train_args", []) or [])]
    train_args.extend(str(item) for item in list(args.train_arg or []))
    for raw_arg in train_args:
        text = str(raw_arg or "").strip()
        if not text:
            continue
        # Values like `--epochs` must be attached with `=` to avoid argparse
        # interpreting them as top-level options of refresh_combat_rl_pipeline.
        if text.startswith("-"):
            command.append(f"--train-arg={text}")
        else:
            command.extend(["--train-arg", text])

    for extra_arg in list(args.extra_refresh_arg or []):
        text = str(extra_arg or "").strip()
        if text:
            command.append(text)
    return command


def main() -> int:
    args = parse_args()
    if args.list_profiles:
        print_profiles()
        return 0

    profile = PROFILE_DEFINITIONS[str(args.profile)]
    summary_path = Path(args.summary_output).resolve()
    summary: dict[str, Any] = {
        "system_id": "ow_sts2_combat_rl_v1",
        "profile": str(args.profile),
        "profile_description": profile["description"],
        "started_at": datetime.now(timezone.utc).isoformat(),
        "summary_output": str(summary_path),
        "commands": [],
        "status": "running",
        "system_home": str(Path(__file__).resolve().parent),
        "profile_source": str(PROFILE_PATH.resolve())
    }

    try:
        bridge_command, bridge_reason = build_bridge_command(args, profile)
        if bridge_command is None:
            print("== Validate True RL Bridge ==")
            print(f"Skipped: {bridge_reason}")
            summary["commands"].append(
                {
                    "step": "validate_true_rl_bridge",
                    "status": "skipped",
                    "reason": bridge_reason
                }
            )
        else:
            bridge_entry = {
                "step": "validate_true_rl_bridge",
                "status": "planned" if args.dry_run else "running",
                "command": bridge_command,
                "reason": bridge_reason,
            }
            summary["commands"].append(bridge_entry)
            print("== Validate True RL Bridge ==")
            bridge_returncode = run_command(bridge_command, dry_run=args.dry_run)
            if args.dry_run:
                bridge_entry["status"] = "planned"
            elif bridge_returncode == 0:
                bridge_entry["status"] = "completed"
                bridge_entry["returncode"] = 0
            else:
                bridge_entry["status"] = "failed"
                bridge_entry["returncode"] = int(bridge_returncode)
                raise RuntimeError(f"validate_true_rl_bridge exited with code {bridge_returncode}.")

        refresh_command = build_refresh_command(args, profile)
        if refresh_command is None:
            print("== Refresh Combat RL Pipeline ==")
            print("Skipped: profile_has_no_training_stage")
            summary["commands"].append(
                {
                    "step": "refresh_combat_rl_pipeline",
                    "status": "skipped",
                    "reason": "profile_has_no_training_stage"
                }
            )
        else:
            refresh_entry = {
                "step": "refresh_combat_rl_pipeline",
                "status": "planned" if args.dry_run else "running",
                "command": refresh_command,
            }
            summary["commands"].append(refresh_entry)
            print("== Refresh Combat RL Pipeline ==")
            refresh_returncode = run_command(refresh_command, dry_run=args.dry_run)
            if args.dry_run:
                refresh_entry["status"] = "planned"
            elif refresh_returncode == 0:
                refresh_entry["status"] = "completed"
                refresh_entry["returncode"] = 0
            else:
                refresh_entry["status"] = "failed"
                refresh_entry["returncode"] = int(refresh_returncode)
                raise RuntimeError(f"refresh_combat_rl_pipeline exited with code {refresh_returncode}.")

        summary["status"] = "dry_run" if args.dry_run else "completed"
        summary["completed_at"] = datetime.now(timezone.utc).isoformat()
        write_summary(summary_path, summary)
        print("")
        print(f"OW combat RL system summary: {summary_path}")
        return 0
    except Exception as exc:
        summary["status"] = "failed"
        summary["completed_at"] = datetime.now(timezone.utc).isoformat()
        summary["error"] = f"{exc.__class__.__name__}: {exc}"
        write_summary(summary_path, summary)
        print("")
        print(f"OW combat RL system summary: {summary_path}")
        print(f"OW combat RL system failed: {summary['error']}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
