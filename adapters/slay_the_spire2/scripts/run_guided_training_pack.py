from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS, GUIDED_TRAINING_PACK_DIR

DEFAULT_PACK_ROOT = GUIDED_TRAINING_PACK_DIR
DEFAULT_LATEST_PACK = DEFAULT_PACK_ROOT / "latest_pack.json"
DEFAULT_REVIEWED_LABEL_OUTPUT = COMBAT_HIGH_DISAGREEMENT_REVIEWED_LABELS

AUTOCLIMB_LOOP_SCRIPT = SCRIPTS_DIR / "run_endless_rl_autoclimb_loop.py"
LABEL_QUEUE_SCRIPT = SCRIPTS_DIR / "label_live_coach_queue.py"
EXPORT_REVIEWED_LABELS_SCRIPT = SCRIPTS_DIR / "export_live_capture_encounter_labels.py"
REFRESH_PIPELINE_SCRIPT = SCRIPTS_DIR / "refresh_combat_rl_pipeline.py"

APPROVED_STATUSES = {"approved", "labeled", "done", "confirmed", "ready"}
REJECTED_STATUSES = {"rejected", "skip", "skipped", "ignore", "ignored"}


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def quote_command(command: list[str]) -> str:
    return subprocess.list2cmdline([str(item) for item in command])


