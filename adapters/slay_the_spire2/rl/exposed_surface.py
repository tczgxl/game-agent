from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


RL_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = RL_DIR.parent
SCRIPTS_DIR = ADAPTER_DIR / "scripts"
PROFILE_PATH = RL_DIR / "profiles.json"


CORE_HANDOFF_FILES: tuple[str, ...] = (
    "adapters/slay_the_spire2/rl/run_system.py",
    "adapters/slay_the_spire2/rl/profiles.json",
    "adapters/slay_the_spire2/rl/exposed_surface.py",
    "adapters/slay_the_spire2/rl/EXTERNAL_AI_HANDOFF.md",
    "adapters/slay_the_spire2/rl/EXTERNAL_AI_PROMPT.md",
    "adapters/slay_the_spire2/scripts/run_ow_combat_rl_system.py",
    "adapters/slay_the_spire2/scripts/refresh_combat_rl_pipeline.py",
    "adapters/slay_the_spire2/scripts/export_combat_rl_samples.py",
    "adapters/slay_the_spire2/scripts/train_combat_linear_ranker.py",
    "adapters/slay_the_spire2/scripts/train_combat_mlp_ranker.py",
    "adapters/slay_the_spire2/scripts/evaluate_combat_rl_policy.py",
    "adapters/slay_the_spire2/scripts/runtime_layout.py",
    "adapters/slay_the_spire2/skills/combat_rl.py",
    "adapters/slay_the_spire2/skills/combat_runtime_bridge.py",
    "adapters/slay_the_spire2/system_support.py",
)


def _python_executable(python_executable: str = "") -> str:
    text = str(python_executable or "").strip()
    if text:
        return text
    return str(sys.executable)


def _script_path(name: str) -> str:
    return str((SCRIPTS_DIR / name).resolve())


def _coerce_args(extra_args: list[str] | tuple[str, ...] | None) -> list[str]:
    values = []
    for item in list(extra_args or []):
        text = str(item or "").strip()
        if text:
            values.append(text)
    return values


def command_to_shell(command: list[str]) -> str:
    return subprocess.list2cmdline([str(item) for item in command])


def load_profiles() -> dict[str, dict[str, Any]]:
    payload = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("profiles.json root must be an object.")
    normalized: dict[str, dict[str, Any]] = {}
    for key, value in payload.items():
        if isinstance(value, dict):
            normalized[str(key)] = dict(value)
    return normalized


def list_profile_descriptions() -> dict[str, str]:
    profiles = load_profiles()
    return {name: str(data.get("description", "")).strip() for name, data in profiles.items()}


def build_system_command(
    *,
    profile: str = "incremental",
    python_executable: str = "",
    dry_run: bool = False,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    command = [
        _python_executable(python_executable),
        str((RL_DIR / "run_system.py").resolve()),
        "--profile",
        str(profile),
    ]
    if dry_run:
        command.append("--dry-run")
    command.extend(_coerce_args(extra_args))
    return command


def build_refresh_command(
    *,
    dataset_profile: str = "hybrid",
    policy_kind: str = "mlp",
    python_executable: str = "",
    promote_policy: bool = False,
    include_latest_label_queue: bool = True,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    command = [
        _python_executable(python_executable),
        _script_path("refresh_combat_rl_pipeline.py"),
        "--dataset-profile",
        str(dataset_profile),
        "--policy-kind",
        str(policy_kind),
    ]
    if promote_policy:
        command.append("--promote-policy")
    if include_latest_label_queue:
        command.append("--include-latest-label-queue")
    command.extend(_coerce_args(extra_args))
    return command


def build_export_command(
    *,
    python_executable: str = "",
    include_smoke: bool = True,
    include_captured: bool = True,
    include_latest_label_queue: bool = True,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    command = [
        _python_executable(python_executable),
        _script_path("export_combat_rl_samples.py"),
    ]
    if include_smoke:
        command.append("--include-smoke")
    if include_captured:
        command.append("--include-captured")
    if include_latest_label_queue:
        command.append("--include-latest-label-queue")
    command.extend(_coerce_args(extra_args))
    return command


def build_train_command(
    *,
    policy_kind: str = "mlp",
    python_executable: str = "",
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    normalized = str(policy_kind or "").strip().lower()
    if normalized not in {"mlp", "linear"}:
        raise ValueError("policy_kind must be either `mlp` or `linear`.")

    script_name = "train_combat_mlp_ranker.py" if normalized == "mlp" else "train_combat_linear_ranker.py"
    command = [
        _python_executable(python_executable),
        _script_path(script_name),
    ]
    command.extend(_coerce_args(extra_args))
    return command


def build_eval_command(
    *,
    policy_path: str,
    python_executable: str = "",
    input_path: str = "",
    output_json: str = "",
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    command = [
        _python_executable(python_executable),
        _script_path("evaluate_combat_rl_policy.py"),
        "--policy",
        str(Path(policy_path).resolve()),
    ]
    if str(input_path or "").strip():
        command.extend(["--input", str(Path(input_path).resolve())])
    if str(output_json or "").strip():
        command.extend(["--output-json", str(Path(output_json).resolve())])
    command.extend(_coerce_args(extra_args))
    return command


def build_external_handoff_payload() -> dict[str, Any]:
    profile_descriptions = list_profile_descriptions()
    return {
        "surface_id": "sts2_rl_exposed_surface_v1",
        "profile_descriptions": profile_descriptions,
        "core_handoff_files": list(CORE_HANDOFF_FILES),
        "commands": {
            "system_dry_run": command_to_shell(build_system_command(dry_run=True)),
            "refresh_hybrid_mlp": command_to_shell(build_refresh_command(dataset_profile="hybrid", policy_kind="mlp")),
            "export_hybrid_dataset": command_to_shell(build_export_command()),
            "train_mlp": command_to_shell(build_train_command(policy_kind="mlp")),
            "train_linear": command_to_shell(build_train_command(policy_kind="linear")),
        },
    }


def write_external_handoff_payload(target_path: str | Path) -> Path:
    output_path = Path(target_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(build_external_handoff_payload(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output_path


__all__ = [
    "CORE_HANDOFF_FILES",
    "build_eval_command",
    "build_export_command",
    "build_external_handoff_payload",
    "build_refresh_command",
    "build_system_command",
    "build_train_command",
    "command_to_shell",
    "list_profile_descriptions",
    "load_profiles",
    "write_external_handoff_payload",
]
