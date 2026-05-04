from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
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
    COMBAT_TEACHER_EVAL_REPORT,
    COMBAT_TEACHER_REPAIR_PROGRESS_JSON,
    COMBAT_TEACHER_REPAIR_PROGRESS_MD,
    COMBAT_TEACHER_TRAINING_LABELS,
    TEACHER_REPAIR_QUEUE_DIR,
)

DEFAULT_QUEUE_FILE = TEACHER_REPAIR_QUEUE_DIR / "latest_queue.json"
DEFAULT_BENCHMARK_DIR = FIXTURE_DIR / "combat_benchmarks"
DEFAULT_REPAIR_BENCHMARK_DIR = FIXTURE_DIR / "combat_teacher_repair_benchmarks"
DEFAULT_TEACHER_EVAL_REPORT = COMBAT_TEACHER_EVAL_REPORT
DEFAULT_TRAINING_LABELS = COMBAT_TEACHER_TRAINING_LABELS
DEFAULT_OUTPUT_JSON = COMBAT_TEACHER_REPAIR_PROGRESS_JSON
DEFAULT_OUTPUT_MD = COMBAT_TEACHER_REPAIR_PROGRESS_MD
PREFERRED_TAG_ORDER = ("survive_block", "trade_hp_for_tempo", "general_play", "turn_commit")
APPROVED_STATUSES = {"approved", "labeled", "done", "confirmed", "ready"}
REJECTED_STATUSES = {"rejected", "skip", "skipped", "ignore", "ignored"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarize weak-tag repair progress for STS2 combat teacher benchmarks."
    )
    parser.add_argument(
        "--queue-file",
        default=str(DEFAULT_QUEUE_FILE),
        help="Current weak-tag repair queue JSON file.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Main combat benchmark directory.",
    )
    parser.add_argument(
        "--repair-benchmark-dir",
        default=str(DEFAULT_REPAIR_BENCHMARK_DIR),
        help="Current weak-tag repair benchmark directory.",
    )
    parser.add_argument(
        "--teacher-eval-report",
        default=str(DEFAULT_TEACHER_EVAL_REPORT),
        help="Current combat teacher eval report JSON.",
    )
    parser.add_argument(
        "--training-labels",
        default=str(DEFAULT_TRAINING_LABELS),
        help="Current training-safe teacher labels JSONL.",
    )
    parser.add_argument(
        "--output-json",
        default=str(DEFAULT_OUTPUT_JSON),
        help="Output path for the repair progress JSON report.",
    )
    parser.add_argument(
        "--output-md",
        default=str(DEFAULT_OUTPUT_MD),
        help="Output path for the repair progress Markdown report.",
    )
    parser.add_argument(
        "--weak-tag-max-accuracy",
        type=float,
        default=0.74,
        help="Tags at or below this teacher benchmark accuracy are treated as currently weak.",
    )
    parser.add_argument(
        "--weak-tag-min-cases",
        type=int,
        default=4,
        help="Tags below this teacher benchmark case count are treated as currently weak.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")
    temp_path.replace(path)


def read_json_object(path: Path) -> dict[str, Any]:
    payload = load_json(path)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return payload


def count_jsonl_rows(path: Path) -> int:
    if not path.exists():
        return 0
    rows = 0
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            if raw_line.strip():
                rows += 1
    return rows


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalized_status(status: Any) -> str:
    text = str(status or "").strip().lower()
    return text or "pending"


def approved_status(status: Any) -> bool:
    return normalized_status(status) in APPROVED_STATUSES


def rejected_status(status: Any) -> bool:
    return normalized_status(status) in REJECTED_STATUSES


def iter_json_files(path: Path) -> list[Path]:
    if not path.exists():
        return []
    return sorted(item for item in path.glob("*.json") if item.is_file())


