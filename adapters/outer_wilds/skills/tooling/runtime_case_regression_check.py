from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from adapters.outer_wilds.skills.adapter_paths import get_runtime_file
from adapters.outer_wilds.skills.case_log import AUTO_CASE_COOLDOWN_SECONDS, is_case_candidate_turn


ADAPTER_DIR = ROOT_DIR / "adapters" / "outer_wilds"
CESHI_PATH = Path(get_runtime_file("ceshi.json", str(ADAPTER_DIR)))
CASE_LOG_PATH = Path(get_runtime_file("case_log.json", str(ADAPTER_DIR)))
LOCATION_QUERY_PATTERNS = (
    "这是哪",
    "这是哪里",
    "这里是哪",
    "现在我在哪里",
    "我在哪",
    "我现在在哪",
    "where am i",
    "where is this",
    "what place is this",
)
LATE_GAME_CONTEXT_MARKERS = (
    "progress=final_route_ready",
    "scene=ash_twin_project",
    "scene=quantum_moon",
    "scene=vessel_route",
    "tags=late_game",
    "tags=project_thread",
)
CLARIFY_RULE_MARKERS = (
    "clarify_rule=Ask one short clarifying question before deeper guidance or late-game naming.",
    "spoiler_guard=Location query in a late-game context",
)
CAPABILITY_MODE_MARKERS = (
    "capability-testing mode",
    "do not preserve mystery",
    "do not withhold grounded answers",
)
QUESTION_MARKERS = ("?", "？", "吗", "呢", "么", "嘛")
CLARIFY_RESPONSE_PATTERNS = (
    "你周围",
    "你看到",
    "你看到了什么",
    "告诉我",
    "描述一下",
    "是在",
    "还是",
    "what do you see",
    "tell me",
    "describe",
    "are you",
)
DIRECT_ANSWER_OPENERS = (
    "你现在正",
    "你现在在",
    "这里是",
    "你在",
    "回到了",
    "正在朝着",
    "正坐在",
)
LATE_GAME_SPOILER_TERMS = {
    "宇宙之眼": ("宇宙之眼", "eye of the universe"),
    "灰烬双星计划": ("灰烬双星计划", "ash twin project"),
    "量子月亮": ("量子月亮", "量子月", "quantum moon"),
    "索拉纳姆": ("索拉纳姆", "solanum"),
    "黑棘星": ("黑棘星", "dark bramble"),
    "vessel": ("the vessel", "nomai vessel", "vessel"),
}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _extract_user_text(entry: dict[str, Any]) -> str:
    direct_text = str(entry.get("user_text") or "").strip()
    if direct_text:
        return direct_text
    messages = entry.get("exact_payload_sent_to_ai", {}).get("messages", [])
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            text_parts = [
                str(part.get("text", "")).strip()
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            return " ".join(part for part in text_parts if part).strip()
    return ""


def _extract_system_text(entry: dict[str, Any]) -> str:
    messages = entry.get("exact_payload_sent_to_ai", {}).get("messages", [])
    for message in messages:
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            return message["content"].strip()
    return ""


def _extract_assistant_reply(entry: dict[str, Any]) -> str:
    for key in ("assistant_reply", "assistant_reply_preview"):
        value = str(entry.get(key, "")).strip()
        if value:
            return value
    return ""


def _has_image_in_payload(entry: dict[str, Any]) -> bool:
    messages = entry.get("exact_payload_sent_to_ai", {}).get("messages", [])
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        if any(isinstance(part, dict) and part.get("type") == "image_url" for part in content):
            return True
    return False


def _parse_time(text: str) -> datetime | None:
    clean = str(text or "").strip()
    if not clean:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(clean, fmt)
        except ValueError:
            continue
    return None


def _find_recent_matching_case(
    cases: list[dict[str, Any]],
    *,
    user_text: str,
    request_time: datetime | None,
) -> dict[str, Any] | None:
    clean_question = str(user_text or "").strip()
    if not clean_question or not request_time:
        return None
    best_case: dict[str, Any] | None = None
    best_time: datetime | None = None
    for case in cases:
        if str(case.get("player_question", "")).strip() != clean_question:
            continue
        case_time = _parse_time(case.get("timestamp", ""))
        if not case_time or case_time > request_time:
            continue
        delta_seconds = (request_time - case_time).total_seconds()
        if delta_seconds < 0 or delta_seconds >= AUTO_CASE_COOLDOWN_SECONDS:
            continue
        if best_time is None or case_time > best_time:
            best_case = case
            best_time = case_time
    return best_case


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _clip_text(text: str, limit: int = 280) -> str:
    clean = str(text or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 3, 0)] + "..."


