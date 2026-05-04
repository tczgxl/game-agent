from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from wiki_retrieval import search_local_wiki


CASE_FILE_NAME = "wiki_retrieval_benchmark_cases.json"
DEFAULT_TOP_K = 3
MAX_TOP_K = 5
MODE_KEYS = ("keyword", "rag", "embedding", "hybrid")
PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config


def _display_path(path: str | Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(resolved)


def _resolve_case_path(case_file: str = "") -> Path:
    if case_file:
        return Path(case_file).resolve()
    return Path(__file__).resolve().parents[1] / "data" / CASE_FILE_NAME


def _load_cases(case_file: str = "") -> list[dict[str, Any]]:
    path = _resolve_case_path(case_file)
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _project_root() -> Path:
    return PROJECT_ROOT


def _result_dir() -> Path:
    return Path(project_config.get_runtime_data_subdir("wiki_retrieval_benchmark", create=True))


def _normalize_expected(values: list[str]) -> list[str]:
    return [str(value).strip() for value in values if str(value).strip()]


def _hit_bundle(hit: dict[str, Any]) -> str:
    return f"{hit.get('key', '')}\n{hit.get('display_content', '')}".lower()


def _best_match_rank(hits: list[dict[str, Any]], expected_any: list[str]) -> int | None:
    expectations = [item.lower() for item in _normalize_expected(expected_any)]
    for index, hit in enumerate(hits, start=1):
        bundle = _hit_bundle(hit)
        if any(term in bundle for term in expectations):
            return index
    return None


def _mode_hits(report: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    return list(report.get(f"{mode}_hits", []))


def _mode_meta(report: dict[str, Any], mode: str) -> dict[str, Any]:
    if mode in {"embedding", "hybrid"}:
        return dict(report.get(f"{mode}_meta", {}))
    return {"available": True, "error": "", "model": ""}


def _summarize_mode(case_results: list[dict[str, Any]], *, mode: str, top_k: int) -> dict[str, Any]:
    available_cases = [item for item in case_results if item.get(f"{mode}_available", True)]
    total = len(available_cases)
    hit_at_1 = sum(1 for item in available_cases if item.get(f"{mode}_rank") == 1)
    hit_at_k = sum(1 for item in available_cases if item.get(f"{mode}_rank") is not None)
    reciprocal_sum = 0.0
    for item in available_cases:
        rank = item.get(f"{mode}_rank")
        reciprocal_sum += 0.0 if rank is None else 1.0 / float(rank)
    errors = sorted({str(item.get(f"{mode}_error", "")).strip() for item in case_results if item.get(f"{mode}_error", "")})
    return {
        "mode": mode,
        "available": bool(total),
        "evaluated_cases": total,
        "total_cases": len(case_results),
        "hit_at_1": hit_at_1,
        "hit_at_1_rate": round(hit_at_1 / total, 4) if total else 0.0,
        f"hit_at_{top_k}": hit_at_k,
        f"hit_at_{top_k}_rate": round(hit_at_k / total, 4) if total else 0.0,
        "mrr": round(reciprocal_sum / total, 4) if total else 0.0,
        "errors": errors,
    }


def _compare_modes(case_results: list[dict[str, Any]], *, left_mode: str, right_mode: str) -> dict[str, Any]:
    left_better = 0
    right_better = 0
    ties = 0
    comparable = 0
    for item in case_results:
        if not item.get(f"{left_mode}_available", True) or not item.get(f"{right_mode}_available", True):
            continue
        comparable += 1
        left_rank = item.get(f"{left_mode}_rank")
        right_rank = item.get(f"{right_mode}_rank")
        left_score = 999 if left_rank is None else left_rank
        right_score = 999 if right_rank is None else right_rank
        if left_score < right_score:
            left_better += 1
        elif right_score < left_score:
            right_better += 1
        else:
            ties += 1
    return {
        "left_mode": left_mode,
        "right_mode": right_mode,
        "comparable_cases": comparable,
        f"{left_mode}_better_cases": left_better,
        f"{right_mode}_better_cases": right_better,
        "ties": ties,
    }


def run_benchmark(case_file: str = "", *, top_k: int = DEFAULT_TOP_K) -> dict[str, Any]:
    safe_top_k = max(1, min(int(top_k or DEFAULT_TOP_K), MAX_TOP_K))
    cases = _load_cases(case_file)
    case_path = _resolve_case_path(case_file)
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    case_results: list[dict[str, Any]] = []

    for case in cases:
        query = str(case.get("query", "")).strip()
        expected_any = _normalize_expected(list(case.get("expected_any", [])))
        reports = {mode: search_local_wiki(query, mode=mode, top_k=safe_top_k) for mode in MODE_KEYS}
        case_result = {
            "id": str(case.get("id", "")).strip(),
            "category": str(case.get("category", "")).strip(),
            "query": query,
            "expected_any": expected_any,
            "note": str(case.get("note", "")).strip(),
        }
        for mode in MODE_KEYS:
            mode_report = reports[mode]
            hits = _mode_hits(mode_report, mode)
            meta = _mode_meta(mode_report, mode)
            case_result[f"{mode}_rank"] = _best_match_rank(hits, expected_any)
            case_result[f"{mode}_top_keys"] = [str(hit.get("key", "")).strip() for hit in hits]
            case_result[f"{mode}_available"] = bool(meta.get("available", True))
            case_result[f"{mode}_model"] = str(meta.get("model", "")).strip()
            case_result[f"{mode}_error"] = str(meta.get("error", "")).strip()
        case_results.append(case_result)

    comparison = {
        "rag_vs_keyword": _compare_modes(case_results, left_mode="rag", right_mode="keyword"),
        "embedding_vs_keyword": _compare_modes(case_results, left_mode="embedding", right_mode="keyword"),
        "hybrid_vs_keyword": _compare_modes(case_results, left_mode="hybrid", right_mode="keyword"),
        "hybrid_vs_rag": _compare_modes(case_results, left_mode="hybrid", right_mode="rag"),
    }
    report = {
        "generated_at": timestamp,
        "case_count": len(case_results),
        "top_k": safe_top_k,
        "case_file": _display_path(case_path),
        "keyword": _summarize_mode(case_results, mode="keyword", top_k=safe_top_k),
        "rag": _summarize_mode(case_results, mode="rag", top_k=safe_top_k),
        "embedding": _summarize_mode(case_results, mode="embedding", top_k=safe_top_k),
        "hybrid": _summarize_mode(case_results, mode="hybrid", top_k=safe_top_k),
        "comparison": comparison,
        "cases": case_results,
    }
    return report


def _format_rank(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def format_markdown_report(report: dict[str, Any]) -> str:
    top_k = int(report.get("top_k", DEFAULT_TOP_K) or DEFAULT_TOP_K)
    lines = [
        "# Outer Wilds Wiki Retrieval Benchmark",
        "",
        f"- generated_at: {report.get('generated_at', '')}",
        f"- case_count: {report.get('case_count', 0)}",
        f"- top_k: {top_k}",
        f"- case_file: {report.get('case_file', '')}",
        "",
        "## Summary",
        "",
        "| mode | available | evaluated_cases | hit@1 | hit@1_rate | hit@k | hit@k_rate | mrr |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode in MODE_KEYS:
        summary = report.get(mode, {})
        lines.append(
            f"| {mode} | {summary.get('available', False)} | {summary.get('evaluated_cases', 0)} | "
            f"{summary.get('hit_at_1', 0)} | {summary.get('hit_at_1_rate', 0.0)} | "
            f"{summary.get(f'hit_at_{top_k}', 0)} | {summary.get(f'hit_at_{top_k}_rate', 0.0)} | {summary.get('mrr', 0.0)} |"
        )
        if summary.get("errors"):
            lines.append(f"| {mode} errors | - | - | - | - | - | - | {' / '.join(summary['errors'])} |")

    lines.extend(["", "## Comparison", ""])
    comparison = report.get("comparison", {})
    for key, value in comparison.items():
        lines.append(f"- {key}: {json.dumps(value, ensure_ascii=False)}")

    lines.extend(
        [
            "",
            "## Cases",
            "",
            "| id | query | keyword_rank | rag_rank | embedding_rank | hybrid_rank | expected_any |",
            "| --- | --- | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for case in report.get("cases", []):
        lines.append(
            f"| {case.get('id', '')} | {case.get('query', '')} | {_format_rank(case.get('keyword_rank'))} | "
            f"{_format_rank(case.get('rag_rank'))} | {_format_rank(case.get('embedding_rank'))} | "
            f"{_format_rank(case.get('hybrid_rank'))} | {', '.join(case.get('expected_any', []))} |"
        )
    return "\n".join(lines)


def save_report(report: dict[str, Any]) -> dict[str, str]:
    output_dir = _result_dir()
    json_path = output_dir / "latest_report.json"
    md_path = output_dir / "latest_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(format_markdown_report(report), encoding="utf-8")
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    timestamped_json = output_dir / f"report_{stamp}.json"
    timestamped_md = output_dir / f"report_{stamp}.md"
    timestamped_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    timestamped_md.write_text(format_markdown_report(report), encoding="utf-8")
    return {
        "latest_json": _display_path(json_path),
        "latest_md": _display_path(md_path),
        "timestamped_json": _display_path(timestamped_json),
        "timestamped_md": _display_path(timestamped_md),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Outer Wilds wiki retrieval benchmark.")
    parser.add_argument("--case-file", default="", help="Optional path to a custom benchmark case JSON file.")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K, help="How many retrieved entries to evaluate.")
    args = parser.parse_args()

    report = run_benchmark(args.case_file, top_k=args.top_k)
    output_paths = save_report(report)
    print(json.dumps({"comparison": report["comparison"], "output_paths": output_paths}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
