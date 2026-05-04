from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = SCRIPT_DIR.parent
SKILLS_DIR = ADAPTER_DIR / "skills"
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

from case_memory_store import promote_detector_case, record_case  # noqa: E402


RUNTIME_DIR = Path(project_config.get_adapter_runtime_dir(str(ADAPTER_DIR), create=True))
CESHI_PATH = RUNTIME_DIR / "ceshi.json"
CONSISTENCY_CASE_PATH = RUNTIME_DIR / "consistency_cases.json"


def _load_json(path: Path):
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    return json.loads(raw)


def _extract_latest_user_text(entry: dict) -> str:
    payload = entry.get("exact_payload_sent_to_ai", {}) if isinstance(entry.get("exact_payload_sent_to_ai"), dict) else {}
    messages = payload.get("messages", []) if isinstance(payload.get("messages"), list) else []
    for message in reversed(messages):
        if not isinstance(message, dict):
            continue
        if message.get("role") != "user":
            continue
        return str(message.get("content", "")).strip()
    return ""


def _looks_like_case_record_request(text: str) -> bool:
    normalized = "".join(ch for ch in str(text or "").lower() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
    if not normalized:
        return False
    keywords = (
        "case记录",
        "记录case",
        "记case",
        "记下case",
        "记为case",
        "记录badcase",
        "badcase记录",
    )
    return any(keyword in normalized for keyword in keywords)


def _looks_like_positive_case_confirmation(reply: str) -> bool:
    text = str(reply or "").strip()
    if not text:
        return False
    positive_markers = ("记下了", "已记录", "记录可以记", "已按这个case记录", "收到，已按这个 case 记录", "我记下", "已整理为默认")
    negative_markers = ("不能", "无法", "看不到", "伪造", "当前不能")
    if any(marker in text for marker in positive_markers):
        return True
    if any(marker in text[:80] for marker in negative_markers):
        return False
    return False


def _extract_rule_lines_from_reply(reply: str) -> list[str]:
    lines: list[str] = []
    for raw_line in str(reply or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        if any(prefix in line for prefix in ("原因", "理由", "结论", "如果你要", "基于当前实时场景")):
            continue
        if line not in lines:
            lines.append(line)
    return lines[:6]


def sync_from_consistency_cases(limit: int = 100) -> dict[str, int]:
    promoted = 0
    skipped = 0
    data = _load_json(CONSISTENCY_CASE_PATH)
    if not isinstance(data, list):
        return {"promoted": 0, "skipped": 0}
    for item in data[-limit:]:
        if not isinstance(item, dict):
            skipped += 1
            continue
        promote_detector_case(item)
        promoted += 1
    return {"promoted": promoted, "skipped": skipped}


def sync_from_ceshi(limit: int = 200) -> dict[str, int]:
    promoted = 0
    skipped = 0
    data = _load_json(CESHI_PATH)
    if not isinstance(data, list):
        return {"promoted": 0, "skipped": 0}

    for item in data[-limit:]:
        if not isinstance(item, dict):
            skipped += 1
            continue
        user_text = _extract_latest_user_text(item)
        assistant_reply = str(item.get("assistant_reply", "")).strip()
        if not _looks_like_case_record_request(user_text):
            skipped += 1
            continue
        if not _looks_like_positive_case_confirmation(assistant_reply):
            skipped += 1
            continue

        record_case(
            case_text=user_text,
            source="ai_dialog_case",
            screen=str((item.get("scene_meta") or {}).get("screen", "")).strip().upper(),
            user_text=user_text,
            rules=_extract_rule_lines_from_reply(assistant_reply),
            promote_to_rule=True,
            related_request_id=str(item.get("request_id", "")).strip(),
            metadata={
                "request_path": str(item.get("request_path", "")).strip(),
                "timestamp": str(item.get("timestamp", "")).strip(),
            },
        )
        promoted += 1

    return {"promoted": promoted, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync detector cases and dialog case records into sts_run_memory.json")
    parser.add_argument("--skip-consistency", action="store_true", help="Do not promote consistency_cases.json entries.")
    parser.add_argument("--skip-ceshi", action="store_true", help="Do not promote ceshi.json dialog case records.")
    parser.add_argument("--limit", type=int, default=200, help="Max recent entries to scan from each source.")
    args = parser.parse_args()

    summary = {}
    if not args.skip_consistency:
        summary["consistency_cases"] = sync_from_consistency_cases(limit=args.limit)
    if not args.skip_ceshi:
        summary["ceshi_dialog_cases"] = sync_from_ceshi(limit=args.limit)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
