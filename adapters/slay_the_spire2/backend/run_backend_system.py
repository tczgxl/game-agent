from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = BACKEND_DIR.parent
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
PROFILE_PATH = BACKEND_DIR / "profiles.json"

if str(ADAPTER_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTER_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from scripts.runtime_layout import BACKEND_REPORT_DIR, BACKEND_SYSTEM_SUMMARY
from system_support import (
    append_flag,
    append_value,
    apply_report_result,
    load_json_report,
    load_profile_definitions,
    print_profiles as render_profiles,
    run_command,
    write_summary,
)

DEFAULT_OUTPUT_DIR = BACKEND_REPORT_DIR
DEFAULT_SUMMARY_OUTPUT = BACKEND_SYSTEM_SUMMARY


def _require_text(profile_name: str, payload: dict[str, Any], key: str) -> str:
    text = str(payload.get(key, "") or "").strip()
    if not text:
        raise ValueError(f"Backend profile `{profile_name}` is missing non-empty `{key}`.")
    return text


def _require_bool(profile_name: str, payload: dict[str, Any], key: str, *, default: bool = False) -> bool:
    if key not in payload:
        return default
    value = payload[key]
    if not isinstance(value, bool):
        raise ValueError(f"Backend profile `{profile_name}` field `{key}` must be a boolean.")
    return value


def _normalize_backend_profile(profile_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "description": _require_text(profile_name, payload, "description"),
        "backend": _require_text(profile_name, payload, "backend"),
        "mode": _require_text(profile_name, payload, "mode"),
        "base_url": str(payload.get("base_url", "") or "").strip(),
        "run_smoke": _require_bool(profile_name, payload, "run_smoke"),
        "run_reuse_smoke": _require_bool(profile_name, payload, "run_reuse_smoke"),
    }


PROFILE_DEFINITIONS = load_profile_definitions(
    PROFILE_PATH,
    empty_message=f"No usable backend profiles found in {PROFILE_PATH}",
    validator=_normalize_backend_profile,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the STS2 backend system checks. This wraps backend profile "
            "selection, unified doctor diagnostics, backend smoke, and live "
            "strategy reuse smoke."
        )
    )
    parser.add_argument("--profile", choices=tuple(sorted(PROFILE_DEFINITIONS)), default="godot_direct")
    parser.add_argument("--list-profiles", action="store_true", help="Print available backend profiles and exit.")
    parser.add_argument("--base-url", default="", help="Optional base URL override for the selected profile.")
    parser.add_argument("--expect-screen", default="", help="Optional expected adapter screen for doctor/smoke checks.")
    parser.add_argument("--dump-state", action="store_true", help="Include the full mapped state in generated reports.")
    parser.add_argument("--preflight-timeout", type=float, default=1.0, help="TCP precheck timeout in seconds.")
    parser.add_argument("--skip-connectivity-precheck", action="store_true", help="Skip TCP precheck in doctor/smoke steps.")
    parser.add_argument("--doctor-only", action="store_true", help="Run only the doctor step, even if the profile normally runs smoke.")
    parser.add_argument("--run-smoke", action="store_true", help="Force the smoke step even if the profile normally skips it.")
    parser.add_argument(
        "--run-reuse-smoke",
        action="store_true",
        help="Force the live strategy reuse smoke step even if the profile normally skips it.",
    )
    parser.add_argument(
        "--skip-reuse-smoke",
        action="store_true",
        help="Skip the live strategy reuse smoke step even if the profile normally runs it.",
    )
    parser.add_argument("--listen-seconds", type=float, default=0.0, help="Optional smoke listen window for direct backend polling events.")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Directory for doctor/smoke JSON reports.")
    parser.add_argument("--summary-output", default=str(DEFAULT_SUMMARY_OUTPUT), help="Path for the system summary JSON.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned commands without executing them.")
    return parser.parse_args()


def print_profiles() -> None:
    render_profiles("Available STS2 backend profiles:", PROFILE_DEFINITIONS)


