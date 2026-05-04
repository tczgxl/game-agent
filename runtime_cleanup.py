from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import project_config


PROJECT_ROOT = Path(project_config.PROJECT_DIR)
PROTECTED_NAMES = {
    "alice_memory.json",
    "session_summary.json",
    "case_log.json",
    "consistency_cases.json",
    "sts_run_memory.json",
    "case_learning.md",
    "ship_log.json",
    "soul_profile.json",
    "wiki_stub_drafts.json",
    "latest_report.json",
    "latest_report.md",
}


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except Exception:
        return str(path.resolve())


def _protected_reason(path: Path) -> str:
    name = path.name
    if name == "session_summary.json":
        return "轻量跨轮总结快照。"
    if name == "alice_memory.json":
        return "当前会话记忆。"
    if name in {"case_log.json", "consistency_cases.json"}:
        return "case / badcase 资产。"
    if name in {"sts_run_memory.json", "case_learning.md"}:
        return "本地快判知识库与 digest。"
    if name in {"ship_log.json", "soul_profile.json", "wiki_stub_drafts.json"}:
        return "运行时状态或草稿资产。"
    if name.startswith("latest_report"):
        return "当前最新报告快照。"
    return "长期运行时资产。"


def _build_protected_assets(cleanup_candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    covered_paths: set[Path] = set()
    covered_dirs: list[Path] = []
    for item in cleanup_candidates:
        path = Path(str(item.get("path", ""))).resolve()
        covered_paths.add(path)
        if str(item.get("kind", "")).strip() == "delete_dir":
            covered_dirs.append(path)

    assets: list[dict[str, Any]] = []
    for path in PROJECT_ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = _rel(path)
        if "/runtime/" not in rel and not rel.startswith("runtime_data/"):
            continue
        if path.name not in PROTECTED_NAMES:
            continue
        resolved = path.resolve()
        if resolved in covered_paths:
            continue
        if any(resolved.is_relative_to(dir_path) for dir_path in covered_dirs):
            continue
        assets.append({"path": path, "reason": _protected_reason(path)})

    return sorted(assets, key=lambda item: _rel(Path(item["path"])))


def audit_runtime_artifacts() -> dict[str, Any]:
    plan = project_config.plan_runtime_cleanup()
    cleanup_candidates = list(plan.get("items", []) or [])
    protected_assets = _build_protected_assets(cleanup_candidates)
    notes = list(plan.get("keep_rules", []) or [])
    notes.extend(
        [
            "长期来看，完整逐轮 ceshi 请求流水属于调试噪音，不应无限堆积。",
            "长期要保留的是已经沉淀成 case、memory、summary、latest_report 的结果层资产。",
        ]
    )
    return {
        "cleanup_candidates": cleanup_candidates,
        "protected_assets": protected_assets,
        "notes": notes,
        "estimated_bytes": int(plan.get("estimated_bytes", 0) or 0),
    }


def render_audit_summary(audit: dict[str, Any], *, max_items: int = 12) -> str:
    cleanup_candidates = list(audit.get("cleanup_candidates", []) or [])
    protected_assets = list(audit.get("protected_assets", []) or [])
    estimated_bytes = int(audit.get("estimated_bytes", 0) or 0)

    lines = [
        f"可清理项: {len(cleanup_candidates)}",
        f"重点保留项: {len(protected_assets)}",
        f"预计释放: {project_config._human_file_size(estimated_bytes)}",
        "",
        "建议清理",
    ]
    if cleanup_candidates:
        for item in cleanup_candidates[:max_items]:
            path = _rel(Path(str(item.get("path", ""))))
            kind = str(item.get("kind", "")).strip()
            before_size = project_config._human_file_size(int(item.get("before_size", 0) or 0))
            after_size = project_config._human_file_size(int(item.get("after_size", 0) or 0))
            reason = str(item.get("reason", "")).strip()
            detail = f"- {path} [{kind}] {before_size}"
            if kind == "rewrite_json":
                detail += f" -> {after_size}"
                removed_count = int(item.get("removed_count", 0) or 0)
                if removed_count:
                    detail += f" | 删除 {removed_count} 条"
            if reason:
                detail += f" | {reason}"
            lines.append(detail)
        if len(cleanup_candidates) > max_items:
            lines.append(f"- ... 另有 {len(cleanup_candidates) - max_items} 项")
    else:
        lines.append("- 无")

    lines.extend(["", "重点保留"])
    if protected_assets:
        for item in protected_assets[:max_items]:
            lines.append(f"- {_rel(Path(item['path']))} | {item.get('reason', '')}")
        if len(protected_assets) > max_items:
            lines.append(f"- ... 另有 {len(protected_assets) - max_items} 项")
    else:
        lines.append("- 无")

    notes = list(audit.get("notes", []) or [])
    if notes:
        lines.extend(["", "规则说明"])
        for note in notes[:8]:
            lines.append(f"- {note}")

    return "\n".join(lines)


def execute_cleanup(audit: dict[str, Any]) -> dict[str, Any]:
    plan = {
        "items": list(audit.get("cleanup_candidates", []) or []),
        "estimated_bytes": int(audit.get("estimated_bytes", 0) or 0),
        "keep_rules": list(audit.get("notes", []) or []),
    }
    raw_result = project_config.execute_runtime_cleanup(plan)
    executed = list(raw_result.get("executed", []) or [])
    failed = list(raw_result.get("failed", []) or [])

    removed: list[str] = []
    rewritten: list[str] = []
    for item in executed:
        rel = _rel(Path(str(item.get("path", ""))))
        if str(item.get("kind", "")).strip() == "rewrite_json":
            rewritten.append(rel)
        else:
            removed.append(rel)

    return {
        "removed": removed,
        "reset": rewritten,
        "rewritten": rewritten,
        "failed": [f"{_rel(Path(str(item.get('path', ''))))}: {item.get('error', '')}" for item in failed],
        "freed_bytes": int(raw_result.get("freed_bytes", 0) or 0),
    }


def render_cleanup_result(result: dict[str, Any]) -> str:
    removed = list(result.get("removed", []) or [])
    rewritten = list(result.get("rewritten", result.get("reset", [])) or [])
    failed = list(result.get("failed", []) or [])
    lines = [
        "已完成运行时清理。",
        f"rewrite={len(rewritten)}",
        f"removed={len(removed)}",
        f"预计释放={project_config._human_file_size(int(result.get('freed_bytes', 0) or 0))}",
    ]
    if failed:
        lines.append("")
        lines.append("失败项：")
        lines.extend(f"- {item}" for item in failed[:8])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit and clean short-lived runtime artifacts.")
    parser.add_argument("--apply", action="store_true", help="Apply cleanup instead of only printing the audit summary.")
    args = parser.parse_args()

    audit = audit_runtime_artifacts()
    print(render_audit_summary(audit))
    if not args.apply:
        return 0

    print("")
    result = execute_cleanup(audit)
    print(render_cleanup_result(result))
    return 0 if not result.get("failed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
