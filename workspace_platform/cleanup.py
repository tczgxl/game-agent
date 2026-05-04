from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from workspace_platform.constants import (
    ADAPTERS_DIR,
    PROJECT_PATH,
    RUNTIME_DATA_PATH,
    RUNTIME_LOG_KEEP_RECENT,
    RUNTIME_TEST_DIR_NAMES,
    RUNTIME_TEST_DIR_PREFIXES,
)
from workspace_platform.paths import (
    compact_path,
    get_adapter_runtime_subdir,
    get_request_metrics_dashboard_dir,
)
from workspace_platform.utils import human_file_size


def _safe_file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _safe_tree_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return _safe_file_size(path)

    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _error: None):
        root_path = Path(root)
        for name in files:
            total += _safe_file_size(root_path / name)
    return total


def _load_json_payload(path: Path) -> Any:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""

    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if str(item.get("type", "")).strip() != "text":
            continue
        text = str(item.get("text", "")).strip()
        if text:
            parts.append(text)
    return "\n".join(parts).strip()


def _latest_user_text_from_log_entry(entry: dict[str, Any]) -> str:
    payload = entry.get("exact_payload_sent_to_ai")
    if not isinstance(payload, dict):
        return ""
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return ""

    for message in reversed(messages):
        if not isinstance(message, dict):
            continue
        if str(message.get("role", "")).strip() != "user":
            continue
        return _extract_message_text(message.get("content"))
    return ""


def _collect_linked_request_ids(runtime_dir: Path) -> set[str]:
    request_ids: set[str] = set()
    consistency_path = runtime_dir / "consistency_cases.json"
    payload = _load_json_payload(consistency_path)
    if not isinstance(payload, list):
        return request_ids

    for item in payload:
        if not isinstance(item, dict):
            continue
        request_id = str(item.get("request_id", "")).strip()
        if request_id:
            request_ids.add(request_id)
    return request_ids


def _entry_is_important_runtime_log(entry: dict[str, Any], linked_request_ids: set[str]) -> bool:
    request_id = str(entry.get("request_id", "")).strip()
    if request_id and request_id in linked_request_ids:
        return True
    if bool(entry.get("consistency_case_recorded")):
        return True

    runtime_metrics = entry.get("runtime_metrics")
    if isinstance(runtime_metrics, dict) and isinstance(runtime_metrics.get("consistency_case"), dict):
        return True

    combined_text = " ".join(
        part
        for part in (
            _latest_user_text_from_log_entry(entry),
            str(entry.get("assistant_reply_preview", "")).strip(),
            str(entry.get("consistency_case_summary", "")).strip(),
        )
        if part
    ).lower()
    if not combined_text:
        return False

    keywords = ("case记录", "记录case", "badcase", "本地快判", "consistency")
    return any(keyword in combined_text for keyword in keywords)


def _trim_runtime_log_entries(
    entries: list[dict[str, Any]],
    *,
    linked_request_ids: set[str],
    keep_recent: int = RUNTIME_LOG_KEEP_RECENT,
) -> tuple[list[dict[str, Any]], int]:
    keep_from_index = max(len(entries) - max(keep_recent, 0), 0)
    kept: list[dict[str, Any]] = []
    removed_count = 0

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            removed_count += 1
            continue
        if index >= keep_from_index or _entry_is_important_runtime_log(entry, linked_request_ids):
            kept.append(entry)
        else:
            removed_count += 1

    return kept, removed_count


def _plan_file_delete(path: Path, *, reason: str, category: str) -> dict[str, Any] | None:
    if not path.exists() or not path.is_file():
        return None
    return {
        "kind": "delete_file",
        "path": str(path.resolve()),
        "reason": reason,
        "category": category,
        "before_size": _safe_file_size(path),
        "after_size": 0,
    }


def _plan_dir_delete(path: Path, *, reason: str, category: str) -> dict[str, Any] | None:
    if not path.exists() or not path.is_dir():
        return None
    return {
        "kind": "delete_dir",
        "path": str(path.resolve()),
        "reason": reason,
        "category": category,
        "before_size": _safe_tree_size(path),
        "after_size": 0,
    }


def _plan_json_rewrite(
    path: Path,
    *,
    new_payload: Any,
    reason: str,
    category: str,
    removed_count: int = 0,
) -> dict[str, Any]:
    before_size = _safe_file_size(path)
    rendered = json.dumps(new_payload, ensure_ascii=False, indent=2)
    return {
        "kind": "rewrite_json",
        "path": str(path.resolve()),
        "reason": reason,
        "category": category,
        "before_size": before_size,
        "after_size": len(rendered.encode("utf-8")),
        "new_payload": new_payload,
        "removed_count": removed_count,
    }


