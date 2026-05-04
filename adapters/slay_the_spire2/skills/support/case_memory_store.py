from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any


RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"
RUN_MEMORY_FILE = RUNTIME_DIR / "sts_run_memory.json"
CASE_DIGEST_FILE = RUNTIME_DIR / "case_learning.md"
MAX_CASE_RECORDS = 80
MAX_CASE_RULES = 40
MAX_SUMMARY_LEN = 80
MAX_RULE_LEN = 80
MAX_RULES_PER_ENTRY = 2
MAX_TAGS_PER_ENTRY = 4
MAX_EFFECTS_PER_ENTRY = 3
MAX_USER_TEXT_EXCERPT = 80


def _now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "：", ":", "，", ",", "。", ".", "！", "!", "？", "?", "`", "*", "-", "_"):
        text = text.replace(token, "")
    return text


def _strip_case_prefix(text: str) -> str:
    cleaned = str(text or "").strip()
    cleaned = re.sub(r"^\s*(?:case\s*记录|记录\s*case|记(?:下|录)?\s*case|badcase\s*记录)\s*[:：,，-]*\s*", "", cleaned, flags=re.I)
    return cleaned.strip() or str(text or "").strip()


def _normalize_string_list(values: Any) -> list[str]:
    result: list[str] = []
    for item in list(values or []):
        text = str(item or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _clip_text(value: Any, max_len: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def _compact_rules(values: Any) -> list[str]:
    result: list[str] = []
    for item in _normalize_string_list(values):
        text = _clip_text(item, MAX_RULE_LEN)
        if text and text not in result:
            result.append(text)
    return result[:MAX_RULES_PER_ENTRY]


def _compact_tags(values: Any) -> list[str]:
    return _normalize_string_list(values)[:MAX_TAGS_PER_ENTRY]


def _compact_effects(values: Any) -> list[str]:
    return _normalize_string_list(values)[:MAX_EFFECTS_PER_ENTRY]


def _compact_scene_state(scene_state: Any) -> dict[str, Any]:
    if not isinstance(scene_state, dict):
        return {}

    result: dict[str, Any] = {}
    for key in ("screen", "phase", "floor", "character_id", "character_name", "event_name"):
        value = scene_state.get(key)
        if value not in (None, "", [], {}):
            result[key] = value

    metadata = scene_state.get("metadata")
    if isinstance(metadata, dict):
        compact_meta = {}
        for key in ("screen", "floor", "character_id", "character_name", "deck_size"):
            value = metadata.get(key)
            if value not in (None, "", [], {}):
                compact_meta[key] = value
        if compact_meta:
            result["metadata"] = compact_meta

    pending_choice = scene_state.get("pending_choice")
    if isinstance(pending_choice, dict):
        compact_choice = {}
        prompt = _clip_text(pending_choice.get("prompt", ""), 40)
        if prompt:
            compact_choice["prompt"] = prompt
        options = pending_choice.get("options")
        if isinstance(options, list):
            compact_choice["option_count"] = len(options)
        if compact_choice:
            result["pending_choice"] = compact_choice

    deck_summary = scene_state.get("deck_summary")
    if isinstance(deck_summary, dict):
        compact_deck = {}
        for key in ("total_cards", "unique_cards"):
            value = deck_summary.get(key)
            if value not in (None, "", [], {}):
                compact_deck[key] = value
        if compact_deck:
            result["deck_summary"] = compact_deck

    available_actions = scene_state.get("available_actions")
    if isinstance(available_actions, list):
        action_names = []
        for item in available_actions[:6]:
            if not isinstance(item, dict):
                continue
            action_name = str(item.get("action_name", "")).strip()
            if action_name and action_name not in action_names:
                action_names.append(action_name)
        if action_names:
            result["available_actions"] = action_names

    return result


def _compact_metadata(metadata: Any) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        return {}

    result: dict[str, Any] = {}
    for key in ("request_path", "restored_after_cleanup"):
        value = metadata.get(key)
        if value not in (None, "", [], {}):
            result[key] = value

    conflict_kinds = _normalize_string_list(metadata.get("conflict_kinds", []))
    if conflict_kinds:
        result["conflict_kinds"] = conflict_kinds[:3]

    scene_state = _compact_scene_state(metadata.get("scene_state"))
    if scene_state:
        result["scene_state"] = scene_state

    timestamp = _clip_text(metadata.get("timestamp", ""), 24)
    if timestamp:
        result["timestamp"] = timestamp

    return result


def _compact_record(item: dict[str, Any]) -> dict[str, Any]:
    record = {
        "id": str(item.get("id", "")).strip(),
        "timestamp": str(item.get("timestamp", "")).strip(),
        "source": str(item.get("source", "")).strip() or "unknown",
        "screen": str(item.get("screen", "")).strip().upper(),
        "summary": _clip_text(item.get("summary", ""), MAX_SUMMARY_LEN),
        "rules": _compact_rules(item.get("rules", [])),
        "tags": _compact_tags(item.get("tags", [])),
        "local_effects": _compact_effects(item.get("local_effects", [])),
    }
    excerpt = _clip_text(item.get("user_text_excerpt", ""), MAX_USER_TEXT_EXCERPT)
    if excerpt:
        record["user_text_excerpt"] = excerpt
    related_request_id = str(item.get("related_request_id", "")).strip()
    if related_request_id:
        record["related_request_id"] = related_request_id
    related_case_id = str(item.get("related_case_id", "")).strip()
    if related_case_id:
        record["related_case_id"] = related_case_id
    metadata = _compact_metadata(item.get("metadata"))
    if metadata:
        record["metadata"] = metadata
    return record


def _compact_rule(item: dict[str, Any]) -> dict[str, Any]:
    rule = {
        "id": str(item.get("id", "")).strip(),
        "updated_at": str(item.get("updated_at", "")).strip(),
        "source": str(item.get("source", "")).strip() or "unknown",
        "summary": _clip_text(item.get("summary", ""), MAX_SUMMARY_LEN),
        "rules": _compact_rules(item.get("rules", [])),
        "tags": _compact_tags(item.get("tags", [])),
        "local_effects": _compact_effects(item.get("local_effects", [])),
        "active": item.get("active") is not False,
    }
    related_record_id = str(item.get("related_record_id", "")).strip()
    if related_record_id:
        rule["related_record_id"] = related_record_id
    return rule


def _make_id(prefix: str, *parts: Any) -> str:
    digest = hashlib.md5("||".join(str(part or "").strip() for part in parts).encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _default_run_memory() -> dict[str, Any]:
    return {
        "updated_at": "",
        "case_records": [],
        "case_rules": [],
    }


def load_run_memory() -> dict[str, Any]:
    data = _default_run_memory()
    try:
        raw = RUN_MEMORY_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return data
    if not raw:
        return data
    try:
        loaded = json.loads(raw)
    except Exception:
        return data
    if not isinstance(loaded, dict):
        return data
    data.update(loaded)
    if not isinstance(data.get("case_records"), list):
        data["case_records"] = []
    if not isinstance(data.get("case_rules"), list):
        data["case_rules"] = []
    return data


def _render_case_digest(data: dict[str, Any]) -> str:
    lines = [
        "# Runtime Case Digest",
        "",
        f"Updated: {data.get('updated_at', '') or _now_text()}",
        "",
        "## Active Rules",
    ]

    case_rules = list(data.get("case_rules", []) or [])
    if not case_rules:
        lines.extend(["", "- No active case rules.", ""])
    else:
        for item in case_rules[-10:]:
            if not isinstance(item, dict):
                continue
            summary = str(item.get("summary", "")).strip()
            if not summary:
                continue
            source = str(item.get("source", "")).strip() or "unknown"
            lines.append("")
            lines.append(f"- [{source}] {summary}")
            rule = next(iter(_compact_rules(item.get("rules", []))), "")
            if rule and rule != summary:
                lines.append(f"  - {rule}")

    lines.extend(["", "## Recent Records"])
    case_records = list(data.get("case_records", []) or [])
    if not case_records:
        lines.extend(["", "- No recorded case events.", ""])
    else:
        for item in case_records[-10:]:
            if not isinstance(item, dict):
                continue
            summary = str(item.get("summary", "")).strip()
            if not summary:
                continue
            timestamp = str(item.get("timestamp", "")).strip()
            source = str(item.get("source", "")).strip() or "unknown"
            screen = str(item.get("screen", "")).strip()
            prefix = f"- {timestamp} [{source}]"
            if screen:
                prefix += f" ({screen})"
            lines.append(prefix + f" {summary}")

    return "\n".join(lines).rstrip() + "\n"


def save_run_memory(data: dict[str, Any]) -> None:
    payload = _default_run_memory()
    payload.update(data if isinstance(data, dict) else {})
    payload["updated_at"] = _now_text()
    payload["case_records"] = [
        _compact_record(item)
        for item in list(payload.get("case_records", []) or [])[-MAX_CASE_RECORDS:]
        if isinstance(item, dict)
    ]
    payload["case_rules"] = [
        _compact_rule(item)
        for item in list(payload.get("case_rules", []) or [])[-MAX_CASE_RULES:]
        if isinstance(item, dict)
    ]

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    RUN_MEMORY_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    CASE_DIGEST_FILE.write_text(_render_case_digest(payload), encoding="utf-8")


def _infer_tags(text: str, screen: str = "", tags: list[str] | None = None) -> list[str]:
    result = set(_normalize_string_list(tags))
    screen_key = str(screen or "").strip().upper()
    if screen_key in {"REWARD", "CARD_SELECTION"}:
        result.add("card_pick")
    elif screen_key == "MAP":
        result.update({"map", "route"})
    elif screen_key == "SHOP":
        result.update({"shop", "card_pick", "route"})
    elif screen_key == "EVENT":
        result.add("event")

    normalized = _normalize_text(text)
    raw_text = str(text or "")
    if any(token in normalized for token in ("aoe", "群伤", "范围")):
        result.add("card_pick")
    if any(token in raw_text for token in ("问号", "篝火", "商店", "路线", "地图")):
        result.update({"route", "map"})
    if "商店" in raw_text:
        result.add("shop")
    if any(token in raw_text for token in ("升级", "删牌", "选牌", "卡组")):
        result.add("card_pick")
    if any(token in raw_text for token in ("触发", "回复", "高置信", "badcase", "冲突")):
        result.add("system_behavior")
    return sorted(result)


def _source_tags(source: str) -> list[str]:
    mapping = {
        "ai_tool_record": ["ai_record"],
        "ai_dialog_case": ["ai_record"],
        "detector_case": ["detector_case"],
        "seed_user_case": ["user_record"],
        "user_case_record": ["user_record"],
    }
    return list(mapping.get(str(source or "").strip(), []))


def _infer_local_effects(text: str, tags: list[str] | None = None) -> list[str]:
    raw_text = str(text or "")
    normalized = _normalize_text(raw_text)
    tag_set = {str(tag).strip().lower() for tag in list(tags or []) if str(tag).strip()}
    effects: set[str] = set()

    if any(token in normalized for token in ("aoe", "群伤")):
        effects.add("prefer_aoe_when_missing")
    if any(token in raw_text for token in ("同名", "边际", "优先级下降", "已有耸肩", "重复")):
        effects.add("devalue_duplicate_noncore")
    if any(token in raw_text for token in ("当前卡组", "卡组情况", "短板", "先看卡组", "绑定当前卡组")):
        effects.add("bind_reason_to_deck_state")
    if "前期" in raw_text and any(token in raw_text for token in ("问号", "篝火", "小怪", "普通战斗")):
        effects.add("prefer_question_and_campfire_in_early_growth")
    if "商店" in raw_text and any(token in raw_text for token in ("200", "两百", "接近 200", "接近200")):
        effects.add("raise_shop_priority_near_200_gold")
    if "升级" in raw_text and any(token in raw_text for token in ("开局", "前期")) and any(token in raw_text for token in ("差", "下调", "降低")):
        effects.add("downgrade_opening_pure_upgrade_event")
    if "地图" in raw_text and any(token in raw_text for token in ("明确", "模糊", "触发", "路线规划", "自动选点")):
        effects.add("gate_map_route_on_explicit_intent")
    if any(token in raw_text for token in ("高置信结论", "本地高置信", "reply lock", "进入最终回复")):
        effects.add("prefer_local_high_confidence_reply_lock")
    if "system_behavior" in tag_set and "地图" in raw_text:
        effects.add("gate_map_route_on_explicit_intent")
    return sorted(effects)


def _extract_rule_lines(case_text: str, explicit_rules: list[str] | None = None) -> list[str]:
    if explicit_rules:
        return _normalize_string_list(explicit_rules)

    text = _strip_case_prefix(case_text)
    rules: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = re.sub(r"^\s*[-*]\s*", "", raw_line).strip()
        if not line:
            continue
        if line not in rules:
            rules.append(line)
    return rules[:6]


def append_case_record(
    *,
    source: str,
    summary: str,
    rules: list[str] | None = None,
    tags: list[str] | None = None,
    local_effects: list[str] | None = None,
    screen: str = "",
    user_text: str = "",
    related_request_id: str = "",
    related_case_id: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = load_run_memory()
    normalized_summary = _clip_text(summary, MAX_SUMMARY_LEN)
    normalized_rules = _compact_rules(rules)
    normalized_tags = _compact_tags(tags)
    normalized_effects = _compact_effects(local_effects)
    record_id = _make_id("record", source, normalized_summary, "|".join(normalized_rules), "|".join(normalized_tags))

    existing_records = list(data.get("case_records", []) or [])
    for item in existing_records:
        if not isinstance(item, dict):
            continue
        if str(item.get("id", "")).strip() != record_id:
            continue
        item["timestamp"] = _now_text()
        item["rules"] = _compact_rules(list(item.get("rules", [])) + normalized_rules)
        item["tags"] = _compact_tags(list(item.get("tags", [])) + normalized_tags)
        item["local_effects"] = _compact_effects(list(item.get("local_effects", [])) + normalized_effects)
        data["case_records"] = existing_records
        save_run_memory(data)
        return item

    record = {
        "id": record_id,
        "timestamp": _now_text(),
        "source": str(source or "").strip() or "unknown",
        "screen": str(screen or "").strip().upper(),
        "summary": normalized_summary,
        "rules": normalized_rules,
        "tags": normalized_tags,
        "local_effects": normalized_effects,
        "user_text_excerpt": _clip_text(user_text, MAX_USER_TEXT_EXCERPT),
        "related_request_id": str(related_request_id or "").strip(),
        "related_case_id": str(related_case_id or "").strip(),
        "metadata": _compact_metadata(metadata),
    }
    existing_records.append(record)
    data["case_records"] = existing_records
    save_run_memory(data)
    return record


def upsert_case_rule(
    *,
    source: str,
    summary: str,
    rules: list[str] | None = None,
    tags: list[str] | None = None,
    local_effects: list[str] | None = None,
    related_record_id: str = "",
) -> dict[str, Any]:
    data = load_run_memory()
    normalized_summary = _clip_text(summary, MAX_SUMMARY_LEN)
    normalized_rules = _compact_rules(rules)
    normalized_tags = _compact_tags(tags)
    normalized_effects = _compact_effects(local_effects)
    rule_id = _make_id("rule", normalized_summary)

    case_rules = list(data.get("case_rules", []) or [])
    for item in case_rules:
        if not isinstance(item, dict):
            continue
        if str(item.get("id", "")).strip() != rule_id:
            continue
        item["updated_at"] = _now_text()
        item["source"] = str(source or "").strip() or str(item.get("source", "")).strip() or "unknown"
        item["rules"] = _compact_rules(list(item.get("rules", [])) + normalized_rules)
        item["tags"] = _compact_tags(list(item.get("tags", [])) + normalized_tags)
        item["local_effects"] = _compact_effects(list(item.get("local_effects", [])) + normalized_effects)
        if related_record_id:
            item["related_record_id"] = related_record_id
        data["case_rules"] = case_rules
        save_run_memory(data)
        return item

    rule = {
        "id": rule_id,
        "updated_at": _now_text(),
        "source": str(source or "").strip() or "unknown",
        "summary": normalized_summary,
        "rules": normalized_rules,
        "tags": normalized_tags,
        "local_effects": normalized_effects,
        "related_record_id": str(related_record_id or "").strip(),
        "active": True,
    }
    case_rules.append(rule)
    data["case_rules"] = case_rules
    save_run_memory(data)
    return rule


def record_case(
    *,
    case_text: str,
    source: str,
    screen: str = "",
    user_text: str = "",
    tags: list[str] | None = None,
    rules: list[str] | None = None,
    promote_to_rule: bool = True,
    related_request_id: str = "",
    related_case_id: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cleaned = _strip_case_prefix(case_text)
    summary = cleaned.splitlines()[0].strip() if cleaned.splitlines() else cleaned
    summary = _clip_text(summary, MAX_SUMMARY_LEN)
    normalized_tags = _infer_tags(cleaned, screen=screen, tags=list(tags or []) + _source_tags(source))
    normalized_rules = _extract_rule_lines(cleaned, explicit_rules=rules)
    local_effects = _infer_local_effects("\n".join([cleaned] + normalized_rules), tags=normalized_tags)

    record = append_case_record(
        source=source,
        summary=summary,
        rules=normalized_rules,
        tags=normalized_tags,
        local_effects=local_effects,
        screen=screen,
        user_text=user_text or case_text,
        related_request_id=related_request_id,
        related_case_id=related_case_id,
        metadata=metadata,
    )

    rule = None
    if promote_to_rule:
        rule = upsert_case_rule(
            source=source,
            summary=summary,
            rules=normalized_rules,
            tags=normalized_tags,
            local_effects=local_effects,
            related_record_id=str(record.get("id", "")).strip(),
        )

    return {
        "record": record,
        "rule": rule,
        "local_effects": local_effects,
        "digest_path": str(CASE_DIGEST_FILE),
        "run_memory_path": str(RUN_MEMORY_FILE),
    }


def promote_detector_case(case_entry: dict[str, Any]) -> dict[str, Any]:
    screen = str(case_entry.get("screen", "")).strip().upper()
    summary = str(case_entry.get("summary", "")).strip()
    followups = _normalize_string_list(case_entry.get("suggested_followup", []))
    conflict_kinds = _normalize_string_list(case_entry.get("conflict_kinds", []))
    tags = _infer_tags(summary + "\n" + "\n".join(followups), screen=screen, tags=["detector_case", "system_behavior"])
    for kind in conflict_kinds:
        tags.append(kind)
    return record_case(
        case_text=summary or "detector_case",
        source="detector_case",
        screen=screen,
        user_text=str(case_entry.get("user_text", "")).strip(),
        tags=_normalize_string_list(tags),
        rules=followups,
        promote_to_rule=True,
        related_request_id=str(case_entry.get("request_id", "")).strip(),
        related_case_id=str(case_entry.get("case_id", "")).strip(),
        metadata={"conflict_kinds": conflict_kinds},
    )


def get_active_case_effects(expected_tags: set[str] | list[str] | tuple[str, ...] | None = None) -> set[str]:
    data = load_run_memory()
    requested = {str(tag).strip().lower() for tag in list(expected_tags or []) if str(tag).strip()}
    effects: set[str] = set()
    for item in list(data.get("case_rules", []) or []):
        if not isinstance(item, dict):
            continue
        if item.get("active") is False:
            continue
        tags = {str(tag).strip().lower() for tag in list(item.get("tags", []) or []) if str(tag).strip()}
        if requested and tags and not (requested & tags):
            continue
        for effect in list(item.get("local_effects", []) or []):
            effect_name = str(effect).strip()
            if effect_name:
                effects.add(effect_name)
    return effects