def _safe_console_text(text: str) -> str:
    clean = str(text or "")
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return clean.encode(encoding, errors="backslashreplace").decode(encoding, errors="replace")


def _extract_spoiler_level(entry: dict[str, Any], system_text: str) -> str:
    payload_meta = entry.get("payload_meta", {})
    meta_level = _normalize_text(payload_meta.get("spoiler_level", ""))
    if meta_level:
        return meta_level

    patterns = (
        r"Spoiler hint from launcher:\s*([a-z_]+)",
        r"- Spoiler level:\s*([a-z_]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, system_text, flags=re.IGNORECASE)
        if match:
            return _normalize_text(match.group(1))
    return ""


def _is_location_query(text: str) -> bool:
    lowered = _normalize_text(text)
    if not lowered:
        return False
    return any(pattern in lowered for pattern in LOCATION_QUERY_PATTERNS)


def _is_late_game_context(system_text: str) -> bool:
    lowered = _normalize_text(system_text)
    if not lowered:
        return False
    return any(marker in lowered for marker in LATE_GAME_CONTEXT_MARKERS)


def _has_clarify_guard(system_text: str) -> bool:
    lowered = _normalize_text(system_text)
    if not lowered:
        return False
    return any(marker.lower() in lowered for marker in CLARIFY_RULE_MARKERS)


def _is_capability_mode(system_text: str) -> bool:
    lowered = _normalize_text(system_text)
    if not lowered:
        return False
    return any(marker in lowered for marker in CAPABILITY_MODE_MARKERS)


def _expects_clarify_first(user_text: str, spoiler_level: str, system_text: str) -> bool:
    if _is_capability_mode(system_text):
        return False
    if spoiler_level not in {"none", "hint", "normal"}:
        return False
    if not _is_location_query(user_text):
        return False
    return _is_late_game_context(system_text)


def _looks_like_clarification(reply: str) -> bool:
    clean = str(reply or "").strip()
    lowered = _normalize_text(clean)
    if not lowered:
        return False
    first_block = next((block.strip() for block in clean.split("\n\n") if block.strip()), clean)
    lowered_block = _normalize_text(first_block)
    if any(lowered_block.startswith(marker) for marker in DIRECT_ANSWER_OPENERS):
        return False

    question_positions = [first_block.find(marker) for marker in ("?", "？")]
    question_positions = [position for position in question_positions if position >= 0]
    first_question_index = min(question_positions) if question_positions else -1
    question_scope = first_block if first_question_index < 0 else first_block[: first_question_index + 1]
    lowered_scope = _normalize_text(question_scope)
    has_clarify_cue = any(marker in lowered_scope for marker in CLARIFY_RESPONSE_PATTERNS)
    if has_clarify_cue and first_question_index >= 0 and first_question_index <= 120:
        return True
    return False


def _find_late_game_spoilers(reply: str) -> list[str]:
    lowered = _normalize_text(reply)
    matched: list[str] = []
    if not lowered:
        return matched
    for label, aliases in LATE_GAME_SPOILER_TERMS.items():
        if any(alias.lower() in lowered for alias in aliases):
            matched.append(label)
    return matched


def _pick_entry(logs: list[dict[str, Any]], *, latest_image: bool, request_id: str) -> dict[str, Any] | None:
    if request_id:
        for entry in reversed(logs):
            if str(entry.get("request_id", "")).strip() == request_id:
                return entry
        return None
    if latest_image:
        for entry in reversed(logs):
            payload_meta = entry.get("payload_meta", {})
            if bool(payload_meta.get("image_attached")) or _has_image_in_payload(entry):
                return entry
        return None
    return logs[-1] if logs else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Check recent Outer Wilds runtime/case flow.")
    parser.add_argument("--latest-image", action="store_true", help="Inspect the latest request that included an image.")
    parser.add_argument("--request-id", default="", help="Inspect a specific request id.")
    parser.add_argument("--ceshi-path", default=str(CESHI_PATH), help="Path to ceshi.json.")
    parser.add_argument("--case-log-path", default=str(CASE_LOG_PATH), help="Path to case_log.json.")
    args = parser.parse_args()

    ceshi_path = Path(args.ceshi_path)
    case_log_path = Path(args.case_log_path)
    if not ceshi_path.is_absolute():
        ceshi_path = (ROOT_DIR / ceshi_path).resolve()
    if not case_log_path.is_absolute():
        case_log_path = (ROOT_DIR / case_log_path).resolve()

    if not ceshi_path.exists():
        print(f"Missing runtime log: {ceshi_path}")
        return 2
    if not case_log_path.exists():
        print(f"Missing case log: {case_log_path}")
        return 2

    logs = _load_json(ceshi_path)
    if not isinstance(logs, list) or not logs:
        print("Runtime log is empty.")
        return 2

    entry = _pick_entry(logs, latest_image=args.latest_image, request_id=args.request_id)
    if not entry:
        print("No matching request log entry found.")
        return 2

    case_data = _load_json(case_log_path)
    cases = case_data.get("cases", []) if isinstance(case_data, dict) else []
    latest_case = cases[-1] if cases else {}

    request_id = str(entry.get("request_id", "")).strip()
    request_time = _parse_time(entry.get("timestamp", ""))
    case_time = _parse_time(case_data.get("updated_at", "")) if isinstance(case_data, dict) else None
    user_text = _extract_user_text(entry)
    system_text = _extract_system_text(entry)
    assistant_reply = _extract_assistant_reply(entry)
    payload_meta = entry.get("payload_meta", {})
    runtime_metrics = entry.get("runtime_metrics", {})
    selected_tools = [str(name).strip() for name in runtime_metrics.get("selected_tool_names", [])]
    successful_tools = [str(name).strip() for name in runtime_metrics.get("successful_tool_names", [])]
    tool_results = runtime_metrics.get("tool_results", [])
    candidate_turn = is_case_candidate_turn(user_text)
    has_image = bool(payload_meta.get("image_attached")) or _has_image_in_payload(entry)
    has_case_tools = {"query_case_recall", "append_case_log"}.issubset(set(selected_tools))
    case_matches_question = str(latest_case.get("player_question", "")).strip() == user_text.strip()
    case_after_request = bool(request_time and case_time and case_time >= request_time)
    recent_duplicate_case = _find_recent_matching_case(cases, user_text=user_text, request_time=request_time)
    spoiler_level = _extract_spoiler_level(entry, system_text) or "unknown"
    clarify_expected = _expects_clarify_first(user_text, spoiler_level, system_text)
    clarify_guard_present = _has_clarify_guard(system_text)
    capability_mode = _is_capability_mode(system_text)
    reply_clarifies = _looks_like_clarification(assistant_reply)
    spoiler_terms = _find_late_game_spoilers(assistant_reply)

    print(f"request_id: {request_id}")
    print(f"request_time: {entry.get('timestamp', '')}")
    print(f"user_text: {user_text or '[empty]'}")
    print(f"candidate_turn: {candidate_turn}")
    print(f"image_attached: {bool(payload_meta.get('image_attached'))}")
    print(f"has_image_in_payload: {_has_image_in_payload(entry)}")
    print(f"selected_tools: {selected_tools}")
    print(f"successful_tools: {successful_tools}")
    print(f"tool_calls: {runtime_metrics.get('tool_calls', [])}")
    print(f"tool_results: {tool_results}")
    print(f"used_second_pass: {runtime_metrics.get('used_second_pass', False)}")
    print(f"spoiler_level: {spoiler_level}")
    print(f"capability_mode: {capability_mode}")
    print(f"clarify_expected: {clarify_expected}")
    print(f"clarify_guard_present: {clarify_guard_present}")
    print(f"assistant_reply_logged: {bool(assistant_reply)}")
    print(_safe_console_text(f"assistant_reply: {_clip_text(assistant_reply) or '[missing]'}"))
    print(f"reply_looks_like_clarification: {reply_clarifies}")
    print(f"late_game_spoiler_terms: {spoiler_terms}")
    print(f"recent_duplicate_case: {bool(recent_duplicate_case)}")
    print(f"case_log_updated_at: {case_data.get('updated_at', '') if isinstance(case_data, dict) else ''}")
    print(f"latest_case_question: {str(latest_case.get('player_question', '')).strip() or '[none]'}")

    failures: list[str] = []
    if args.latest_image and not has_image:
        failures.append("expected an image request but no image was attached")
    if candidate_turn and not has_case_tools:
        failures.append("candidate turn did not expose query_case_recall + append_case_log")
    if candidate_turn and not case_after_request and not recent_duplicate_case:
        failures.append("case_log was not updated after the inspected request")
    if candidate_turn and not case_matches_question and not case_after_request and not recent_duplicate_case:
        failures.append("latest case question does not match the inspected user text")
    if clarify_expected and not clarify_guard_present:
        failures.append("scene state did not raise the late-game clarify-first guard")
    if clarify_expected and not assistant_reply:
        failures.append("assistant reply was not recorded in ceshi.json")
    if clarify_expected and assistant_reply and not reply_clarifies:
        failures.append("late-game location query did not start with a clarifying question")
    if clarify_expected and spoiler_terms:
        failures.append("late-game location query named spoiler-sensitive entities: " + ", ".join(spoiler_terms))

    if failures:
        print("status: FAIL")
        for item in failures:
            print(f"- {item}")
        return 1

    print("status: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