def collect_repair_benchmark_counts(path: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    for item in iter_json_files(path):
        try:
            payload = read_json_object(item)
        except Exception:
            continue
        repair_context = payload.get("repair_context", {}) if isinstance(payload.get("repair_context"), dict) else {}
        weak_tag = str(repair_context.get("weak_tag", payload.get("benchmark_tag", "unknown")) or "unknown").strip()
        if weak_tag:
            counts[weak_tag] += 1
    return counts


def collect_promoted_benchmark_stats(path: Path) -> tuple[Counter[str], str]:
    counts: Counter[str] = Counter()
    latest_applied_at = ""
    for item in iter_json_files(path):
        try:
            payload = read_json_object(item)
        except Exception:
            continue
        manual_repair = payload.get("manual_repair", {}) if isinstance(payload.get("manual_repair"), dict) else {}
        if not manual_repair:
            continue
        weak_tag = str(manual_repair.get("weak_tag", payload.get("benchmark_tag", "unknown")) or "unknown").strip()
        if weak_tag:
            counts[weak_tag] += 1
        applied_at = str(manual_repair.get("applied_at", "") or "").strip()
        if applied_at and applied_at > latest_applied_at:
            latest_applied_at = applied_at
    return counts, latest_applied_at


def infer_weak_tags(report: dict[str, Any], *, max_accuracy: float, min_cases: int) -> list[str]:
    by_tag = report.get("by_tag", {}) if isinstance(report.get("by_tag"), dict) else {}
    weak_tags: list[str] = []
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
        if preferred in remaining and preferred not in weak_tags:
            weak_tags.append(preferred)
    for tag in sorted(remaining):
        if tag not in weak_tags:
            weak_tags.append(tag)
    return weak_tags


def load_queue_stats(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not path.exists():
        return {}, []
    payload = load_json(path)
    if isinstance(payload, dict):
        items = [item for item in list(payload.get("items", []) or []) if isinstance(item, dict)]
        summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
        return summary, items
    if isinstance(payload, list):
        return {}, [item for item in payload if isinstance(item, dict)]
    return {}, []


def queue_tag(item: dict[str, Any]) -> str:
    repair_context = item.get("repair_context", {}) if isinstance(item.get("repair_context"), dict) else {}
    tag = str(repair_context.get("weak_tag", "") or "").strip()
    if tag:
        return tag
    capture_tags = [str(value).strip() for value in list(item.get("capture_tags", []) or []) if str(value).strip()]
    if capture_tags:
        return capture_tags[0]
    return "unknown"


def queue_status_counts(items: list[dict[str, Any]]) -> tuple[Counter[str], dict[str, Counter[str]], list[dict[str, Any]]]:
    overall: Counter[str] = Counter()
    by_tag: dict[str, Counter[str]] = defaultdict(Counter)
    pending_items: list[dict[str, Any]] = []
    for item in items:
        manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
        status = normalized_status(manual_label.get("status"))
        tag = queue_tag(item)
        overall[status] += 1
        by_tag[tag][status] += 1
        by_tag[tag]["total"] += 1
        if status == "pending":
            pending_items.append(item)
    pending_items.sort(key=lambda item: (float(item.get("priority", 0.0) or 0.0), str(item.get("queue_id", ""))), reverse=True)
    return overall, by_tag, pending_items


def summarize_tag_status(
    *,
    tag: str,
    eval_accuracy: float | None,
    eval_total: int,
    current_weak_tags: list[str],
    queue_pending: int,
    promoted_benchmarks: int,
    repair_benchmarks: int,
) -> str:
    if queue_pending > 0:
        return "needs_review"
    if tag not in current_weak_tags and promoted_benchmarks > 0:
        return "recovered"
    if tag not in current_weak_tags:
        return "stable"
    if repair_benchmarks > 0:
        return "watch"
    if eval_total > 0 and isinstance(eval_accuracy, float):
        return "benchmark_weak"
    return "insufficient_signal"


def format_choice(item: dict[str, Any]) -> str:
    recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
    action = str(recommendation.get("action_name", recommendation.get("action", "")) or "").strip() or "unknown"
    card = str(recommendation.get("card_name", recommendation.get("card", "")) or "").strip()
    target = str(recommendation.get("target_name", recommendation.get("target", "")) or "").strip()
    if action == "play_card":
        if card and target:
            return f"play {card} -> {target}"
        if card:
            return f"play {card}"
    if action == "end_turn":
        return "end_turn"
    if card and target:
        return f"{action} {card} -> {target}"
    if card:
        return f"{action} {card}"
    return action


def write_markdown(path: Path, report: dict[str, Any]) -> None:
    summary = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    by_tag = report.get("by_tag", {}) if isinstance(report.get("by_tag"), dict) else {}
    next_items = [item for item in list(report.get("next_review_items", []) or []) if isinstance(item, dict)]
    lines = [
        "# Combat Teacher Repair Progress",
        "",
        f"- generated_at: {summary.get('generated_at', '')}",
        f"- current_weak_tags: {', '.join(summary.get('current_weak_tags', []) or []) or '(none)'}",
        f"- queue_pending: {summary.get('queue_pending', 0)}",
        f"- queue_approved_not_applied: {summary.get('queue_approved', 0)}",
        f"- promoted_benchmarks: {summary.get('promoted_benchmark_count', 0)}",
        f"- repair_benchmarks: {summary.get('repair_benchmark_count', 0)}",
        f"- training_safe_teacher_rows: {summary.get('training_safe_teacher_rows', 0)}",
    ]
    latest_applied_at = str(summary.get("latest_repair_applied_at", "") or "").strip()
    if latest_applied_at:
        lines.append(f"- latest_repair_applied_at: {latest_applied_at}")

    lines.extend(["", "## By Tag", ""])
    if by_tag:
        for tag in sorted(by_tag):
            stats = by_tag.get(tag, {}) if isinstance(by_tag.get(tag), dict) else {}
            accuracy = stats.get("eval_accuracy")
            accuracy_text = f"{float(accuracy):.3f}" if isinstance(accuracy, (int, float)) else "n/a"
            lines.append(
                f"- {tag}: status={stats.get('status', 'unknown')} "
                f"eval={stats.get('eval_passed', 0)}/{stats.get('eval_total', 0)} ({accuracy_text}) "
                f"queue_pending={stats.get('queue_pending', 0)} "
                f"queue_approved={stats.get('queue_approved', 0)} "
                f"promoted={stats.get('promoted_benchmarks', 0)} "
                f"repair_pool={stats.get('repair_benchmarks', 0)}"
            )
    else:
        lines.append("- none")

    lines.extend(["", "## Next Review Items", ""])
    if next_items:
        for item in next_items:
            lines.append(
                f"- [{item.get('priority', 0)}] {item.get('queue_id', '')} "
                f"tag={item.get('weak_tag', '')} top1={item.get('top1', '')}"
            )
    else:
        lines.append("- none")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8-sig")


def main() -> int:
    args = parse_args()
    queue_file = Path(args.queue_file).resolve()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    repair_benchmark_dir = Path(args.repair_benchmark_dir).resolve()
    teacher_eval_report = Path(args.teacher_eval_report).resolve()
    training_labels = Path(args.training_labels).resolve()
    output_json = Path(args.output_json).resolve()
    output_md = Path(args.output_md).resolve()

    eval_report = read_json_object(teacher_eval_report) if teacher_eval_report.exists() else {}
    current_weak_tags = infer_weak_tags(
        eval_report,
        max_accuracy=float(args.weak_tag_max_accuracy),
        min_cases=int(args.weak_tag_min_cases),
    )
    queue_summary, queue_items = load_queue_stats(queue_file)
    overall_status_counts, queue_counts_by_tag, pending_items = queue_status_counts(queue_items)
    promoted_counts, latest_repair_applied_at = collect_promoted_benchmark_stats(benchmark_dir)
    repair_counts = collect_repair_benchmark_counts(repair_benchmark_dir)
    training_safe_teacher_rows = count_jsonl_rows(training_labels)

    by_tag_eval = eval_report.get("by_tag", {}) if isinstance(eval_report.get("by_tag"), dict) else {}
    tag_names: set[str] = set(current_weak_tags)
    tag_names.update(queue_counts_by_tag.keys())
    tag_names.update(promoted_counts.keys())
    tag_names.update(repair_counts.keys())
    tag_names.update(str(tag).strip() for tag in by_tag_eval.keys() if str(tag).strip())

    ordered_tags: list[str] = []
    for preferred in PREFERRED_TAG_ORDER:
        if preferred in tag_names and preferred not in ordered_tags:
            ordered_tags.append(preferred)
    for tag in sorted(tag_names):
        if tag not in ordered_tags:
            ordered_tags.append(tag)

    by_tag_report: dict[str, dict[str, Any]] = {}
    for tag in ordered_tags:
        eval_stats = by_tag_eval.get(tag, {}) if isinstance(by_tag_eval.get(tag), dict) else {}
        total = int(eval_stats.get("total", 0) or 0)
        passed = int(eval_stats.get("passed", 0) or 0)
        accuracy = eval_stats.get("accuracy")
        queue_stats = queue_counts_by_tag.get(tag, Counter())
        status = summarize_tag_status(
            tag=tag,
            eval_accuracy=float(accuracy) if isinstance(accuracy, (int, float)) else None,
            eval_total=total,
            current_weak_tags=current_weak_tags,
            queue_pending=int(queue_stats.get("pending", 0)),
            promoted_benchmarks=int(promoted_counts.get(tag, 0)),
            repair_benchmarks=int(repair_counts.get(tag, 0)),
        )
        by_tag_report[tag] = {
            "status": status,
            "eval_passed": passed,
            "eval_total": total,
            "eval_accuracy": float(accuracy) if isinstance(accuracy, (int, float)) else None,
            "queue_total": int(queue_stats.get("total", 0)),
            "queue_pending": int(queue_stats.get("pending", 0)),
            "queue_approved": int(sum(queue_stats.get(key, 0) for key in APPROVED_STATUSES)),
            "queue_rejected": int(sum(queue_stats.get(key, 0) for key in REJECTED_STATUSES)),
            "promoted_benchmarks": int(promoted_counts.get(tag, 0)),
            "repair_benchmarks": int(repair_counts.get(tag, 0)),
            "currently_weak": tag in current_weak_tags,
        }

    next_review_items = [
        {
            "queue_id": str(item.get("queue_id", "") or "").strip(),
            "weak_tag": queue_tag(item),
            "priority": float(item.get("priority", 0.0) or 0.0),
            "top1": format_choice(item),
        }
        for item in pending_items[:5]
    ]

    report = {
        "summary": {
            "generated_at": iso_timestamp(),
            "queue_file": str(queue_file),
            "benchmark_dir": str(benchmark_dir),
            "repair_benchmark_dir": str(repair_benchmark_dir),
            "teacher_eval_report": str(teacher_eval_report),
            "training_labels": str(training_labels),
            "current_weak_tags": current_weak_tags,
            "queue_total": len(queue_items),
            "queue_pending": int(overall_status_counts.get("pending", 0)),
            "queue_approved": int(sum(overall_status_counts.get(key, 0) for key in APPROVED_STATUSES)),
            "queue_rejected": int(sum(overall_status_counts.get(key, 0) for key in REJECTED_STATUSES)),
            "promoted_benchmark_count": int(sum(promoted_counts.values())),
            "repair_benchmark_count": int(sum(repair_counts.values())),
            "training_safe_teacher_rows": int(training_safe_teacher_rows),
            "latest_repair_applied_at": latest_repair_applied_at,
            "queue_summary": queue_summary,
        },
        "by_tag": by_tag_report,
        "next_review_items": next_review_items,
    }

    write_json(output_json, report)
    write_markdown(output_md, report)

    print(f"Repair progress JSON: {output_json}")
    print(f"Repair progress Markdown: {output_md}")
    print(f"Current weak tags: {', '.join(current_weak_tags) if current_weak_tags else '(none)'}")
    print(f"Queue pending: {report['summary']['queue_pending']}")
    print(f"Promoted benchmarks: {report['summary']['promoted_benchmark_count']}")
    print(f"Training-safe teacher rows: {training_safe_teacher_rows}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
