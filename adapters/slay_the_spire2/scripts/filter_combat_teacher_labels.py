from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_TEACHER_EVAL_REPORT, COMBAT_TEACHER_LABELS, COMBAT_TEACHER_TRAINING_LABELS

DEFAULT_INPUT = COMBAT_TEACHER_LABELS
DEFAULT_EVAL_REPORT = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_OUTPUT = COMBAT_TEACHER_TRAINING_LABELS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Filter combat teacher labels down to training-safe tags using benchmark eval results."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Path to combat_teacher_labels.jsonl.",
    )
    parser.add_argument(
        "--eval-report",
        default=str(DEFAULT_EVAL_REPORT),
        help="Path to combat_teacher_eval_report.json.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Path to write the filtered training-safe teacher labels JSONL.",
    )
    parser.add_argument(
        "--min-tag-accuracy",
        type=float,
        default=0.75,
        help="Minimum benchmark accuracy required for a tag to be allowed into training.",
    )
    parser.add_argument(
        "--min-tag-cases",
        type=int,
        default=4,
        help="Minimum benchmark case count required for a tag to be allowed into training.",
    )
    parser.add_argument(
        "--skip-encounter-profile-tags",
        action="store_true",
        help=(
            "Only use by_tag gates from eval report. "
            "By default, encounter-profile gates from by_benchmark_encounter_profile are also allowed."
        ),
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


def unique_texts(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def compute_allowed_tags(
    report: dict[str, Any],
    *,
    min_tag_accuracy: float,
    min_tag_cases: int,
    include_encounter_profile_tags: bool,
) -> list[str]:
    by_tag = report.get("by_tag", {}) if isinstance(report.get("by_tag"), dict) else {}
    by_benchmark_profile = (
        report.get("by_benchmark_encounter_profile", {})
        if isinstance(report.get("by_benchmark_encounter_profile"), dict)
        else {}
    )
    allowed: list[str] = []
    candidate_sources: list[tuple[str, dict[str, Any]]] = []
    candidate_sources.extend((str(tag), stats) for tag, stats in sorted(by_tag.items()))
    if include_encounter_profile_tags:
        candidate_sources.extend((str(tag), stats) for tag, stats in sorted(by_benchmark_profile.items()))

    for tag, stats in candidate_sources:
        if not isinstance(stats, dict):
            continue
        total = int(stats.get("total", 0) or 0)
        accuracy = float(stats.get("accuracy", 0.0) or 0.0)
        if total < int(min_tag_cases):
            continue
        if accuracy < float(min_tag_accuracy):
            continue
        text = str(tag)
        if text not in allowed:
            allowed.append(text)
    return allowed


def extract_candidate_tags(row: dict[str, Any]) -> list[str]:
    metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
    expected_action = row.get("expected_action", {}) if isinstance(row.get("expected_action"), dict) else {}
    decision_tags = list(expected_action.get("decision_tags", []) or [])
    benchmark_tag = metadata.get("benchmark_tag")
    return unique_texts(([benchmark_tag] if benchmark_tag else []) + decision_tags)


def main() -> int:
    args = parse_args()
    input_path = Path(args.input).resolve()
    eval_report_path = Path(args.eval_report).resolve()
    output_path = Path(args.output).resolve()

    report = load_json(eval_report_path)
    rows = load_jsonl(input_path)
    allowed_tags = set(
        compute_allowed_tags(
            report,
            min_tag_accuracy=float(args.min_tag_accuracy),
            min_tag_cases=int(args.min_tag_cases),
            include_encounter_profile_tags=not bool(args.skip_encounter_profile_tags),
        )
    )

    kept_rows: list[dict[str, Any]] = []
    matched_tag_counts: Counter[str] = Counter()
    dropped_rows = 0
    for row in rows:
        row_tags = extract_candidate_tags(row)
        matched_tags = [tag for tag in row_tags if tag in allowed_tags]
        if not matched_tags:
            dropped_rows += 1
            continue
        metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
        annotated = dict(row)
        annotated_metadata = dict(metadata)
        annotated_metadata["training_gate"] = {
            "allowed_tags": matched_tags,
            "selected_tag": matched_tags[0],
            "min_tag_accuracy": float(args.min_tag_accuracy),
            "min_tag_cases": int(args.min_tag_cases),
            "eval_report": str(eval_report_path),
        }
        annotated["metadata"] = annotated_metadata
        kept_rows.append(annotated)
        matched_tag_counts[matched_tags[0]] += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig") as handle:
        for row in kept_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"Teacher labels scanned: {len(rows)}")
    print(f"Teacher labels kept: {len(kept_rows)}")
    print(f"Teacher labels dropped: {dropped_rows}")
    print(f"Allowed tags: {', '.join(sorted(allowed_tags)) if allowed_tags else '(none)'}")
    print(f"Output: {output_path}")
    if matched_tag_counts:
        print("Kept rows by selected tag:")
        for tag, count in matched_tag_counts.most_common():
            print(f"  - {tag}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
