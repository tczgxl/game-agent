from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable


ProfileValidator = Callable[[str, dict[str, Any]], dict[str, Any]]


def load_profile_definitions(
    path: Path,
    *,
    empty_message: str,
    validator: ProfileValidator | None = None,
) -> dict[str, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Profile root must be a JSON object: {path}")

    normalized: dict[str, dict[str, Any]] = {}
    for key, value in payload.items():
        if not isinstance(value, dict):
            continue
        name = str(key).strip()
        if not name:
            continue
        normalized[name] = validator(name, value) if validator else dict(value)

    if not normalized:
        raise ValueError(empty_message)
    return normalized


def print_profiles(header: str, profiles: dict[str, dict[str, Any]]) -> None:
    print(f"{header}\n")
    for name in sorted(profiles):
        profile = profiles[name]
        print(f"- {name}: {profile['description']}")


def append_value(command: list[str], flag: str, value: Any) -> None:
    text = str(value or "").strip()
    if text:
        command.extend([flag, text])


def append_flag(command: list[str], enabled: bool, flag: str) -> None:
    if enabled:
        command.append(flag)


def append_repeated_values(command: list[str], flag: str, values: list[str] | tuple[str, ...]) -> None:
    for value in values:
        text = str(value or "").strip()
        if text:
            command.extend([flag, text])


def run_command(command: list[str], *, dry_run: bool) -> int:
    print("")
    print("Command:", subprocess.list2cmdline(command))
    if dry_run:
        return 0
    completed = subprocess.run(command, check=False)
    return int(completed.returncode)


def load_json_report(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def apply_report_result(step_entry: dict[str, Any], *, returncode: int, report: dict[str, Any]) -> None:
    if returncode == 0:
        step_entry["status"] = str(report.get("status", "completed") or "completed")
    else:
        step_entry["status"] = str(report.get("status", "failed") or "failed")
    step_entry["returncode"] = int(returncode)
    if report:
        step_entry["report_status"] = report.get("status")
    error_text = str(report.get("error", "") or "").strip()
    if error_text:
        step_entry["error"] = error_text


def write_summary(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
