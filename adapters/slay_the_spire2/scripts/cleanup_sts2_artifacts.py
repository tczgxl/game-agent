from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ADAPTER_DIR / "fixtures"
WORKSPACE_ROOT = ADAPTER_DIR.resolve()
PROJECT_ROOT = ADAPTER_DIR.parent.parent
CAPTURED_ROOT = FIXTURES_DIR / "captured"
LIVE_TRAINING_CAPTURES_DIR = CAPTURED_ROOT / "live_training_runs"
LIVE_COACH_CAPTURES_DIR = CAPTURED_ROOT / "live_coach"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import (
    AUTO_CLIMB_LOOP_DIR,
    COMBAT_ENCOUNTER_LABELS,
    COMBAT_ENCOUNTER_TRAINING_LABELS,
    COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS,
    COMBAT_TEACHER_TRAINING_LABELS,
    CANDIDATE_POLICY_DIR,
    DATASET_DIR,
    ENCOUNTER_REVIEW_QUEUE_DIR,
    ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR,
    EVAL_REPORT_DIR,
    GUIDED_TRAINING_PACK_DIR,
    HIGH_DISAGREEMENT_QUEUE_DIR,
    LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR,
    LIVE_COACH_LABEL_QUEUE_DIR,
    LIVE_COACH_SESSION_DIR,
    LIVE_TRAINING_RUN_SUMMARY_DIR,
    PARITY_CASE_DIR,
    PARITY_REPORT_DIR,
    RUNTIME_DIR,
    TEACHER_REPAIR_QUEUE_DIR,
    TRANSITION_SESSION_DIR,
    TRUE_RL_BRIDGE_REPORT_DIR,
)


LIVE_TRAINING_RUNS_DIR = LIVE_TRAINING_RUN_SUMMARY_DIR
AUTO_CLIMB_LOOPS_DIR = AUTO_CLIMB_LOOP_DIR
LIVE_COACH_SESSIONS_DIR = LIVE_COACH_SESSION_DIR
TRANSITION_SESSIONS_DIR = TRANSITION_SESSION_DIR
GUIDED_TRAINING_PACKS_DIR = GUIDED_TRAINING_PACK_DIR