def build_common_args(profile: dict[str, Any], args: argparse.Namespace) -> list[str]:
    command_args: list[str] = []
    append_value(command_args, "--backend", profile.get("backend", ""))
    append_value(command_args, "--mode", profile.get("mode", ""))
    append_value(command_args, "--base-url", args.base_url or profile.get("base_url", ""))
    append_value(command_args, "--expect-screen", args.expect_screen)
    append_value(command_args, "--preflight-timeout", args.preflight_timeout)
    append_flag(command_args, bool(args.dump_state), "--dump-state")
    append_flag(command_args, bool(args.skip_connectivity_precheck), "--skip-connectivity-precheck")
    return command_args


def build_doctor_command(profile: dict[str, Any], args: argparse.Namespace, output_dir: Path) -> tuple[list[str], Path]:
    report_path = output_dir / f"{args.profile}_doctor.json"
    command = [sys.executable, str((SCRIPTS_DIR / "doctor_game_backend.py").resolve())]
    command.extend(build_common_args(profile, args))
    command.extend(["--output", str(report_path)])
    return command, report_path


def build_smoke_command(profile: dict[str, Any], args: argparse.Namespace, output_dir: Path) -> tuple[list[str], Path]:
    report_path = output_dir / f"{args.profile}_smoke.json"
    command = [sys.executable, str((SCRIPTS_DIR / "smoke_godot_upstream_backend.py").resolve())]
    command.extend(build_common_args(profile, args))
    append_value(command, "--listen-seconds", args.listen_seconds)
    command.extend(["--output", str(report_path)])
    return command, report_path


def build_reuse_smoke_command(profile: dict[str, Any], args: argparse.Namespace, output_dir: Path) -> tuple[list[str], Path]:
    report_path = output_dir / f"{args.profile}_reuse.json"
    command = [sys.executable, str((SCRIPTS_DIR / "smoke_live_adapter_reuse.py").resolve())]
    command.extend(build_common_args(profile, args))
    command.extend(["--output", str(report_path)])
    return command, report_path


def should_run_smoke(profile: dict[str, Any], args: argparse.Namespace) -> bool:
    if args.doctor_only:
        return False
    if args.run_smoke:
        return True
    return bool(profile.get("run_smoke", False))


def should_run_reuse_smoke(profile: dict[str, Any], args: argparse.Namespace) -> bool:
    if args.doctor_only or args.skip_reuse_smoke:
        return False
    if args.run_reuse_smoke:
        return True
    return bool(profile.get("run_reuse_smoke", False))


