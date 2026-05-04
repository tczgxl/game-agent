from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from build_combat_benchmark_pool import build_case, slugify


ADAPTER_DIR = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ADAPTER_DIR / "fixtures"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import (
    COMBAT_TEACHER_EVAL_REPORT,
    COMBAT_TEACHER_REPAIR_REPORT_JSON,
    COMBAT_TEACHER_REPAIR_REPORT_MD,
    COMBAT_TRANSITION_DATASET,
)

DEFAULT_INPUT = COMBAT_TRANSITION_DATASET
DEFAULT_EVAL_REPORT = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_OUTPUT_DIR = FIXTURE_DIR / "combat_teacher_repair_benchmarks"
DEFAULT_EXCLUDE_BENCHMARK_DIR = FIXTURE_DIR / "combat_benchmarks"
DEFAULT_REPORT_JSON = COMBAT_TEACHER_REPAIR_REPORT_JSON
DEFAULT_REPORT_MD = COMBAT_TEACHER_REPAIR_REPORT_MD
PREFERRED_TAG_ORDER = ("survive_block", "trade_hp_for_tempo", "general_play")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a focused repair benchmark set for weak combat teacher tags."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--eval-report",
        default=str(DEFAULT_EVAL_REPORT),
        help="Path to combat_teacher_eval_report.json.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for weak-tag repair benchmark fixtures.",
    )
    parser.add_argument(
        "--exclude-benchmark-dir",
        default=str(DEFAULT_EXCLUDE_BENCHMARK_DIR),
        help="Main combat benchmark directory whose existing transition ids should be excluded from repair candidates.",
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
        "--focus-tag",
        action="append",
        default=[],
        help="Explicit tag to repair. Can be repeated. Defaults to weak tags inferred from eval report.",
    )
    parser.add_argument(
        "--weak-tag-max-accuracy",
        type=float,
        default=0.74,
        help="Tags below this benchmark accuracy are treated as weak.",
    )
    parser.add_argument(
        "--weak-tag-min-cases",
        type=int,
        default=4,
        help="Tags below this benchmark case count are treated as weak.",
    )
    parser.add_argument(
        "--per-tag-limit",
        type=int,
        default=8,
        help="Maximum repair benchmarks to emit per weak tag.",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.6,
        help="Minimum inferred-action confidence required for candidate rows.",
    )
    parser.add_argument(
        "--keep-stale",
        action="store_true",
        help="Keep existing repair benchmark JSON files instead of clearing the output directory first.",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return payload


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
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


def clear_json_dir(path: Path) -> int:
    if not path.exists():
        return 0
    removed = 0
    for item in path.glob("*.json"):
        if item.is_file():
            item.unlink()
            removed += 1
    for child in sorted(path.iterdir(), reverse=True):
        if child.is_dir() and not any(child.iterdir()):
            shutil.rmtree(child)
    return removed


def iter_json_files(path: Path) -> list[Path]:
    if not path.exists():
        return []
    return sorted(item for item in path.glob("*.json") if item.is_file())


def collect_existing_transition_ids(path: Path) -> set[str]:
    transition_ids: set[str] = set()
    for item in iter_json_files(path):
        try:
            payload = load_json(item)
        except Exception:
            continue
        source = payload.get("source", {}) if isinstance(payload.get("source"), dict) else {}
        transition_id = str(source.get("transition_id", "") or "").strip()
        if transition_id:
            transition_ids.add(transition_id)
    return transition_ids


def extract_row_tags(row: dict[str, Any]) -> list[str]:
    action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
    tags = []
    for tag in list(action.get("decision_tags", []) or []):
        text = str(tag or "").strip()
        if text and text not in tags:
            tags.append(text)
    return tags


def infer_weak_tags(
    report: dict[str, Any],
    *,
    max_accuracy: float,
    min_cases: int,
) -> list[str]:
    by_tag = report.get("by_tag", {}) if isinstance(report.get("by_tag"), dict) else {}
    weak: list[str] = []
    remaining: list[str] = []
    for tag, stats in by_tag.items():
        if not isinstance(stats, dict):
            continue
        total = int(stats.get("total", 0) or 0)
        accuracy = float(stats.get("accuracy", 0.0) or 0.0)
        if total < int(min_cases) or accuracy <= float(max_accuracy):
            text = str(tag or "").strip()
            if text:
                remaining.append(text)
    for preferred in PREFERRED_TAG_ORDER:
        if preferred in remaining:
            weak.append(preferred)
    for tag in sorted(remaining):
        if tag not in weak:
            weak.append(tag)
    return weak


def build_failure_indexes(report: dict[str, Any]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    encounters_by_tag: dict[str, set[str]] = defaultdict(set)
    names_by_tag: dict[str, set[str]] = defaultdict(set)
    for item in list(report.get("failures", []) or []):
        if not isinstance(item, dict):
            continue
        tag = str(item.get("benchmark_tag", "") or "").strip()
        if not tag:
            continue
        encounter = str(item.get("encounter_signature", "") or "").strip()
        name = str(item.get("benchmark_name", "") or "").strip()
        if encounter:
            encounters_by_tag[tag].add(encounter)
        if name:
            names_by_tag[tag].add(name)
    return encounters_by_tag, names_by_tag


def row_priority(
    row: dict[str, Any],
    *,
    tag: str,
    failure_encounters: set[str],
) -> tuple[float, float, str]:
    previous_identity = ((row.get("state_identity") or {}).get("previous") or {})
    encounter_signature = str(previous_identity.get("encounter_signature", "") or "").strip()
    action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
    transition_summary = row.get("transition_summary", {}) if isinstance(row.get("transition_summary"), dict) else {}
    player_delta = transition_summary.get("player_delta", {}) if isinstance(transition_summary.get("player_delta"), dict) else {}

    match_failure_encounter = 1.0 if encounter_signature and encounter_signature in failure_encounters else 0.0
    confidence = float(action.get("confidence", 0.0) or 0.0)
    block_delta = float(player_delta.get("block_delta", 0.0) or 0.0)
    hp_delta = float(abs(player_delta.get("hp_delta", 0.0) or 0.0))
    if tag == "survive_block":
        signal = block_delta
    elif tag == "trade_hp_for_tempo":
        signal = hp_delta
    else:
        signal = 0.0
    transition_id = str(row.get("transition_id", "") or "")
    return (match_failure_encounter, signal + confidence, transition_id)


def write_report_json(path: Path, report: dict[str, Any]) -> None:
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")


def write_report_md(path: Path, report: dict[str, Any]) -> None:
    if not path:
        return
    summary = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    weak_tags = [str(tag) for tag in list(summary.get("weak_tags", []) or []) if str(tag).strip()]
    counts = report.get("counts", {}) if isinstance(report.get("counts"), dict) else {}
    lines = [
        "# Combat Teacher Repair Benchmarks",
        "",
        f"- transition_rows_scanned: {summary.get('transition_rows_scanned', 0)}",
        f"- weak_tags: {', '.join(weak_tags) if weak_tags else '(none)'}",
        f"- removed_stale_files: {summary.get('removed_stale_files', 0)}",
        "",
        "## By Tag",
        "",
    ]
    for tag in weak_tags:
        stats = counts.get(tag, {}) if isinstance(counts.get(tag), dict) else {}
        lines.append(
            f"- {tag}: candidates={stats.get('candidates', 0)} "
            f"written={stats.get('written', 0)} "
            f"excluded_existing={stats.get('excluded_existing_benchmarks', 0)} "
            f"failure_encounters={stats.get('failure_encounters', 0)}"
        )
    if not weak_tags:
        lines.append("- none")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8-sig")


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    eval_report_path = Path(args.eval_report).resolve()
    output_dir = Path(args.output_dir).resolve()
    exclude_benchmark_dir = Path(args.exclude_benchmark_dir).resolve()
    report_json = Path(args.report_json).resolve() if str(args.report_json).strip() else None
    report_md = Path(args.report_md).resolve() if str(args.report_md).strip() else None

    rows = load_jsonl(input_path)
    eval_report = load_json(eval_report_path)
    existing_transition_ids = collect_existing_transition_ids(exclude_benchmark_dir)
    focus_tags = [str(tag).strip() for tag in list(args.focus_tag or []) if str(tag).strip()]
    weak_tags = (
        focus_tags
        if focus_tags
        else infer_weak_tags(
            eval_report,
            max_accuracy=float(args.weak_tag_max_accuracy),
            min_cases=int(args.weak_tag_min_cases),
        )
    )
    failure_encounters_by_tag, failure_names_by_tag = build_failure_indexes(eval_report)

    output_dir.mkdir(parents=True, exist_ok=True)
    removed = 0
    if not args.keep_stale:
        removed = clear_json_dir(output_dir)

    counts: dict[str, dict[str, int]] = {}
    written_total = 0
    used_transition_ids: set[str] = set()
    for tag in weak_tags:
        candidate_rows: list[dict[str, Any]] = []
        excluded_existing = 0
        for row in rows:
            action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
            confidence = float(action.get("confidence", 0.0) or 0.0)
            if str(row.get("previous_screen", "")).upper() != "COMBAT":
                continue
            if confidence < float(args.min_confidence):
                continue
            if tag not in extract_row_tags(row):
                continue
            transition_id = str(row.get("transition_id", "") or "").strip()
            if transition_id in existing_transition_ids:
                excluded_existing += 1
                continue
            if transition_id in used_transition_ids:
                continue
            candidate_rows.append(row)

        candidate_rows.sort(
            key=lambda row: row_priority(
                row,
                tag=tag,
                failure_encounters=failure_encounters_by_tag.get(tag, set()),
            ),
            reverse=True,
        )

        written_for_tag = 0
        for row in candidate_rows:
            if written_for_tag >= int(args.per_tag_limit):
                break
            transition_id = str(row.get("transition_id", "") or "").strip()
            if transition_id in used_transition_ids:
                continue
            case = build_case(row, benchmark_tag=tag)
            case["repair_context"] = {
                "source": "teacher_eval_weak_tag_repair",
                "weak_tag": tag,
                "eval_accuracy": ((eval_report.get("by_tag", {}) or {}).get(tag, {}) or {}).get("accuracy"),
                "eval_total": ((eval_report.get("by_tag", {}) or {}).get(tag, {}) or {}).get("total"),
                "matched_failure_encounter": bool(
                    str((case.get("identity", {}) or {}).get("encounter_signature", "") or "").strip()
                    in failure_encounters_by_tag.get(tag, set())
                ),
                "failure_benchmark_names": sorted(failure_names_by_tag.get(tag, set())),
            }
            path = output_dir / f"repair_{slugify(case['benchmark_name'])}.json"
            path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8-sig")
            used_transition_ids.add(transition_id)
            written_for_tag += 1
            written_total += 1

        counts[tag] = {
            "candidates": len(candidate_rows),
            "written": written_for_tag,
            "excluded_existing_benchmarks": excluded_existing,
            "failure_encounters": len(failure_encounters_by_tag.get(tag, set())),
            "failure_cases": len(failure_names_by_tag.get(tag, set())),
        }

    report = {
        "summary": {
            "transition_rows_scanned": len(rows),
            "weak_tags": weak_tags,
            "removed_stale_files": removed,
            "output_dir": str(output_dir),
            "eval_report": str(eval_report_path),
            "exclude_benchmark_dir": str(exclude_benchmark_dir),
            "excluded_existing_transition_ids": len(existing_transition_ids),
        },
        "counts": counts,
    }
    if report_json is not None:
        write_report_json(report_json, report)
    if report_md is not None:
        write_report_md(report_md, report)

    print(f"Transition rows scanned: {len(rows)}")
    print(f"Weak tags: {', '.join(weak_tags) if weak_tags else '(none)'}")
    print(f"Repair benchmarks written: {written_total}")
    print(f"Output dir: {output_dir}")
    print(f"Stale files removed: {removed}")
    for tag in weak_tags:
        stats = counts.get(tag, {})
        print(
            f"  - {tag}: candidates={stats.get('candidates', 0)} "
            f"written={stats.get('written', 0)} "
            f"excluded_existing={stats.get('excluded_existing_benchmarks', 0)} "
            f"failure_encounters={stats.get('failure_encounters', 0)}"
        )
    if report_json is not None:
        print(f"JSON report: {report_json}")
    if report_md is not None:
        print(f"Markdown report: {report_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
