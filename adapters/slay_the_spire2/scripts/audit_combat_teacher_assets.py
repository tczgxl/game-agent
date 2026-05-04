from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ADAPTER_DIR / "fixtures"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import (
    COMBAT_TEACHER_ASSETS_REPORT_JSON,
    COMBAT_TEACHER_ASSETS_REPORT_MD,
    COMBAT_TEACHER_LABELS,
    COMBAT_TRANSITION_DATASET,
    TRANSITION_SESSION_DIR,
)

DEFAULT_SESSION_DIR = TRANSITION_SESSION_DIR
DEFAULT_TRANSITION_INPUT = COMBAT_TRANSITION_DATASET
DEFAULT_TEACHER_INPUT = COMBAT_TEACHER_LABELS
DEFAULT_BENCHMARK_DIR = FIXTURE_DIR / "combat_benchmarks"
DEFAULT_REPORT_JSON = COMBAT_TEACHER_ASSETS_REPORT_JSON
DEFAULT_REPORT_MD = COMBAT_TEACHER_ASSETS_REPORT_MD


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit STS2 combat transition / benchmark / teacher-label assets."
    )
    parser.add_argument(
        "--session",
        action="append",
        default=[],
        help="Optional session JSON file or directory. Can be repeated.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="When session inputs are directories, only summarize the newest matching session file.",
    )
    parser.add_argument(
        "--transition-input",
        default=str(DEFAULT_TRANSITION_INPUT),
        help="Path to combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--teacher-input",
        default=str(DEFAULT_TEACHER_INPUT),
        help="Path to combat_teacher_labels.jsonl.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing combat benchmark JSON files.",
    )
    parser.add_argument(
        "--report-json",
        default=str(DEFAULT_REPORT_JSON),
        help="Optional JSON report output path.",
    )
    parser.add_argument(
        "--report-md",
        default=str(DEFAULT_REPORT_MD),
        help="Optional Markdown report output path.",
    )
    parser.add_argument(
        "--training-ready-min-transition-rows",
        type=int,
        default=16,
        help="Minimum combat transition rows before assets are treated as training-ready.",
    )
    parser.add_argument(
        "--training-ready-min-teacher-label-rows",
        type=int,
        default=16,
        help="Minimum teacher-label rows before assets are treated as training-ready.",
    )
    parser.add_argument(
        "--training-ready-min-benchmarks",
        type=int,
        default=8,
        help="Minimum benchmark fixtures before assets are treated as training-ready.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError(f"Line {line_number} in {path} is not a JSON object.")
            rows.append(payload)
    return rows


def collect_session_files(args: argparse.Namespace) -> list[Path]:
    requested = [Path(item).resolve() for item in list(args.session or []) if str(item).strip()]
    if not requested:
        requested = [DEFAULT_SESSION_DIR.resolve()]

    files: list[Path] = []
    for path in requested:
        if path.is_file():
            files.append(path.resolve())
        elif path.is_dir():
            files.extend(sorted(item.resolve() for item in path.rglob("*.json") if item.is_file()))
    unique_files = sorted({str(path): path for path in files}.values(), key=lambda item: item.stat().st_mtime)
    if args.latest_only and unique_files:
        return [unique_files[-1]]
    return unique_files


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def top_counter(counter: Counter[str], limit: int = 10) -> dict[str, int]:
    return {key: int(count) for key, count in counter.most_common(limit)}


def summarize_sessions(files: list[Path]) -> dict[str, Any]:
    mode_counts: Counter[str] = Counter()
    screen_transition_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    inference_source_counts: Counter[str] = Counter()
    latest_updated_at = ""
    total_states_seen = 0
    total_actionable_states_seen = 0
    total_transitions = 0
    total_combat_transitions = 0

    for path in files:
        payload = load_json(path)
        if not isinstance(payload, dict):
            continue
        summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
        transitions = [item for item in list(payload.get("transitions", []) or []) if isinstance(item, dict)]
        mode_counts[str(payload.get("mode", "unknown") or "unknown")] += 1
        total_states_seen += int(summary.get("states_seen", 0) or 0)
        total_actionable_states_seen += int(summary.get("actionable_states_seen", 0) or 0)
        total_transitions += len(transitions)
        total_combat_transitions += int(summary.get("combat_transitions", 0) or 0)
        updated_at = str(payload.get("updated_at", "") or "")
        if updated_at and updated_at > latest_updated_at:
            latest_updated_at = updated_at

        for transition in transitions:
            screen_transition = str(
                ((transition.get("transition_summary") or {}).get("screen_transition", "unknown")) or "unknown"
            )
            screen_transition_counts[screen_transition] += 1
            action = transition.get("inferred_action", {}) if isinstance(transition.get("inferred_action"), dict) else {}
            action_counts[str(action.get("action_name", "unknown") or "unknown")] += 1
            inference_source_counts[str(action.get("source", "unknown") or "unknown")] += 1

    return {
        "session_files": len(files),
        "total_states_seen": total_states_seen,
        "total_actionable_states_seen": total_actionable_states_seen,
        "total_transitions": total_transitions,
        "total_combat_transitions": total_combat_transitions,
        "latest_updated_at": latest_updated_at,
        "mode_counts": dict(mode_counts.most_common()),
        "screen_transition_counts": dict(screen_transition_counts.most_common()),
        "action_counts": dict(action_counts.most_common()),
        "inference_source_counts": dict(inference_source_counts.most_common()),
    }


def summarize_transition_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    action_counts: Counter[str] = Counter()
    quality_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    encounter_counts: Counter[str] = Counter()
    inference_source_counts: Counter[str] = Counter()
    combat_rows = 0

    for row in rows:
        if str(row.get("previous_screen", "")).upper() == "COMBAT":
            combat_rows += 1
        action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
        identity = (row.get("state_identity", {}) or {}).get("previous", {})
        if not isinstance(identity, dict):
            identity = {}

        action_counts[str(action.get("action_name", "unknown") or "unknown")] += 1
        quality_counts[str(action.get("label_quality", "unknown") or "unknown")] += 1
        inference_source_counts[str(action.get("source", "unknown") or "unknown")] += 1
        for tag in list(action.get("decision_tags", []) or []):
            normalized = str(tag).strip()
            if normalized:
                tag_counts[normalized] += 1
        encounter_signature = str(identity.get("encounter_signature", "") or "").strip()
        if encounter_signature:
            encounter_counts[encounter_signature] += 1

    return {
        "rows": len(rows),
        "combat_rows": combat_rows,
        "action_counts": dict(action_counts.most_common()),
        "quality_counts": dict(quality_counts.most_common()),
        "inference_source_counts": dict(inference_source_counts.most_common()),
        "top_decision_tags": top_counter(tag_counts),
        "top_encounters": top_counter(encounter_counts),
        "unique_encounters": len(encounter_counts),
    }


def summarize_benchmarks(benchmark_dir: Path) -> dict[str, Any]:
    files = sorted(item for item in benchmark_dir.glob("*.json") if item.is_file()) if benchmark_dir.exists() else []
    tag_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    encounter_counts: Counter[str] = Counter()

    for path in files:
        payload = load_json(path)
        if not isinstance(payload, dict):
            continue
        tag_counts[str(payload.get("benchmark_tag", "unknown") or "unknown")] += 1
        expected_action = payload.get("expected_action", {}) if isinstance(payload.get("expected_action"), dict) else {}
        action_counts[str(expected_action.get("action_name", "unknown") or "unknown")] += 1
        identity = payload.get("identity", {}) if isinstance(payload.get("identity"), dict) else {}
        encounter_signature = str(identity.get("encounter_signature", "") or "").strip()
        if encounter_signature:
            encounter_counts[encounter_signature] += 1

    return {
        "benchmarks": len(files),
        "tag_counts": dict(tag_counts.most_common()),
        "expected_action_counts": dict(action_counts.most_common()),
        "top_encounters": top_counter(encounter_counts),
        "unique_encounters": len(encounter_counts),
    }


def summarize_teacher_labels(rows: list[dict[str, Any]]) -> dict[str, Any]:
    solver_counts: Counter[str] = Counter()
    method_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()
    matches_expected = 0

    for row in rows:
        metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
        teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
        expected_action = row.get("expected_action", {}) if isinstance(row.get("expected_action"), dict) else {}

        solver_counts[str(metadata.get("teacher_solver", "unknown") or "unknown")] += 1
        method_counts[str(metadata.get("teacher_method", "unknown") or "unknown")] += 1
        action_counts[str(expected_action.get("action_name", "unknown") or "unknown")] += 1
        if bool(teacher.get("matches_expected")):
            matches_expected += 1
        for tag in list(expected_action.get("decision_tags", []) or []):
            normalized = str(tag).strip()
            if normalized:
                tag_counts[normalized] += 1

    return {
        "rows": len(rows),
        "matches_expected": matches_expected,
        "match_rate": round((matches_expected / len(rows)), 4) if rows else 0.0,
        "solver_counts": dict(solver_counts.most_common()),
        "method_counts": dict(method_counts.most_common()),
        "expected_action_counts": dict(action_counts.most_common()),
        "top_decision_tags": top_counter(tag_counts),
    }


def build_training_readiness(
    *,
    transition_rows: int,
    benchmark_count: int,
    teacher_label_rows: int,
    min_transition_rows: int,
    min_benchmarks: int,
    min_teacher_label_rows: int,
) -> dict[str, Any]:
    transition_ready = transition_rows >= min_transition_rows
    benchmark_ready = benchmark_count >= min_benchmarks
    teacher_ready = teacher_label_rows >= min_teacher_label_rows
    training_ready = transition_ready and benchmark_ready and teacher_ready
    blocking_reasons: list[str] = []
    if not transition_ready:
        blocking_reasons.append(f"combat transition rows below floor ({transition_rows} < {min_transition_rows})")
    if not benchmark_ready:
        blocking_reasons.append(f"benchmark fixtures below floor ({benchmark_count} < {min_benchmarks})")
    if not teacher_ready:
        blocking_reasons.append(f"teacher-label rows below floor ({teacher_label_rows} < {min_teacher_label_rows})")
    return {
        "training_ready": training_ready,
        "transition_rows": {
            "actual": transition_rows,
            "minimum": min_transition_rows,
            "ready": transition_ready,
        },
        "benchmarks": {
            "actual": benchmark_count,
            "minimum": min_benchmarks,
            "ready": benchmark_ready,
        },
        "teacher_label_rows": {
            "actual": teacher_label_rows,
            "minimum": min_teacher_label_rows,
            "ready": teacher_ready,
        },
        "blocking_reasons": blocking_reasons,
    }


def write_report_json(path: Path, report: dict[str, Any]) -> None:
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")


def write_report_md(path: Path, report: dict[str, Any]) -> None:
    if not path:
        return
    summary = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    readiness = report.get("training_readiness", {}) if isinstance(report.get("training_readiness"), dict) else {}
    sessions = report.get("session_summary", {}) if isinstance(report.get("session_summary"), dict) else {}
    transitions = report.get("transition_summary", {}) if isinstance(report.get("transition_summary"), dict) else {}
    benchmarks = report.get("benchmark_summary", {}) if isinstance(report.get("benchmark_summary"), dict) else {}
    teacher = report.get("teacher_label_summary", {}) if isinstance(report.get("teacher_label_summary"), dict) else {}

    lines = [
        "# Combat Teacher Asset Audit",
        "",
        f"- generated_at: {summary.get('generated_at', '')}",
        f"- training_ready: {readiness.get('training_ready', False)}",
        f"- latest_only: {summary.get('latest_only', False)}",
        "",
        "## Training Readiness",
        "",
        f"- transition_rows: {((readiness.get('transition_rows') or {}).get('actual', 0))}/{((readiness.get('transition_rows') or {}).get('minimum', 0))} ready={((readiness.get('transition_rows') or {}).get('ready', False))}",
        f"- benchmarks: {((readiness.get('benchmarks') or {}).get('actual', 0))}/{((readiness.get('benchmarks') or {}).get('minimum', 0))} ready={((readiness.get('benchmarks') or {}).get('ready', False))}",
        f"- teacher_label_rows: {((readiness.get('teacher_label_rows') or {}).get('actual', 0))}/{((readiness.get('teacher_label_rows') or {}).get('minimum', 0))} ready={((readiness.get('teacher_label_rows') or {}).get('ready', False))}",
        "",
        "## Blocking Reasons",
        "",
    ]
    blocking_reasons = [str(item) for item in list(readiness.get("blocking_reasons", []) or []) if str(item).strip()]
    if blocking_reasons:
        for reason in blocking_reasons:
            lines.append(f"- {reason}")
    else:
        lines.append("- none")

    lines.extend(
        [
            "",
        "## Sessions",
        "",
        f"- session_files: {sessions.get('session_files', 0)}",
        f"- total_transitions: {sessions.get('total_transitions', 0)}",
        f"- total_combat_transitions: {sessions.get('total_combat_transitions', 0)}",
        f"- latest_updated_at: {sessions.get('latest_updated_at', '')}",
        "",
        "## Transition Dataset",
        "",
        f"- rows: {transitions.get('rows', 0)}",
        f"- combat_rows: {transitions.get('combat_rows', 0)}",
        "",
        "## Benchmarks",
        "",
        f"- benchmarks: {benchmarks.get('benchmarks', 0)}",
        f"- unique_encounters: {benchmarks.get('unique_encounters', 0)}",
        "",
        "## Teacher Labels",
        "",
        f"- rows: {teacher.get('rows', 0)}",
        f"- match_rate: {teacher.get('match_rate', 0.0)}",
        ]
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8-sig")


def main() -> int:
    args = parse_args()
    session_files = collect_session_files(args)
    transition_rows = load_jsonl(Path(args.transition_input).resolve())
    teacher_rows = load_jsonl(Path(args.teacher_input).resolve())
    benchmark_dir = Path(args.benchmark_dir).resolve()

    session_summary = summarize_sessions(session_files)
    transition_summary = summarize_transition_rows(transition_rows)
    benchmark_summary = summarize_benchmarks(benchmark_dir)
    teacher_summary = summarize_teacher_labels(teacher_rows)
    readiness = build_training_readiness(
        transition_rows=int(transition_summary.get("combat_rows", 0)),
        benchmark_count=int(benchmark_summary.get("benchmarks", 0)),
        teacher_label_rows=int(teacher_summary.get("rows", 0)),
        min_transition_rows=int(args.training_ready_min_transition_rows),
        min_benchmarks=int(args.training_ready_min_benchmarks),
        min_teacher_label_rows=int(args.training_ready_min_teacher_label_rows),
    )

    report = {
        "summary": {
            "generated_at": iso_timestamp(),
            "latest_only": bool(args.latest_only),
            "transition_input": str(Path(args.transition_input).resolve()),
            "teacher_input": str(Path(args.teacher_input).resolve()),
            "benchmark_dir": str(benchmark_dir),
        },
        "training_readiness": readiness,
        "session_summary": session_summary,
        "transition_summary": transition_summary,
        "benchmark_summary": benchmark_summary,
        "teacher_label_summary": teacher_summary,
    }

    report_json = Path(args.report_json).resolve() if str(args.report_json).strip() else None
    report_md = Path(args.report_md).resolve() if str(args.report_md).strip() else None
    if report_json is not None:
        write_report_json(report_json, report)
    if report_md is not None:
        write_report_md(report_md, report)

    print(f"Session files: {session_summary['session_files']}")
    print(f"Combat transition rows: {transition_summary['combat_rows']}")
    print(f"Benchmarks: {benchmark_summary['benchmarks']}")
    print(f"Teacher labels: {teacher_summary['rows']}")
    print(f"Training ready: {readiness['training_ready']}")
    print(
        "Thresholds: "
        f"transition={readiness['transition_rows']['actual']}/{readiness['transition_rows']['minimum']} "
        f"benchmarks={readiness['benchmarks']['actual']}/{readiness['benchmarks']['minimum']} "
        f"teacher={readiness['teacher_label_rows']['actual']}/{readiness['teacher_label_rows']['minimum']}"
    )
    blocking_reasons = [str(item) for item in list(readiness.get("blocking_reasons", []) or []) if str(item).strip()]
    if blocking_reasons:
        print("Blocking reasons:")
        for reason in blocking_reasons:
            print(f"  - {reason}")
    if report_json is not None:
        print(f"JSON report: {report_json}")
    if report_md is not None:
        print(f"Markdown report: {report_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