def _iter_project_matches(*, dir_name: str | None = None, file_suffix: str | None = None) -> list[Path]:
    matches: list[Path] = []
    for root, dirs, files in os.walk(PROJECT_PATH, topdown=True, onerror=lambda _error: None):
        dirs[:] = [item for item in dirs if item != "tmpt59583rt"]
        root_path = Path(root)
        if dir_name:
            for item in dirs:
                if item == dir_name:
                    matches.append(root_path / item)
        if file_suffix:
            for item in files:
                if item.endswith(file_suffix):
                    matches.append(root_path / item)
    return matches


def plan_runtime_cleanup() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    runtime_root = RUNTIME_DATA_PATH
    adapter_dirs = [path for path in ADAPTERS_DIR.iterdir() if path.is_dir()] if ADAPTERS_DIR.exists() else []

    for adapter_dir in adapter_dirs:
        runtime_dir = adapter_dir / "runtime"
        log_path = runtime_dir / "ceshi.json"
        payload = _load_json_payload(log_path)
        if isinstance(payload, list):
            linked_request_ids = _collect_linked_request_ids(runtime_dir)
            kept_entries, removed_count = _trim_runtime_log_entries(payload, linked_request_ids=linked_request_ids)
            if removed_count > 0:
                items.append(
                    _plan_json_rewrite(
                        log_path,
                        new_payload=kept_entries,
                        reason=f"Keep the latest {RUNTIME_LOG_KEEP_RECENT} runtime requests and any case-linked entries.",
                        category="runtime_log",
                        removed_count=removed_count,
                    )
                )

        for temp_file in runtime_dir.glob("*.tmp"):
            planned = _plan_file_delete(temp_file, reason="Temporary runtime file left behind by a previous run.", category="temp_file")
            if planned:
                items.append(planned)

    temp_memory = runtime_root / "temp_memory.json"
    if temp_memory.exists():
        raw = temp_memory.read_text(encoding="utf-8").strip() if temp_memory.is_file() else ""
        if not raw or raw in {"[]", "{}"}:
            planned = _plan_file_delete(temp_memory, reason="Empty root-level temporary memory placeholder.", category="temp_file")
            if planned:
                items.append(planned)

    temp_tts_dir = runtime_root / "temp_tts"
    if temp_tts_dir.exists():
        planned = _plan_dir_delete(temp_tts_dir, reason="Temporary TTS audio cache.", category="temp_dir")
        if planned and planned["before_size"] > 0:
            items.append(planned)

    dashboard_dir = Path(get_request_metrics_dashboard_dir())
    planned_dashboard = _plan_dir_delete(
        dashboard_dir,
        reason="Generated request metrics dashboard output can be rebuilt on demand.",
        category="dashboard_cache",
    )
    if planned_dashboard and planned_dashboard["before_size"] > 0:
        items.append(planned_dashboard)

    personal_knowledge_dir = ADAPTERS_DIR / "personal_knowledge"
    for cache_name in ("video_cache", "web_cache"):
        cache_dir = Path(get_adapter_runtime_subdir(str(personal_knowledge_dir), cache_name))
        planned = _plan_dir_delete(
            cache_dir,
            reason=f"Personal Knowledge {cache_name} runtime cache can be regenerated.",
            category="adapter_cache",
        )
        if planned and planned["before_size"] > 0:
            items.append(planned)

    backend_log_dir = ADAPTERS_DIR / "slay_the_spire2" / "runtime" / "backend_reports"
    if backend_log_dir.exists():
        for log_path in backend_log_dir.glob("*.log"):
            planned = _plan_file_delete(
                log_path,
                reason="STS2 backend rolling logs are disposable debugging output.",
                category="backend_log",
            )
            if planned:
                items.append(planned)

    if runtime_root.exists():
        for child in runtime_root.iterdir():
            if not child.is_dir():
                continue
            if child.name in RUNTIME_TEST_DIR_NAMES or any(child.name.startswith(prefix) for prefix in RUNTIME_TEST_DIR_PREFIXES):
                planned = _plan_dir_delete(child, reason="Self-test or regression output directory.", category="test_output")
                if planned:
                    items.append(planned)
                continue

            for report_path in child.glob("report_*.*"):
                planned = _plan_file_delete(
                    report_path,
                    reason="Timestamped benchmark history is redundant once latest_report is kept.",
                    category="benchmark_history",
                )
                if planned:
                    items.append(planned)

    cache_dirs = _iter_project_matches(dir_name="__pycache__")
    cache_dir_roots: list[Path] = []
    for cache_dir in cache_dirs:
        planned = _plan_dir_delete(cache_dir, reason="Python bytecode cache; safe to rebuild.", category="cache")
        if planned:
            items.append(planned)
            cache_dir_roots.append(cache_dir.resolve())

    for pyc_path in _iter_project_matches(file_suffix=".pyc"):
        resolved_pyc = pyc_path.resolve()
        if any(resolved_pyc.is_relative_to(cache_root) for cache_root in cache_dir_roots):
            continue
        planned = _plan_file_delete(pyc_path, reason="Python bytecode cache file; safe to rebuild.", category="cache")
        if planned:
            items.append(planned)

    estimated_bytes = sum(max(int(item.get("before_size", 0)) - int(item.get("after_size", 0)), 0) for item in items)
    return {
        "items": items,
        "estimated_bytes": estimated_bytes,
        "keep_rules": [
            "Keep long-lived memory, summary, case, and latest_report artifacts.",
            f"Trim each ceshi.json to the latest {RUNTIME_LOG_KEEP_RECENT} entries plus case-linked records.",
            "Delete disposable cache/output folders such as temp_tts, request_metrics_dashboard, video_cache, and web_cache.",
            "Delete disposable Python caches and STS2 backend .log files, but do not touch business data or shipped assets.",
        ],
    }


