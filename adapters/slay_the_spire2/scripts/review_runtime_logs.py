from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from collections import Counter
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402


RUNTIME_DIR = Path(project_config.get_adapter_runtime_dir(str(ADAPTER_DIR), create=True))
DEFAULT_LOG_PATH = RUNTIME_DIR / "ceshi.json"
DEFAULT_CASE_PATH = RUNTIME_DIR / "consistency_cases.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Review recent STS2 runtime logs and consistency cases.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--log-file", default=str(DEFAULT_LOG_PATH), help="Path to ceshi.json.")
    parser.add_argument("--case-file", default=str(DEFAULT_CASE_PATH), help="Path to consistency_cases.json.")
    parser.add_argument("--tail", type=int, default=10, help="How many recent requests to show.")
    parser.add_argument("--case-tail", type=int, default=10, help="How many recent consistency cases to show.")
    return parser.parse_args()


def load_json_list(path: Path) -> tuple[list[dict], list[str]]:
    warnings: list[str] = []
    if not path.exists():
        warnings.append(f"文件不存在：{path}")
        return [], warnings

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        warnings.append(f"读取失败：{path} ({error})")
        return [], warnings

    if not isinstance(payload, list):
        warnings.append(f"根节点不是 list：{path}")
        return [], warnings

    entries = [item for item in payload if isinstance(item, dict)]
    dropped = len(payload) - len(entries)
    if dropped:
        warnings.append(f"{path.name} 里有 {dropped} 条非 dict 记录已跳过。")
    return entries, warnings


def pick_text(value, default: str = "-") -> str:
    text = str(value or "").strip()
    return text or default


def clip_text(value, width: int = 120) -> str:
    text = " ".join(str(value or "").split())
    return textwrap.shorten(text, width=width, placeholder="...")


def format_ms(value) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.1f}ms"
    return "-"


