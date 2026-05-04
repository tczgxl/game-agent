from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config


RUNTIME_DIR = Path(project_config.get_adapter_runtime_dir(str(ADAPTER_DIR), create=True))
BENCHMARK_DIR = Path(project_config.get_runtime_data_subdir("wiki_retrieval_benchmark", create=True))

DEFAULT_CASE_LOG = {
    "version": 2,
    "updated_at": "",
    "cases": [],
    "auto_log_state": {
        "last_auto_logged_at": "",
        "recent_signatures": {},
    },
}
DEFAULT_SOUL_PROFILE = {
    "version": 2,
    "updated_at": "",
    "player_profile": {
        "courage": 0.5,
        "curiosity": 0.7,
        "frustration_tolerance": 0.5,
        "spoiler_tolerance": 0.3,
        "prefers_nudge_vs_answer": 0.7,
        "prefers_lore_vs_practical": 0.5,
        "conversation_energy": 0.5,
    },
    "companion_profile": {
        "identity_style": "space_companion",
        "tone": "gentle_observant",
        "reply_format": "short_natural",
    },
    "notes": [],
    "auto_update_state": {
        "last_checked_at": 0.0,
        "rule_timestamps": {},
        "dimension_timestamps": {},
    },
}
DEFAULT_SHIP_LOG = {
    "last_updated": "",
    "planets": {},
}
DEFAULT_WIKI_STUB_DRAFTS = {
    "version": 2,
    "updated_at": "",
    "drafts": {},
}


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def reset_runtime_state(*, prune_benchmark_history: bool) -> list[str]:
    actions: list[str] = []
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    _write_json(RUNTIME_DIR / "alice_memory.json", [])
    actions.append("reset runtime/alice_memory.json")

    _write_json(RUNTIME_DIR / "ceshi.json", [])
    actions.append("reset runtime/ceshi.json")

    _write_json(RUNTIME_DIR / "case_log.json", DEFAULT_CASE_LOG)
    actions.append("reset runtime/case_log.json")

    _write_json(RUNTIME_DIR / "ship_log.json", DEFAULT_SHIP_LOG)
    actions.append("reset runtime/ship_log.json")

    _write_json(RUNTIME_DIR / "soul_profile.json", DEFAULT_SOUL_PROFILE)
    actions.append("reset runtime/soul_profile.json")

    _write_json(RUNTIME_DIR / "wiki_stub_drafts.json", DEFAULT_WIKI_STUB_DRAFTS)
    actions.append("reset runtime/wiki_stub_drafts.json")

    session_summary = RUNTIME_DIR / "session_summary.json"
    if session_summary.exists():
        session_summary.unlink()
        actions.append("removed runtime/session_summary.json")

    cache_dir = ADAPTER_DIR / "skills" / "__pycache__"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
        actions.append("removed skills/__pycache__")

    if prune_benchmark_history and BENCHMARK_DIR.exists():
        for report_path in BENCHMARK_DIR.glob("report_*.*"):
            report_path.unlink()
            actions.append(f"removed {report_path.relative_to(PROJECT_ROOT)}")

    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset Outer Wilds runtime state for a clean debug session.")
    parser.add_argument(
        "--keep-benchmark-history",
        action="store_true",
        help="Keep timestamped wiki benchmark reports under runtime_data/wiki_retrieval_benchmark.",
    )
    args = parser.parse_args()

    actions = reset_runtime_state(prune_benchmark_history=not args.keep_benchmark_history)
    for item in actions:
        print(item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
