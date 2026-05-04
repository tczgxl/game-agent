from __future__ import annotations

from pathlib import Path


RUNTIME_DIR_NAME = "runtime"
SKILLS_DIR_NAME = "skills"
DATA_DIR_NAME = "data"
WIKI_FILE_NAME = "ow_wiki.json"


def get_adapter_root(adapter_dir: str = "") -> Path:
    if adapter_dir:
        return Path(adapter_dir).resolve()
    return Path(__file__).resolve().parent.parent


def get_runtime_dir(adapter_dir: str = "") -> Path:
    runtime_dir = get_adapter_root(adapter_dir) / RUNTIME_DIR_NAME
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir


def get_runtime_file(file_name: str, adapter_dir: str = "") -> str:
    return str((get_runtime_dir(adapter_dir) / file_name).resolve())


def get_skills_dir(adapter_dir: str = "") -> Path:
    return get_adapter_root(adapter_dir) / SKILLS_DIR_NAME


def get_data_dir(adapter_dir: str = "") -> Path:
    return get_adapter_root(adapter_dir) / DATA_DIR_NAME


def get_default_wiki_paths(adapter_dir: str = "") -> list[str]:
    adapter_root = get_adapter_root(adapter_dir)
    skills_dir = get_skills_dir(adapter_dir)
    data_dir = get_data_dir(adapter_dir)
    current_dir = Path(__file__).resolve().parent
    candidates = [
        data_dir / WIKI_FILE_NAME,
        adapter_root / WIKI_FILE_NAME,
        skills_dir / WIKI_FILE_NAME,
        current_dir / WIKI_FILE_NAME,
    ]

    unique_paths: list[str] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique_paths.append(str(resolved))
    return unique_paths