def main() -> int:
    args = parse_args()
    if args.list_profiles:
        print_profiles()
        return 0

    profile = PROFILE_DEFINITIONS[str(args.profile)]
    output_dir = Path(args.output_dir).resolve()
    summary_path = Path(args.summary_output).resolve()
    summary: dict[str, Any] = {
        "system_id": "ow_sts2_backend_system_v2",
        "profile": str(args.profile),
        "profile_description": profile.get("description", ""),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "output_dir": str(output_dir),
        "summary_output": str(summary_path),
        "profile_source": str(PROFILE_PATH.resolve()),
        "dry_run": bool(args.dry_run),
        "status": "running",
        "commands": [],
    }

    try:
        output_dir.mkdir(parents=True, exist_ok=True)

        doctor_command, doctor_report_path = build_doctor_command(profile, args, output_dir)
        doctor_entry = {
            "step": "doctor_game_backend",
            "status": "planned" if args.dry_run else "running",
            "command": doctor_command,
            "report_path": str(doctor_report_path),
        }
        summary["commands"].append(doctor_entry)
        print("== Doctor Game Backend ==")
        doctor_returncode = run_command(doctor_command, dry_run=args.dry_run)
        if args.dry_run:
            doctor_entry["status"] = "planned"
        else:
            doctor_report = load_json_report(doctor_report_path)
            apply_report_result(doctor_entry, returncode=doctor_returncode, report=doctor_report)
            if doctor_returncode != 0:
                summary["commands"].append(
                    {
                        "step": "smoke_godot_upstream_backend",
                        "status": "skipped",
                        "reason": "doctor_step_did_not_finish_ready",
                    }
                )
                summary["commands"].append(
                    {
                        "step": "smoke_live_adapter_reuse",
                        "status": "skipped",
                        "reason": "doctor_step_did_not_finish_ready",
                    }
                )
                summary["status"] = str(doctor_entry.get("status", "failed"))
                summary["completed_at"] = datetime.now(timezone.utc).isoformat()
                summary["error"] = str(
                    doctor_entry.get(
                        "error",
                        f"doctor_game_backend exited with code {doctor_returncode}.",
                    )
                )
                write_summary(summary_path, summary)
                print("")
                print(f"Backend system summary: {summary_path}")
                print(f"Backend system stopped at doctor_game_backend: {summary['error']}")
                return int(doctor_returncode)

        if should_run_smoke(profile, args):
            smoke_command, smoke_report_path = build_smoke_command(profile, args, output_dir)
            smoke_entry = {
                "step": "smoke_godot_upstream_backend",
                "status": "planned" if args.dry_run else "running",
                "command": smoke_command,
                "report_path": str(smoke_report_path),
            }
            summary["commands"].append(smoke_entry)
            print("== Smoke Backend ==")
            smoke_returncode = run_command(smoke_command, dry_run=args.dry_run)
            if args.dry_run:
                smoke_entry["status"] = "planned"
            else:
                smoke_report = load_json_report(smoke_report_path)
                apply_report_result(smoke_entry, returncode=smoke_returncode, report=smoke_report)
                if smoke_returncode != 0:
                    summary["status"] = str(smoke_entry.get("status", "failed"))
                    summary["completed_at"] = datetime.now(timezone.utc).isoformat()
                    summary["error"] = str(
                        smoke_entry.get(
                            "error",
                            f"smoke_godot_upstream_backend exited with code {smoke_returncode}.",
                        )
                    )
                    write_summary(summary_path, summary)
                    print("")
                    print(f"Backend system summary: {summary_path}")
                    print(f"Backend system stopped at smoke_godot_upstream_backend: {summary['error']}")
                    return int(smoke_returncode)
        else:
            summary["commands"].append(
                {
                    "step": "smoke_godot_upstream_backend",
                    "status": "skipped",
                    "reason": "profile_or_flags_disable_smoke",
                }
            )
            print("== Smoke Backend ==")
            print("Skipped: profile_or_flags_disable_smoke")

        if should_run_reuse_smoke(profile, args):
            reuse_command, reuse_report_path = build_reuse_smoke_command(profile, args, output_dir)
            reuse_entry = {
                "step": "smoke_live_adapter_reuse",
                "status": "planned" if args.dry_run else "running",
                "command": reuse_command,
                "report_path": str(reuse_report_path),
            }
            summary["commands"].append(reuse_entry)
            print("== Reuse Smoke ==")
            reuse_returncode = run_command(reuse_command, dry_run=args.dry_run)
            if args.dry_run:
                reuse_entry["status"] = "planned"
            else:
                reuse_report = load_json_report(reuse_report_path)
                apply_report_result(reuse_entry, returncode=reuse_returncode, report=reuse_report)
                if reuse_returncode != 0:
                    summary["status"] = str(reuse_entry.get("status", "failed"))
                    summary["completed_at"] = datetime.now(timezone.utc).isoformat()
                    summary["error"] = str(
                        reuse_entry.get(
                            "error",
                            f"smoke_live_adapter_reuse exited with code {reuse_returncode}.",
                        )
                    )
                    write_summary(summary_path, summary)
                    print("")
                    print(f"Backend system summary: {summary_path}")
                    print(f"Backend system stopped at smoke_live_adapter_reuse: {summary['error']}")
                    return int(reuse_returncode)
        else:
            summary["commands"].append(
                {
                    "step": "smoke_live_adapter_reuse",
                    "status": "skipped",
                    "reason": "profile_or_flags_disable_reuse_smoke",
                }
            )
            print("== Reuse Smoke ==")
            print("Skipped: profile_or_flags_disable_reuse_smoke")

        summary["status"] = "dry_run" if args.dry_run else "completed"
        summary["completed_at"] = datetime.now(timezone.utc).isoformat()
        write_summary(summary_path, summary)
        print("")
        print(f"Backend system summary: {summary_path}")
        return 0
    except Exception as exc:
        summary["status"] = "failed"
        summary["completed_at"] = datetime.now(timezone.utc).isoformat()
        summary["error"] = f"{exc.__class__.__name__}: {exc}"
        write_summary(summary_path, summary)
        print("")
        print(f"Backend system summary: {summary_path}")
        print(f"Backend system failed unexpectedly: {summary['error']}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
