from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from workspace_platform.paths import resolve_path


def get_gui_python_executable(python_executable: str = "") -> str:
    raw_executable = str(python_executable or sys.executable or "").strip()
    if not raw_executable:
        return raw_executable

    current = Path(raw_executable)
    if os.name != "nt":
        return str(current)

    candidate_names = []
    lower_name = current.name.lower()
    if lower_name == "pythonw.exe":
        candidate_names.append(current)
    elif lower_name == "python.exe":
        candidate_names.append(current.with_name("pythonw.exe"))
    else:
        candidate_names.append(current.parent / "pythonw.exe")
    candidate_names.append(current.parent / "pythonw.exe")
    candidate_names.append(current)

    seen: set[str] = set()
    for candidate in candidate_names:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists():
            return str(candidate)

    return str(current)


def get_console_python_executable(python_executable: str = "") -> str:
    raw_executable = str(python_executable or sys.executable or "").strip()
    if not raw_executable:
        return raw_executable

    current = Path(raw_executable)
    if os.name != "nt":
        return str(current)

    candidate_names = []
    lower_name = current.name.lower()
    if lower_name == "pythonw.exe":
        candidate_names.append(current.with_name("python.exe"))
    elif lower_name == "python.exe":
        candidate_names.append(current)
    else:
        candidate_names.append(current.parent / "python.exe")
    candidate_names.append(current.parent / "python.exe")
    candidate_names.append(current)

    seen: set[str] = set()
    for candidate in candidate_names:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists():
            return str(candidate)

    return str(current)


def get_hidden_subprocess_kwargs() -> dict[str, Any]:
    if os.name != "nt":
        return {}

    kwargs: dict[str, Any] = {}
    creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0) or 0)
    if creationflags:
        kwargs["creationflags"] = creationflags

    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    startf_use_show_window = int(getattr(subprocess, "STARTF_USESHOWWINDOW", 0) or 0)
    sw_hide = int(getattr(subprocess, "SW_HIDE", 0) or 0)
    if startupinfo_cls and startf_use_show_window:
        startupinfo = startupinfo_cls()
        startupinfo.dwFlags |= startf_use_show_window
        startupinfo.wShowWindow = sw_hide
        kwargs["startupinfo"] = startupinfo

    return kwargs


def relaunch_with_gui_python_if_needed(script_path: str, argv: list[str] | None = None) -> bool:
    if os.name != "nt":
        return False
    if os.environ.get("NEXUS_KEEP_CONSOLE") == "1":
        return False
    if os.environ.get("NEXUS_WINDOWLESS_RELAUNCH") == "1":
        return False

    current_executable = str(sys.executable or "").strip()
    if not current_executable or Path(current_executable).name.lower() == "pythonw.exe":
        return False

    gui_executable = get_gui_python_executable(current_executable)
    if not gui_executable or Path(gui_executable).name.lower() != "pythonw.exe":
        return False

    target_script = Path(resolve_path(script_path))
    env = os.environ.copy()
    env["NEXUS_WINDOWLESS_RELAUNCH"] = "1"

    cmd = [gui_executable, str(target_script)]
    cmd.extend(list(argv if argv is not None else sys.argv[1:]))

    popen_kwargs: dict[str, Any] = {
        "cwd": str(target_script.parent),
        "env": env,
    }
    popen_kwargs.update(get_hidden_subprocess_kwargs())
    subprocess.Popen(cmd, **popen_kwargs)
    return True


__all__ = [
    "get_console_python_executable",
    "get_gui_python_executable",
    "get_hidden_subprocess_kwargs",
    "relaunch_with_gui_python_if_needed",
]
