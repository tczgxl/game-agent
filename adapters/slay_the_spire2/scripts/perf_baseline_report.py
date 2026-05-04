from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[3]
ADAPTER_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config


LOG_PATH = Path(project_config.get_adapter_runtime_file(str(ADAPTER_DIR), "ceshi.json"))
REPORT_DIR = Path(project_config.get_runtime_data_subdir("sts2_perf_baseline", create=True))


def _display_path(path: str | Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(resolved)


def _load_logs() -> list[dict[str, Any]]:
    if not LOG_PATH.exists() or LOG_PATH.stat().st_size < 5:
        return []
    data = json.loads(LOG_PATH.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0.0


def _median(values: list[float]) -> float:
    return round(float(statistics.median(values)), 1) if values else 0.0


def _p90(values: list[float]) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    index = min(len(sorted_values) - 1, max(0, int(len(sorted_values) * 0.9) - 1))
    return round(float(sorted_values[index]), 1)


def build_report() -> dict[str, Any]:
    logs = _load_logs()
    if not logs:
        return {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "log_path": _display_path(LOG_PATH),
            "entry_count": 0,
            "summary": {},
            "latest_entry": {},
        }

    total_ms = [float(item.get("runtime_metrics", {}).get("total_ms", 0.0) or 0.0) for item in logs]
    first_model_ms = [float(item.get("runtime_metrics", {}).get("first_model_ms", 0.0) or 0.0) for item in logs]
    tool_total_ms = [float(item.get("runtime_metrics", {}).get("tool_total_ms", 0.0) or 0.0) for item in logs]
    second_model_ms = [float(item.get("runtime_metrics", {}).get("second_model_ms", 0.0) or 0.0) for item in logs]
    system_chars = [int(item.get("payload_meta", {}).get("system_chars", 0) or 0) for item in logs]
    fast_path_count = sum(1 for item in logs if bool(item.get("runtime_metrics", {}).get("fast_path")))
    second_pass_count = sum(1 for item in logs if bool(item.get("runtime_metrics", {}).get("used_second_pass")))

    latest = logs[-1]
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "log_path": _display_path(LOG_PATH),
        "entry_count": len(logs),
        "summary": {
            "fast_path_count": fast_path_count,
            "second_pass_count": second_pass_count,
            "avg_system_chars": _avg([float(x) for x in system_chars]),
            "median_system_chars": _median([float(x) for x in system_chars]),
            "avg_first_model_ms": _avg(first_model_ms),
            "median_first_model_ms": _median(first_model_ms),
            "avg_tool_total_ms": _avg(tool_total_ms),
            "median_tool_total_ms": _median(tool_total_ms),
            "avg_second_model_ms": _avg(second_model_ms),
            "median_second_model_ms": _median(second_model_ms),
            "avg_total_ms": _avg(total_ms),
            "median_total_ms": _median(total_ms),
            "p90_total_ms": _p90(total_ms),
        },
        "latest_entry": {
            "request_id": latest.get("request_id"),
            "timestamp": latest.get("timestamp"),
            "system_chars": latest.get("payload_meta", {}).get("system_chars", 0),
            "selected_tool_names": latest.get("runtime_metrics", {}).get("selected_tool_names", []),
            "first_model_ms": latest.get("runtime_metrics", {}).get("first_model_ms", 0.0),
            "tool_total_ms": latest.get("runtime_metrics", {}).get("tool_total_ms", 0.0),
            "second_model_ms": latest.get("runtime_metrics", {}).get("second_model_ms", 0.0),
            "total_ms": latest.get("runtime_metrics", {}).get("total_ms", 0.0),
        },
    }


def write_report(report: dict[str, Any]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_json = REPORT_DIR / "latest_report.json"
    report_md = REPORT_DIR / "latest_report.md"
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = report.get("summary", {})
    latest = report.get("latest_entry", {})
    lines = [
        "# STS2 Performance Baseline",
        "",
        f"- generated_at: {report.get('generated_at', '')}",
        f"- log_path: {report.get('log_path', '')}",
        f"- entry_count: {report.get('entry_count', 0)}",
        "",
        "## Summary",
        "",
        f"- fast_path_count: {summary.get('fast_path_count', 0)}",
        f"- second_pass_count: {summary.get('second_pass_count', 0)}",
        f"- avg_system_chars: {summary.get('avg_system_chars', 0)}",
        f"- median_system_chars: {summary.get('median_system_chars', 0)}",
        f"- avg_first_model_ms: {summary.get('avg_first_model_ms', 0)}",
        f"- median_first_model_ms: {summary.get('median_first_model_ms', 0)}",
        f"- avg_tool_total_ms: {summary.get('avg_tool_total_ms', 0)}",
        f"- median_tool_total_ms: {summary.get('median_tool_total_ms', 0)}",
        f"- avg_second_model_ms: {summary.get('avg_second_model_ms', 0)}",
        f"- median_second_model_ms: {summary.get('median_second_model_ms', 0)}",
        f"- avg_total_ms: {summary.get('avg_total_ms', 0)}",
        f"- median_total_ms: {summary.get('median_total_ms', 0)}",
        f"- p90_total_ms: {summary.get('p90_total_ms', 0)}",
        "",
        "## Latest Entry",
        "",
        f"- request_id: {latest.get('request_id', '')}",
        f"- timestamp: {latest.get('timestamp', '')}",
        f"- system_chars: {latest.get('system_chars', 0)}",
        f"- selected_tool_names: {latest.get('selected_tool_names', [])}",
        f"- first_model_ms: {latest.get('first_model_ms', 0)}",
        f"- tool_total_ms: {latest.get('tool_total_ms', 0)}",
        f"- second_model_ms: {latest.get('second_model_ms', 0)}",
        f"- total_ms: {latest.get('total_ms', 0)}",
    ]
    report_md.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    report = build_report()
    write_report(report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