def ensure_directory(path: Path, *, dry_run: bool) -> None:
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def save_json(path: Path, payload: Any, *, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def save_text(path: Path, text: str, *, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def normalized_manual_status(item: dict[str, Any]) -> str:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    return str(manual_label.get("status", "") or "").strip().lower()


def item_needs_review(item: dict[str, Any]) -> bool:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    status = normalized_manual_status(item)
    if status in APPROVED_STATUSES or status in REJECTED_STATUSES:
        return False
    if manual_label.get("use_for_training") is False:
        return False
    return True


def approved_item_count(queue_items: list[dict[str, Any]]) -> int:
    count = 0
    for item in queue_items:
        if normalized_manual_status(item) in APPROVED_STATUSES:
            count += 1
    return count


def transition_row_key(row: dict[str, Any]) -> str:
    transition_id = str(row.get("transition_id", "") or "").strip()
    if transition_id:
        return transition_id
    state_identity = row.get("state_identity", {}) if isinstance(row.get("state_identity"), dict) else {}
    previous_identity = state_identity.get("previous", {}) if isinstance(state_identity.get("previous"), dict) else {}
    scene_key = str(previous_identity.get("scene_key", "") or "").strip()
    action_name = str(row.get("action_name", "") or row.get("action", "") or "").strip()
    turn = str(previous_identity.get("turn", row.get("turn", "")) or "").strip()
    return f"{scene_key}::{turn}::{action_name}"


def queue_item_key(item: dict[str, Any]) -> str:
    for field in ("queue_id", "transition_id", "scene_key"):
        value = str(item.get(field, "") or "").strip()
        if value:
            return value
    category = str(item.get("category", "") or "").strip()
    encounter_signature = str(item.get("encounter_signature", "") or "").strip()
    turn = str(item.get("turn", "") or "").strip()
    return f"{category}::{encounter_signature}::{turn}"


def queue_item_priority(item: dict[str, Any]) -> float:
    raw_value = item.get("priority_score", item.get("priority", 0.0))
    if isinstance(raw_value, (int, float)):
        return float(raw_value)
    try:
        return float(raw_value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def run_command(command: list[str], *, title: str, dry_run: bool) -> int:
    print("")
    print(f"== {title} ==")
    print("Command:", quote_command(command), flush=True)
    if dry_run:
        return 0
    process = subprocess.run(command)
    return int(process.returncode or 0)


def resolve_manifest_path(explicit_path: str) -> Path:
    if str(explicit_path or "").strip():
        return Path(explicit_path).resolve()
    return DEFAULT_LATEST_PACK.resolve()


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Pack manifest not found: {path}")
    payload = load_json(path)
    if not isinstance(payload, dict):
        raise ValueError(f"Pack manifest must be a JSON object: {path}")
    return payload


def build_collect_command(args: argparse.Namespace, *, pack_dir: Path) -> tuple[list[str], Path, Path]:
    loop_root = pack_dir / "auto_climb_loops"
    loop_name = "guided_collect"
    loop_dir = loop_root / loop_name
    loop_summary_path = loop_dir / "loop_summary.json"
    command = [
        sys.executable,
        str(AUTOCLIMB_LOOP_SCRIPT),
        "--loop-root",
        str(loop_root),
        "--loop-name",
        loop_name,
        "--iterations",
        str(int(args.runs)),
        "--train-every",
        "0",
        "--sleep-between-runs",
        str(float(args.sleep_between_runs)),
        "--max-consecutive-failures",
        str(int(args.max_consecutive_failures)),
        "--combat-mode",
        args.combat_mode,
        "--policy-kind",
        args.policy_kind,
    ]
    if str(args.combat_policy or "").strip():
        command.extend(["--combat-policy", str(Path(args.combat_policy).resolve())])
    if int(args.autoplayer_max_steps) > 0:
        command.extend(["--autoplayer-max-steps", str(int(args.autoplayer_max_steps))])
    if args.autoplayer_ignore_unsupported:
        command.append("--autoplayer-ignore-unsupported")
    if args.capture_all_scenes:
        command.append("--capture-all-scenes")
    for raw_arg in list(args.loop_arg or []):
        text = str(raw_arg or "").strip()
        if text:
            command.append(text)
    return command, loop_dir, loop_summary_path


def discover_run_summary_paths(loop_dir: Path, loop_summary_path: Path) -> list[Path]:
    collected: list[Path] = []
    seen: set[str] = set()

    if loop_summary_path.is_file():
        payload = load_json(loop_summary_path)
        if isinstance(payload, dict):
            for entry in list(payload.get("runs", []) or []):
                if not isinstance(entry, dict):
                    continue
                summary_block = entry.get("summary", {}) if isinstance(entry.get("summary"), dict) else {}
                summary_path_text = str(summary_block.get("summary_path", "") or "").strip()
                if not summary_path_text:
                    continue
                candidate = Path(summary_path_text).resolve()
                normalized = str(candidate).lower()
                if normalized in seen or not candidate.is_file():
                    continue
                seen.add(normalized)
                collected.append(candidate)

    live_runs_root = loop_dir / "live_training_runs"
    if live_runs_root.is_dir():
        for candidate in sorted(live_runs_root.glob("*/run_summary.json")):
            resolved = candidate.resolve()
            normalized = str(resolved).lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            collected.append(resolved)

    return collected


def merge_transition_datasets(
    run_summary_payloads: list[dict[str, Any]],
    *,
    output_path: Path,
    dry_run: bool,
) -> dict[str, Any]:
    seen_keys: set[str] = set()
    rows_written = 0
    source_paths: list[str] = []
    output_lines: list[str] = []

    for payload in run_summary_payloads:
        transition_output = str(payload.get("transition_output", "") or "").strip()
        if not transition_output:
            continue
        source_path = Path(transition_output).resolve()
        if not source_path.is_file():
            continue
        source_paths.append(str(source_path))
        for row in load_jsonl(source_path):
            row_key = transition_row_key(row)
            if row_key in seen_keys:
                continue
            seen_keys.add(row_key)
            output_lines.append(json.dumps(row, ensure_ascii=False))
            rows_written += 1

    if not dry_run:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as handle:
            for line in output_lines:
                handle.write(line)
                handle.write("\n")

    return {
        "output_path": str(output_path),
        "rows_written": rows_written,
        "source_paths": source_paths,
        "source_count": len(source_paths),
    }


def merge_review_queues(
    run_summary_payloads: list[dict[str, Any]],
    *,
    output_path: Path,
    max_items: int,
    per_encounter_limit: int,
    dry_run: bool,
) -> dict[str, Any]:
    best_items: dict[str, dict[str, Any]] = {}
    source_paths: list[str] = []
    source_item_count = 0

    for payload in run_summary_payloads:
        run_dir_text = str(payload.get("run_dir", "") or "").strip()
        artifact_queue = Path(run_dir_text).resolve() / "artifacts" / "combat_high_disagreement_latest_queue.json" if run_dir_text else None
        queue_file_text = ""
        high_disagreement_summary = payload.get("high_disagreement_summary", {})
        if isinstance(high_disagreement_summary, dict):
            queue_file_text = str(high_disagreement_summary.get("queue_file", "") or "").strip()
        queue_path: Path | None = None
        if artifact_queue is not None and artifact_queue.is_file():
            queue_path = artifact_queue.resolve()
        elif queue_file_text:
            candidate = Path(queue_file_text).resolve()
            if candidate.is_file():
                queue_path = candidate
        if queue_path is None:
            continue

        source_paths.append(str(queue_path))
        payload_items = load_json(queue_path)
        queue_items = payload_items.get("items", []) if isinstance(payload_items, dict) else payload_items
        if not isinstance(queue_items, list):
            continue

        for raw_item in queue_items:
            if not isinstance(raw_item, dict):
                continue
            source_item_count += 1
            if not item_needs_review(raw_item):
                continue
            item = dict(raw_item)
            item_key = queue_item_key(item)
            existing = best_items.get(item_key)
            if existing is None or queue_item_priority(item) > queue_item_priority(existing):
                best_items[item_key] = item

    ranked_items = sorted(
        best_items.values(),
        key=lambda item: (
            -queue_item_priority(item),
            str(item.get("category", "") or ""),
            str(item.get("queue_id", item.get("scene_key", "")) or ""),
        ),
    )

    kept_items: list[dict[str, Any]] = []
    encounter_counts: Counter[str] = Counter()
    for item in ranked_items:
        encounter_signature = str(item.get("encounter_signature", "") or "unknown_encounter").strip() or "unknown_encounter"
        if per_encounter_limit > 0 and encounter_counts[encounter_signature] >= per_encounter_limit:
            continue
        kept_items.append(item)
        encounter_counts[encounter_signature] += 1
        if max_items > 0 and len(kept_items) >= max_items:
            break

    category_counts: Counter[str] = Counter()
    for item in kept_items:
        category_counts[str(item.get("category", "unknown"))] += 1

    payload = {
        "summary": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "source_queue_count": len(source_paths),
            "source_item_count": source_item_count,
            "item_count": len(kept_items),
            "pending_item_count": len(kept_items),
            "written_category_counts": dict(category_counts),
            "per_encounter_limit": int(per_encounter_limit),
            "max_items": int(max_items),
            "source_queue_files": source_paths,
        },
        "items": kept_items,
    }
    save_json(output_path, payload, dry_run=dry_run)
    return {
        "output_path": str(output_path),
        "item_count": len(kept_items),
        "category_counts": dict(category_counts),
        "source_queue_count": len(source_paths),
        "source_item_count": source_item_count,
    }


def build_review_command_from_queue(queue_path: Path, *, reviewer: str = "") -> list[str]:
    command = [
        sys.executable,
        str(LABEL_QUEUE_SCRIPT),
        "--queue-file",
        str(queue_path),
    ]
    if reviewer.strip():
        command.extend(["--reviewer", reviewer.strip()])
    return command


def build_export_reviewed_labels_command(queue_path: Path, transition_dataset: Path, output_path: Path) -> list[str]:
    return [
        sys.executable,
        str(EXPORT_REVIEWED_LABELS_SCRIPT),
        "--queue-file",
        str(queue_path),
        "--output",
        str(output_path),
        "--transition-dataset",
        str(transition_dataset),
    ]


def build_refresh_command(args: argparse.Namespace) -> list[str]:
    command = [
        sys.executable,
        str(REFRESH_PIPELINE_SCRIPT),
        "--dataset-profile",
        "hybrid",
        "--policy-kind",
        args.policy_kind,
    ]
    if args.promote_policy:
        command.append("--promote-policy")
    for encounter in list(args.focus_encounter or []):
        text = str(encounter or "").strip()
        if text:
            command.extend(["--focus-encounter", text])
    for raw_arg in list(args.refresh_arg or []):
        text = str(raw_arg or "").strip()
        if text:
            command.append(text)
    return command


def write_pack_launcher(path: Path, command: list[str], *, dry_run: bool) -> None:
    lines = [
        "@echo off",
        "setlocal",
        quote_command(command + ["%*"]),
        "endlocal",
        "",
    ]
    save_text(path, "\n".join(lines), dry_run=dry_run)


def print_pack_summary(manifest: dict[str, Any]) -> None:
    print("")
    print("Pack ready.")
    print(f"pack_name={manifest.get('pack_name', '')}")
    print(f"pack_dir={manifest.get('pack_dir', '')}")
    print(f"loop_dir={manifest.get('loop_dir', '')}")
    print(f"run_count={manifest.get('run_count', 0)}")
    print(f"merged_transition_dataset={manifest.get('merged_transition_dataset', '')}")
    print(f"merged_transition_rows={manifest.get('merged_transition_rows', 0)}")
    print(f"merged_queue_path={manifest.get('merged_queue_path', '')}")
    print(f"merged_queue_items={manifest.get('merged_queue_items', 0)}")
    print(f"merged_queue_categories={manifest.get('merged_queue_categories', {})}")
    print(f"review_pack_cmd={manifest.get('review_pack_cmd', '')}")
    print(f"iterate_pack_cmd={manifest.get('iterate_pack_cmd', '')}")
    print(f"latest_manifest={DEFAULT_LATEST_PACK.resolve()}")


def handle_collect(args: argparse.Namespace) -> int:
    pack_name = str(args.pack_name or "").strip() or f"guided_pack_{timestamp_slug()}"
    pack_dir = Path(args.pack_root).resolve() / pack_name
    merged_dir = pack_dir / "merged"
    commands_dir = pack_dir / "commands"
    manifest_path = pack_dir / "pack_manifest.json"
    next_steps_path = pack_dir / "NEXT_STEPS.txt"
    review_cmd_path = commands_dir / "review_pack.cmd"
    iterate_cmd_path = commands_dir / "iterate_pack.cmd"

    for path in (pack_dir, merged_dir, commands_dir):
        ensure_directory(path, dry_run=bool(args.dry_run))

    collect_command, loop_dir, loop_summary_path = build_collect_command(args, pack_dir=pack_dir)
    collect_return_code = run_command(collect_command, title="Collect High-Value Runs", dry_run=bool(args.dry_run))
    if args.dry_run:
        print("")
        print("Dry run finished. No files were created.")
        print(f"planned_pack_dir={pack_dir}")
        print(f"planned_loop_summary={loop_summary_path}")
        return int(collect_return_code)

    run_summary_paths = discover_run_summary_paths(loop_dir, loop_summary_path)
    run_summary_payloads = [load_json(path) for path in run_summary_paths if path.is_file()]

    merged_transition_path = merged_dir / "combined_transition_dataset.jsonl"
    merged_queue_path = merged_dir / "combined_high_disagreement_queue.json"

    transition_summary = merge_transition_datasets(
        run_summary_payloads,
        output_path=merged_transition_path,
        dry_run=False,
    )
    queue_summary = merge_review_queues(
        run_summary_payloads,
        output_path=merged_queue_path,
        max_items=int(args.merged_max_items),
        per_encounter_limit=int(args.merged_per_encounter_limit),
        dry_run=False,
    )

    review_command = build_review_command_from_queue(merged_queue_path)
    iterate_command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "iterate",
        "--pack-manifest",
        str(manifest_path),
        "--promote-policy",
    ]

    write_pack_launcher(review_cmd_path, review_command, dry_run=False)
    write_pack_launcher(iterate_cmd_path, iterate_command, dry_run=False)

    manifest: dict[str, Any] = {
        "pack_name": pack_name,
        "pack_dir": str(pack_dir),
        "manifest_path": str(manifest_path),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "collect_command": quote_command(collect_command),
        "collect_return_code": int(collect_return_code),
        "loop_dir": str(loop_dir),
        "loop_summary": str(loop_summary_path),
        "run_count_requested": int(args.runs),
        "run_count": len(run_summary_payloads),
        "run_summary_paths": [str(path) for path in run_summary_paths],
        "combat_mode": args.combat_mode,
        "policy_kind": args.policy_kind,
        "combat_policy": str(args.combat_policy or ""),
        "merged_transition_dataset": str(merged_transition_path),
        "merged_transition_rows": int(transition_summary.get("rows_written", 0)),
        "merged_queue_path": str(merged_queue_path),
        "merged_queue_items": int(queue_summary.get("item_count", 0)),
        "merged_queue_categories": dict(queue_summary.get("category_counts", {})),
        "review_pack_cmd": str(review_cmd_path),
        "iterate_pack_cmd": str(iterate_cmd_path),
        "review_command": quote_command(review_command),
        "iterate_command": quote_command(iterate_command),
    }
    save_json(manifest_path, manifest, dry_run=False)
    save_json(DEFAULT_LATEST_PACK.resolve(), manifest, dry_run=False)

    next_steps = [
        "GUIDED TRAINING PACK",
        "",
        f"Pack name: {pack_name}",
        f"Pack dir: {pack_dir}",
        f"Runs collected: {len(run_summary_payloads)}",
        f"Review queue: {merged_queue_path}",
        f"Pending review items: {queue_summary.get('item_count', 0)}",
        "",
        "Step 1: review the merged queue",
        f"  {quote_command(review_command)}",
        f"  or double-click: {review_cmd_path}",
        "",
        "Step 2: after review, run iterate",
        f"  {quote_command(iterate_command)}",
        f"  or double-click: {iterate_cmd_path}",
        "",
        "This pack is also stored as the latest pack manifest:",
        f"  {DEFAULT_LATEST_PACK.resolve()}",
    ]
    save_text(next_steps_path, "\n".join(next_steps) + "\n", dry_run=False)

    print_pack_summary(manifest)
    if int(queue_summary.get("item_count", 0)) > 0:
        print("")
        print("NEEDS USER REVIEW NOW")
        print(f"review_queue={merged_queue_path}")
        print(f"review_items={queue_summary.get('item_count', 0)}")
        print(f"review_command={quote_command(review_command)}")
        print(f"review_pack_cmd={review_cmd_path}")
    else:
        print("")
        print("No pending high-disagreement items were produced in this pack.")
        print(f"You can iterate directly with: {quote_command(iterate_command)}")

    return int(collect_return_code)


def main() -> int:
    args = parse_args()
    if args.command == "collect":
        return handle_collect(args)
    if args.command == "review":
        return handle_review(args)
    if args.command == "iterate":
        return handle_iterate(args)
    if args.command == "status":
        return handle_status(args)
    raise ValueError(f"Unsupported command: {args.command}")


def handle_review(args: argparse.Namespace) -> int:
    manifest_path = resolve_manifest_path(args.pack_manifest)
    manifest = load_manifest(manifest_path)
    queue_path = Path(str(manifest.get("merged_queue_path", "") or "")).resolve()
    if not queue_path.is_file():
        raise FileNotFoundError(f"Merged queue file not found: {queue_path}")

    queue_payload = load_json(queue_path)
    queue_items = queue_payload.get("items", []) if isinstance(queue_payload, dict) else queue_payload
    pending_items = [item for item in queue_items if isinstance(item, dict) and item_needs_review(item)]
    if not pending_items:
        print("No pending review items remain in this pack queue.")
        print(f"queue_file={queue_path}")
        return 0

    command = build_review_command_from_queue(queue_path, reviewer=str(args.reviewer or ""))
    if int(args.start) > 1:
        command.extend(["--start", str(int(args.start))])
    if int(args.limit) > 0:
        command.extend(["--limit", str(int(args.limit))])
    if args.all_items:
        command.append("--all-items")

    return run_command(command, title="Review High-Disagreement Queue", dry_run=bool(args.dry_run))


def handle_iterate(args: argparse.Namespace) -> int:
    manifest_path = resolve_manifest_path(args.pack_manifest)
    manifest = load_manifest(manifest_path)
    queue_path = Path(str(manifest.get("merged_queue_path", "") or "")).resolve()
    transition_dataset = Path(str(manifest.get("merged_transition_dataset", "") or "")).resolve()
    reviewed_label_output = Path(args.reviewed_label_output).resolve()

    if not queue_path.is_file():
        raise FileNotFoundError(f"Merged queue file not found: {queue_path}")
    if not transition_dataset.is_file():
        raise FileNotFoundError(f"Merged transition dataset not found: {transition_dataset}")

    queue_payload = load_json(queue_path)
    queue_items = queue_payload.get("items", []) if isinstance(queue_payload, dict) else queue_payload
    pending_count = len([item for item in queue_items if isinstance(item, dict) and item_needs_review(item)])
    approved_count = approved_item_count([item for item in queue_items if isinstance(item, dict)])

    print("")
    print("Pack iterate status")
    print(f"queue_file={queue_path}")
    print(f"pending_review_items={pending_count}")
    print(f"approved_review_items={approved_count}")
    print(f"transition_dataset={transition_dataset}")

    export_command = build_export_reviewed_labels_command(queue_path, transition_dataset, reviewed_label_output)
    export_return_code = run_command(export_command, title="Export Reviewed High-Disagreement Labels", dry_run=bool(args.dry_run))
    if export_return_code != 0:
        return int(export_return_code)

    refresh_command = build_refresh_command(args)
    refresh_return_code = run_command(refresh_command, title="Refresh Combat RL Pipeline", dry_run=bool(args.dry_run))
    if args.dry_run:
        return int(refresh_return_code)

    manifest["updated_at"] = datetime.now().isoformat(timespec="seconds")
    manifest["last_iterate"] = {
        "reviewed_label_output": str(reviewed_label_output),
        "export_command": quote_command(export_command),
        "refresh_command": quote_command(refresh_command),
        "pending_review_items_at_iterate": pending_count,
        "approved_review_items_at_iterate": approved_count,
        "export_return_code": int(export_return_code),
        "refresh_return_code": int(refresh_return_code),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    save_json(manifest_path, manifest, dry_run=False)
    save_json(DEFAULT_LATEST_PACK.resolve(), manifest, dry_run=False)
    return int(refresh_return_code)


def handle_status(args: argparse.Namespace) -> int:
    manifest_path = resolve_manifest_path(args.pack_manifest)
    manifest = load_manifest(manifest_path)
    print_pack_summary(manifest)
    if manifest.get("last_iterate"):
        print(f"last_iterate={manifest.get('last_iterate')}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Bundle the STS2 combat RL workflow into guided packs: collect several autoplay runs, "
            "review only high-value disagreements, then export and refresh training in one step."
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    collect = subparsers.add_parser("collect", help="Run several autoplay runs, then merge high-disagreement review items into one pack.")
    collect.add_argument("--pack-root", default=str(DEFAULT_PACK_ROOT), help="Directory used to store guided training packs.")
    collect.add_argument("--pack-name", default="", help="Optional fixed pack name. Defaults to guided_pack_YYYYMMDD_HHMMSS.")
    collect.add_argument("--runs", type=int, default=6, help="How many autoplay runs to collect before stopping for review.")
    collect.add_argument("--sleep-between-runs", type=float, default=2.0, help="Seconds to wait between collected runs.")
    collect.add_argument("--max-consecutive-failures", type=int, default=3, help="Stop collecting after this many failed runs in a row.")
    collect.add_argument("--combat-mode", choices=("local", "rl", "teacher", "hybrid"), default="hybrid", help="Combat planner mode forwarded to the live autoplay loop.")
    collect.add_argument("--policy-kind", choices=("linear", "mlp"), default="linear", help="Policy family forwarded into the collect loop and later iterate defaults.")
    collect.add_argument("--combat-policy", default="", help="Optional explicit combat policy path forwarded into the collect loop.")
    collect.add_argument("--autoplayer-max-steps", type=int, default=0, help="Optional autoplay hard action cap per run. 0 means unlimited.")
    collect.add_argument("--autoplayer-ignore-unsupported", action="store_true", help="Keep polling instead of stopping immediately on unsupported screens.")
    collect.add_argument("--capture-all-scenes", action="store_true", help="Capture all actionable scenes instead of combat-only scenes.")
    collect.add_argument("--merged-max-items", type=int, default=80, help="Maximum number of pending high-disagreement items kept in the merged pack queue.")
    collect.add_argument("--merged-per-encounter-limit", type=int, default=12, help="Maximum number of merged queue items kept per encounter signature.")
    collect.add_argument("--loop-arg", action="append", default=[], help="Raw extra argument forwarded to run_endless_rl_autoclimb_loop.py. Can be repeated.")
    collect.add_argument("--dry-run", action="store_true", help="Print the collect command without executing it.")

    review = subparsers.add_parser("review", help="Open the latest guided pack queue in the interactive reviewer.")
    review.add_argument("--pack-manifest", default=str(DEFAULT_LATEST_PACK), help="Pack manifest JSON path. Defaults to the latest guided pack.")
    review.add_argument("--reviewer", default="", help="Optional reviewer name stored into manual labels.")
    review.add_argument("--start", type=int, default=1, help="1-based item index to start from in the pack queue.")
    review.add_argument("--limit", type=int, default=0, help="Maximum number of items to review in this pass. 0 means all pending items.")
    review.add_argument("--all-items", action="store_true", help="Show already labeled items too.")
    review.add_argument("--dry-run", action="store_true", help="Print the review command without executing it.")

    iterate = subparsers.add_parser("iterate", help="Export reviewed labels from the latest pack and refresh the combat RL pipeline.")
    iterate.add_argument("--pack-manifest", default=str(DEFAULT_LATEST_PACK), help="Pack manifest JSON path. Defaults to the latest guided pack.")
    iterate.add_argument("--reviewed-label-output", default=str(DEFAULT_REVIEWED_LABEL_OUTPUT), help="Output JSONL path for approved high-disagreement labels.")
    iterate.add_argument("--policy-kind", choices=("linear", "mlp"), default="linear", help="Policy family used by refresh_combat_rl_pipeline.py.")
    iterate.add_argument("--promote-policy", action="store_true", help="Promote the refreshed candidate policy into the runtime policy.")
    iterate.add_argument("--focus-encounter", action="append", default=[], help="Encounter profile id or encounter signature to emphasize during refresh training. Can be repeated.")
    iterate.add_argument("--refresh-arg", action="append", default=[], help="Raw extra argument forwarded to refresh_combat_rl_pipeline.py. Can be repeated.")
    iterate.add_argument("--dry-run", action="store_true", help="Print the export/refresh commands without executing them.")

    status = subparsers.add_parser("status", help="Print the latest guided pack summary.")
    status.add_argument("--pack-manifest", default=str(DEFAULT_LATEST_PACK), help="Pack manifest JSON path. Defaults to the latest guided pack.")

    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