def summarize_runtime_cleanup_plan(plan: dict[str, Any]) -> str:
    items = list(plan.get("items", []) or [])
    if not items:
        return "No obvious short-lived runtime artifacts were found."

    lines = [
        f"Planned cleanup items: {len(items)}",
        f"Estimated freed space: {human_file_size(int(plan.get('estimated_bytes', 0) or 0))}",
        "",
        "Keep rules:",
    ]
    for rule in list(plan.get("keep_rules", []) or []):
        lines.append(f"- {rule}")

    lines.append("")
    lines.append("Preview:")
    for item in items[:10]:
        path = compact_path(str(item.get("path", "")))
        before_size = human_file_size(int(item.get("before_size", 0) or 0))
        after_size = human_file_size(int(item.get("after_size", 0) or 0))
        detail = f"{path} | {item.get('reason', '')} | {before_size}"
        if item.get("kind") == "rewrite_json":
            detail += f" -> {after_size}"
            removed_count = int(item.get("removed_count", 0) or 0)
            if removed_count:
                detail += f" | removed {removed_count} rows"
        lines.append(f"- {detail}")

    if len(items) > 10:
        lines.append(f"- ... plus {len(items) - 10} more items")

    return "\n".join(lines)


def execute_runtime_cleanup(plan: dict[str, Any]) -> dict[str, Any]:
    executed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    freed_bytes = 0

    for item in list(plan.get("items", []) or []):
        path = Path(str(item.get("path", "")))
        kind = str(item.get("kind", "")).strip()
        before_size = int(item.get("before_size", 0) or 0)
        after_size = int(item.get("after_size", 0) or 0)

        try:
            if kind == "delete_file":
                if path.exists():
                    path.unlink()
            elif kind == "delete_dir":
                if path.exists():
                    shutil.rmtree(path)
            elif kind == "rewrite_json":
                path.parent.mkdir(parents=True, exist_ok=True)
                rendered = json.dumps(item.get("new_payload"), ensure_ascii=False, indent=2)
                path.write_text(rendered, encoding="utf-8")
            else:
                raise ValueError(f"unsupported cleanup kind: {kind}")

            freed_bytes += max(before_size - after_size, 0)
            executed.append(item)
        except Exception as cleanup_error:
            failed.append(
                {
                    "path": str(path),
                    "reason": str(item.get("reason", "")),
                    "error": str(cleanup_error),
                }
            )

    return {
        "executed": executed,
        "failed": failed,
        "freed_bytes": freed_bytes,
    }


def summarize_runtime_cleanup_result(result: dict[str, Any]) -> str:
    executed = list(result.get("executed", []) or [])
    failed = list(result.get("failed", []) or [])
    if not executed and not failed:
        return "No cleanup actions were executed."

    lines = [
        f"Completed cleanup items: {len(executed)}",
        f"Estimated freed space: {human_file_size(int(result.get('freed_bytes', 0) or 0))}",
    ]
    if executed:
        lines.append("Processed:")
        for item in executed[:8]:
            lines.append(f"- {compact_path(str(item.get('path', '')))}")
        if len(executed) > 8:
            lines.append(f"- ... plus {len(executed) - 8} more items")

    if failed:
        lines.append("")
        lines.append("Failures:")
        for item in failed[:6]:
            lines.append(f"- {compact_path(str(item.get('path', '')))} | {item.get('error', '')}")

    return "\n".join(lines)


__all__ = [
    "execute_runtime_cleanup",
    "plan_runtime_cleanup",
    "summarize_runtime_cleanup_plan",
    "summarize_runtime_cleanup_result",
]