def dedupe_texts(items) -> list[str]:
    result: list[str] = []
    for item in list(items or []):
        text = str(item or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def first_system_message_content(entry: dict) -> str:
    payload = entry.get("exact_payload_sent_to_ai")
    if not isinstance(payload, dict):
        return ""

    messages = payload.get("messages")
    if not isinstance(messages, list):
        return ""

    for item in messages:
        if not isinstance(item, dict):
            continue
        if str(item.get("role", "")).strip() != "system":
            continue
        return str(item.get("content", "") or "")
    return ""


def parse_scene_meta_fallback(entry: dict) -> dict[str, object]:
    content = first_system_message_content(entry)
    if not content:
        return {}

    scene_meta: dict[str, object] = {}

    screen_match = re.search(r"Live scene:\s*([A-Z_]+)", content)
    if screen_match:
        scene_meta["screen"] = screen_match.group(1).strip().upper()

    run_match = re.search(r"Run:\s*HP\s*(\d+)\s*/\s*(\d+)\s*\|\s*Gold\s*(\d+)", content)
    if run_match:
        scene_meta["hp"] = int(run_match.group(1))
        scene_meta["max_hp"] = int(run_match.group(2))
        scene_meta["gold"] = int(run_match.group(3))

    floor_match = re.search(r"\bFloor\s*:?\s*(\d+)\b", content, flags=re.IGNORECASE)
    if floor_match:
        scene_meta["floor"] = int(floor_match.group(1))

    act_match = re.search(r"\bAct\s*:?\s*(\d+)\b", content, flags=re.IGNORECASE)
    if act_match:
        scene_meta["act"] = int(act_match.group(1))

    return scene_meta


def build_case_request_index(cases: list[dict]) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for case in cases:
        request_id = str(case.get("request_id", "")).strip()
        if request_id:
            index[request_id] = case
    return index


def merged_scene_meta(entry: dict, linked_case: dict | None) -> dict[str, object]:
    merged: dict[str, object] = {}

    for source in (
        entry.get("scene_meta"),
        (entry.get("runtime_metrics") or {}).get("scene_meta"),
        entry.get("fast_path_meta"),
        (entry.get("runtime_metrics") or {}).get("fast_path_meta"),
        parse_scene_meta_fallback(entry),
    ):
        if isinstance(source, dict):
            for key, value in source.items():
                if value is not None and value != "":
                    merged[key] = value

    if isinstance(linked_case, dict):
        player_state = linked_case.get("player_state")
        if isinstance(player_state, dict):
            fallback_map = {
                "floor": player_state.get("floor"),
                "hp": player_state.get("hp"),
                "max_hp": player_state.get("max_hp"),
                "gold": player_state.get("gold"),
            }
            for key, value in fallback_map.items():
                if key not in merged and value is not None and value != "":
                    merged[key] = value

        screen = str(linked_case.get("screen", "")).strip()
        if screen and "screen" not in merged:
            merged["screen"] = screen

    return merged


def scene_summary(meta: dict[str, object]) -> str:
    screen = pick_text(meta.get("screen"))
    floor = pick_text(meta.get("floor"))
    hp = meta.get("hp")
    max_hp = meta.get("max_hp")
    hp_text = f"{hp}/{max_hp}" if hp is not None and max_hp is not None else pick_text(hp)
    gold = pick_text(meta.get("gold"))
    act = pick_text(meta.get("act"))
    return f"screen={screen} floor={floor} hp={hp_text} gold={gold} act={act}"


def request_response_path(entry: dict) -> tuple[str, str]:
    metrics = entry.get("runtime_metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    request_path = pick_text(entry.get("request_path"))
    response_path = pick_text(metrics.get("response_path") or entry.get("response_path"))
    return request_path, response_path


def request_tools(entry: dict) -> list[str]:
    metrics = entry.get("runtime_metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    selected = dedupe_texts(metrics.get("selected_tool_names"))
    if selected:
        return selected

    payload_meta = entry.get("payload_meta")
    payload_meta = payload_meta if isinstance(payload_meta, dict) else {}
    return dedupe_texts(payload_meta.get("tool_names"))


def request_total_ms(entry: dict):
    metrics = entry.get("runtime_metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    return metrics.get("total_ms")


def request_tool_mode(entry: dict) -> str:
    metrics = entry.get("runtime_metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    return pick_text(metrics.get("tool_execution_mode") or entry.get("tool_execution_mode"))


def derive_case_kinds(case: dict) -> list[str]:
    kinds = dedupe_texts(case.get("conflict_kinds"))
    if kinds:
        return kinds

    conflicts = case.get("conflicts")
    if not isinstance(conflicts, list):
        return []

    return dedupe_texts(item.get("kind") for item in conflicts if isinstance(item, dict))


def derive_case_summary(case: dict) -> str:
    summary = str(case.get("summary", "")).strip()
    if summary:
        return summary

    screen = pick_text(case.get("screen"), default="UNKNOWN")
    severity = pick_text(case.get("severity"), default="-")
    kinds = derive_case_kinds(case)
    if kinds:
        return f"{screen} {severity} 冲突：{' / '.join(kinds[:3])}"

    conflicts = case.get("conflicts")
    if isinstance(conflicts, list):
        parts = [str(item.get("summary", "")).strip() for item in conflicts if isinstance(item, dict)]
        parts = [item for item in parts if item]
        if parts:
            return clip_text("；".join(parts), width=140)

    return f"{screen} {severity} case"


def request_case_summary(entry: dict, linked_case: dict | None) -> str:
    runtime_metrics = entry.get("runtime_metrics")
    runtime_metrics = runtime_metrics if isinstance(runtime_metrics, dict) else {}
    consistency_case = runtime_metrics.get("consistency_case")
    if isinstance(consistency_case, dict):
        summary = str(consistency_case.get("summary", "")).strip()
        if summary:
            return summary

    top_level = str(entry.get("consistency_case_summary", "")).strip()
    if top_level:
        return top_level

    if isinstance(linked_case, dict):
        return derive_case_summary(linked_case)

    return "无关联 case"


def render_recent_requests(entries: list[dict], case_index: dict[str, dict], tail: int) -> list[str]:
    if tail <= 0:
        return []

    rows = entries[-tail:]
    output = [f"== 最近请求（{len(rows)}） =="]
    if not rows:
        output.append("没有可展示的请求日志。")
        return output

    for entry in rows:
        request_id = pick_text(entry.get("request_id"))
        timestamp = pick_text(entry.get("timestamp"))
        linked_case = case_index.get(str(entry.get("request_id", "")).strip())
        meta = merged_scene_meta(entry, linked_case)
        request_path, response_path = request_response_path(entry)
        tools = request_tools(entry)
        tools_text = ", ".join(tools) if tools else "-"
        total_ms = format_ms(request_total_ms(entry))
        mode = request_tool_mode(entry)
        case_summary = clip_text(request_case_summary(entry, linked_case), width=120)

        output.append(f"{timestamp}  {request_id}")
        output.append(f"  scene: {scene_summary(meta)}")
        output.append(
            f"  path : request={request_path} response={response_path} mode={mode} total_ms={total_ms}"
        )
        output.append(f"  tools: {tools_text}")
        output.append(f"  case : {case_summary}")

    return output


def render_recent_cases(cases: list[dict], tail: int) -> list[str]:
    if tail <= 0:
        return []

    rows = cases[-tail:]
    output = [f"== 最近 consistency cases（{len(rows)}） =="]
    if not rows:
        output.append("没有可展示的 consistency case。")
        return output

    for case in rows:
        timestamp = pick_text(case.get("timestamp"))
        case_id = pick_text(case.get("case_id"))
        request_id = pick_text(case.get("request_id"))
        screen = pick_text(case.get("screen"))
        severity = pick_text(case.get("severity"))
        kinds = derive_case_kinds(case)
        kinds_text = ", ".join(kinds) if kinds else "-"
        summary = clip_text(derive_case_summary(case), width=140)

        output.append(f"{timestamp}  {case_id}")
        output.append(f"  link : request={request_id} screen={screen} severity={severity}")
        output.append(f"  kinds: {kinds_text}")
        output.append(f"  note : {summary}")

    return output


def render_conflict_distribution(cases: list[dict], tail: int) -> list[str]:
    if tail <= 0:
        return []

    rows = cases[-tail:]
    output = [f"== 冲突类型分布（最近 {len(rows)} 条 case） =="]
    if not rows:
        output.append("没有可统计的 case。")
        return output

    counter: Counter[str] = Counter()
    for case in rows:
        for kind in derive_case_kinds(case):
            counter[kind] += 1

    if not counter:
        output.append("最近 case 没有 conflict kind 字段。")
        return output

    total = sum(counter.values())
    for kind, count in counter.most_common():
        ratio = (count / total) * 100 if total else 0.0
        output.append(f"- {kind}: {count} ({ratio:.1f}%)")
    return output


def main() -> int:
    args = parse_args()
    log_path = Path(args.log_file).resolve()
    case_path = Path(args.case_file).resolve()

    log_entries, log_warnings = load_json_list(log_path)
    case_entries, case_warnings = load_json_list(case_path)
    warnings = log_warnings + case_warnings

    if warnings:
        print("== 警告 ==")
        for item in warnings:
            print(f"- {item}")
        print()

    case_index = build_case_request_index(case_entries)

    sections: list[list[str]] = []
    sections.append(render_recent_requests(log_entries, case_index, max(args.tail, 0)))
    sections.append(render_recent_cases(case_entries, max(args.case_tail, 0)))
    sections.append(render_conflict_distribution(case_entries, max(args.case_tail, 0)))

    printed = False
    for lines in sections:
        if not lines:
            continue
        if printed:
            print()
        for line in lines:
            print(line)
        printed = True

    if not log_entries and not case_entries:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