@dataclass(frozen=True)
class CleanupItem:
    path: Path
    reason: str
    category: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Clean low-risk temporary/debug/cache artifacts and optionally prune regenerated RL run histories "
            "under adapters/slay_the_spire2."
        )
    )
    parser.add_argument(
        "--profile",
        choices=("none", "slim-train", "runtime-only"),
        default="none",
        help=(
            "Preset cleanup profile. "
            "'slim-train' removes bulky raw run history and regenerated datasets but keeps reviewed labels for future training. "
            "'runtime-only' further removes training labels/queues and leaves only the runtime policies plus code."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete the matched artifacts. Default is dry-run.",
    )
    parser.add_argument(
        "--include-legacy-queues",
        action="store_true",
        help="Also delete old unreferenced queue directories under the adapter runtime directory, such as live_capture_encounter_queue.",
    )
    parser.add_argument(
        "--include-generated-intermediate",
        action="store_true",
        help="Also delete generated check/tmp artifacts such as *.check.json and *.tmp.json.",
    )
    parser.add_argument(
        "--remove-empty-session-files",
        action="store_true",
        help="Also delete zero-byte session JSON files and leftover *.tmp session artifacts.",
    )
    parser.add_argument(
        "--keep-live-training-runs",
        type=int,
        default=-1,
        help="Keep only the newest N directories under the adapter runtime live_training_runs directory. Negative disables pruning.",
    )
    parser.add_argument(
        "--keep-auto-climb-loops",
        type=int,
        default=-1,
        help="Keep only the newest N directories under the adapter runtime auto_climb_loops directory. Negative disables pruning.",
    )
    parser.add_argument(
        "--keep-live-training-captures",
        type=int,
        default=-1,
        help="Keep only the newest N directories under fixtures/captured/live_training_runs. Negative disables pruning.",
    )
    parser.add_argument(
        "--include-validation-sandboxes",
        action="store_true",
        help="Also delete small one-off validation sandboxes such as repair_queue_validation*.",
    )
    return parser.parse_args()


def _ensure_within_workspace(path: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(WORKSPACE_ROOT)
    except ValueError as exc:
        raise RuntimeError(f"Refusing to touch path outside workspace: {resolved}") from exc
    return resolved


def _path_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
    return total


def _iter_matches(root: Path, pattern: str, *, reason: str, category: str) -> list[CleanupItem]:
    items: list[CleanupItem] = []
    if not root.exists():
        return items
    for path in root.glob(pattern):
        items.append(CleanupItem(_ensure_within_workspace(path), reason, category))
    return items


def _iter_stale_directories(
    root: Path,
    *,
    keep: int,
    name_prefix: str,
    reason: str,
    category: str,
) -> list[CleanupItem]:
    if keep < 0 or not root.exists():
        return []
    candidates = [path for path in root.iterdir() if path.is_dir() and path.name.startswith(name_prefix)]
    candidates.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
    stale = candidates[keep:] if keep > 0 else candidates
    return [CleanupItem(_ensure_within_workspace(path), reason, category) for path in stale]


def _iter_zero_byte_files(root: Path, pattern: str, *, reason: str, category: str) -> list[CleanupItem]:
    items: list[CleanupItem] = []
    if not root.exists():
        return items
    for path in root.glob(pattern):
        if path.is_file() and path.stat().st_size == 0:
            items.append(CleanupItem(_ensure_within_workspace(path), reason, category))
    return items


def _add_direct_item(items: list[CleanupItem], path: Path, *, reason: str, category: str) -> None:
    if path.exists():
        items.append(CleanupItem(_ensure_within_workspace(path), reason, category))


def _iter_runtime_root_matches(pattern: str, *, reason: str, category: str) -> list[CleanupItem]:
    items: list[CleanupItem] = []
    if not RUNTIME_DIR.exists():
        return items
    for path in RUNTIME_DIR.rglob(pattern):
        items.append(CleanupItem(_ensure_within_workspace(path), reason, category))
    return items


def collect_profile_items(profile: str) -> list[CleanupItem]:
    normalized = str(profile or "none").strip().lower()
    if normalized == "none":
        return []

    items: list[CleanupItem] = []

    if normalized in {"slim-train", "runtime-only"}:
        for path, reason in (
            (LIVE_TRAINING_RUNS_DIR, "bulky per-run training history can be regenerated from future runs"),
            (AUTO_CLIMB_LOOPS_DIR, "bulky auto-climb loop history can be regenerated from future runs"),
            (LIVE_COACH_SESSIONS_DIR, "live coach session captures are raw traces, not runtime requirements"),
            (TRANSITION_SESSIONS_DIR, "transition session artifacts are intermediate training traces"),
            (LIVE_TRAINING_CAPTURES_DIR, "captured live-training screenshots/states are bulky raw training input"),
            (LIVE_COACH_CAPTURES_DIR, "live coach captures are bulky raw training input"),
            (GUIDED_TRAINING_PACKS_DIR, "guided training pack manifests and merged queues are disposable once reviewed"),
            (RUNTIME_DIR / "captures", "runtime capture scratch directory is not needed after training/export"),
        ):
            _add_direct_item(items, path, reason=reason, category="profile_slim_train")

        for pattern, reason in (
            ("combat_rl_samples.jsonl", "regenerated RL training dataset"),
            ("combat_teacher_labels.jsonl", "regenerated generic teacher-label export"),
            ("combat_transition_dataset.jsonl", "regenerated transition dataset export"),
            ("*candidate*.json", "candidate policy snapshot can be regenerated from refresh training"),
            ("*candidate*.jsonl", "candidate dataset artifact can be regenerated from refresh training"),
            ("*eval_report*.json", "evaluation report artifact can be regenerated"),
            ("*assets_report*.json", "asset audit report artifact can be regenerated"),
            ("*assets_report*.md", "asset audit report artifact can be regenerated"),
            ("*repair_progress_report*.json", "repair-progress report artifact can be regenerated"),
            ("*repair_progress_report*.md", "repair-progress report artifact can be regenerated"),
            ("*repair_benchmarks_report*.json", "repair benchmark report artifact can be regenerated"),
            ("*repair_benchmarks_report*.md", "repair benchmark report artifact can be regenerated"),
            ("combat_*_policy_backup*.json", "old runtime policy backup snapshot"),
        ):
            items.extend(_iter_runtime_root_matches(pattern, reason=reason, category="profile_slim_train"))

    if normalized == "runtime-only":
        for path, reason in (
            (COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS, "reviewed disagreement labels are only needed for future training"),
            (COMBAT_ENCOUNTER_TRAINING_LABELS, "reviewed encounter training labels are only needed for future training"),
            (COMBAT_ENCOUNTER_LABELS, "reviewed encounter export is only needed for future training"),
            (COMBAT_TEACHER_TRAINING_LABELS, "gated generic teacher labels are only needed for future training"),
            (HIGH_DISAGREEMENT_QUEUE_DIR, "pending disagreement review queue is not needed for runtime-only operation"),
            (LIVE_CAPTURE_ENCOUNTER_QUEUE_DIR, "pending encounter review queue is not needed for runtime-only operation"),
            (LIVE_COACH_LABEL_QUEUE_DIR, "live coach review queue is not needed for runtime-only operation"),
            (ENCOUNTER_REVIEW_QUEUE_DIR, "encounter review queue is not needed for runtime-only operation"),
            (ENCOUNTER_TEACHER_REVIEW_QUEUE_DIR, "teacher review queue is not needed for runtime-only operation"),
            (PARITY_CASE_DIR, "parity analysis fixtures are not needed for runtime-only operation"),
            (PARITY_REPORT_DIR, "parity reports are not needed for runtime-only operation"),
            (TRUE_RL_BRIDGE_REPORT_DIR, "bridge reports are not needed for runtime-only operation"),
            (TEACHER_REPAIR_QUEUE_DIR, "teacher repair queue is not needed for runtime-only operation"),
        ):
            _add_direct_item(items, path, reason=reason, category="profile_runtime_only")

    return items


def collect_cleanup_items(args: argparse.Namespace) -> list[CleanupItem]:
    items: list[CleanupItem] = []

    items.extend(collect_profile_items(str(args.profile or "none")))

    for root in (RUNTIME_DIR, FIXTURES_DIR):
        items.extend(
            _iter_matches(
                root,
                "tmp_*",
                reason="temporary artifact",
                category="safe_temp",
            )
        )
    items.extend(
        _iter_matches(
            RUNTIME_DIR,
            "_tmp_*",
            reason="temporary artifact with underscore-prefixed staging name",
            category="safe_temp",
        )
    )

    for root in (ADAPTER_DIR, ADAPTER_DIR / "scripts", ADAPTER_DIR / "skills", RUNTIME_DIR):
        items.extend(
            _iter_matches(
                root,
                "__pycache__",
                reason="python bytecode cache",
                category="cache",
            )
        )

    if args.remove_empty_session_files:
        for root in (LIVE_COACH_SESSIONS_DIR, TRANSITION_SESSIONS_DIR):
            items.extend(
                _iter_matches(
                    root,
                    "*.tmp",
                    reason="leftover partial session artifact",
                    category="session_temp",
                )
            )
            items.extend(
                _iter_zero_byte_files(
                    root,
                    "*.json",
                    reason="zero-byte session placeholder",
                    category="session_temp",
                )
            )

    items.extend(
        _iter_stale_directories(
            LIVE_TRAINING_RUNS_DIR,
            keep=int(args.keep_live_training_runs),
            name_prefix="run_",
            reason="older regenerated live training run history",
            category="stale_live_training_run",
        )
    )
    items.extend(
        _iter_stale_directories(
            AUTO_CLIMB_LOOPS_DIR,
            keep=int(args.keep_auto_climb_loops),
            name_prefix="auto_loop_",
            reason="older regenerated auto-climb loop history",
            category="stale_auto_loop",
        )
    )
    items.extend(
        _iter_stale_directories(
            LIVE_TRAINING_CAPTURES_DIR,
            keep=int(args.keep_live_training_captures),
            name_prefix="run_",
            reason="older regenerated live-training capture corpus",
            category="stale_live_training_capture",
        )
    )

    direct_files = [
        (RUNTIME_DIR / "captured_audit_tmp.jsonl", "temporary captured-fixture audit dump", "safe_temp"),
        (RUNTIME_DIR / "combat_live_capture_encounter_labels_debug.jsonl", "debug duplicate of encounter labels", "safe_temp"),
    ]
    if args.include_generated_intermediate:
        direct_files.extend(
            [
                (RUNTIME_DIR / "combat_rl_samples.check.jsonl", "generated dataset check artifact", "generated_intermediate"),
            ]
        )
        for pattern in ("*.check.json", "*.check.jsonl", "*.tmp.json", "*_tmp.json", "*_tmp.jsonl"):
            items.extend(
                _iter_matches(
                    RUNTIME_DIR,
                    pattern,
                    reason="generated check/tmp artifact",
                    category="generated_intermediate",
                )
            )

    if args.include_legacy_queues:
        direct_files.extend(
            [
                (RUNTIME_DIR / "live_capture_encounter_queue", "legacy queue directory not referenced by current pipeline", "legacy_queue"),
                (RUNTIME_DIR / "combat_live_capture_encounter_queue_guardian", "old guardian-specific queue snapshot outside the main queue path", "legacy_queue"),
            ]
        )

    if args.include_validation_sandboxes:
        direct_files.extend(
            [
                (RUNTIME_DIR / "repair_queue_validation", "one-off repair queue validation sandbox", "validation_sandbox"),
                (RUNTIME_DIR / "repair_queue_validation_v2", "second-pass repair queue validation sandbox", "validation_sandbox"),
            ]
        )

    for path, reason, category in direct_files:
        if path.exists():
            items.append(CleanupItem(_ensure_within_workspace(path), reason, category))

    deduped: dict[str, CleanupItem] = {}
    for item in items:
        deduped[str(item.path)] = item
    return sorted(deduped.values(), key=lambda item: str(item.path))


def delete_item(item: CleanupItem) -> None:
    path = item.path
    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()


def format_bytes(size: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    value = float(size)
    unit_index = 0
    while value >= 1024.0 and unit_index < len(units) - 1:
        value /= 1024.0
        unit_index += 1
    return f"{value:.2f} {units[unit_index]}"


def main() -> int:
    args = parse_args()
    items = collect_cleanup_items(args)

    total_bytes = sum(_path_size(item.path) for item in items)
    mode_label = "APPLY" if args.apply else "DRY-RUN"
    print(f"STS2 cleanup mode: {mode_label}")
    print(f"Workspace root: {WORKSPACE_ROOT}")
    print(f"Cleanup profile: {args.profile}")
    print(f"Matched artifacts: {len(items)}")
    print(f"Estimated bytes: {total_bytes} ({format_bytes(total_bytes)})")

    current_category = ""
    for item in items:
        if item.category != current_category:
            current_category = item.category
            print(f"\n[{current_category}]")
        print(f"- {item.path} :: {item.reason}")

    if not args.apply:
        print("\nDry-run only. Re-run with --apply to delete these artifacts.")
        return 0

    removed = 0
    removed_bytes = 0
    for item in items:
        path = item.path
        size = _path_size(path)
        delete_item(item)
        removed += 1
        removed_bytes += size

    print(f"\nRemoved artifacts: {removed}")
    print(f"Freed bytes: {removed_bytes} ({format_bytes(removed_bytes)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
