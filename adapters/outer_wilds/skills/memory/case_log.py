from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

try:
    from ..core.adapter_paths import get_runtime_file
    from ..state.progress_state import get_progress_snapshot
except ImportError:
    from adapter_paths import get_runtime_file
    from progress_state import get_progress_snapshot


FILE_NAME = "case_log.json"
MAX_CASES = 200
DEFAULT_CASE_LOG = {
    "version": 2,
    "updated_at": "",
    "cases": [],
    "auto_log_state": {
        "last_auto_logged_at": "",
        "recent_signatures": {},
    },
}
AUTO_CASE_COOLDOWN_SECONDS = 20 * 60
AUTO_CASE_SIGNATURE_TTL_SECONDS = 7 * 24 * 60 * 60
MAX_AUTO_SIGNATURES = 120
MIN_AUTO_CASE_TEXT_CHARS = 3
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{1,4}|[a-zA-Z0-9_]+")
WHITESPACE_RE = re.compile(r"\s+")
SHORT_LOCATION_QUERY_PATTERNS = (
    "这是哪",
    "这里是哪",
    "到哪了",
    "在哪呢",
    "在哪啊",
    "where am i",
    "where is this",
)
STOPWORDS = {
    "我",
    "你",
    "他",
    "她",
    "它",
    "我们",
    "你们",
    "这里",
    "那里",
    "这个",
    "那个",
    "一下",
    "一下子",
    "现在",
    "然后",
    "就是",
    "已经",
    "还是",
    "and",
    "the",
    "this",
    "that",
    "what",
    "where",
    "when",
    "help",
}
HELP_REQUEST_PATTERNS = (
    "怎么",
    "如何",
    "怎么办",
    "去哪里",
    "去哪",
    "这是哪里",
    "我在哪里",
    "我在哪",
    "现在我在哪里",
    "现在我在哪",
    "在哪",
    "在哪里",
    "下一步",
    "卡住",
    "不会",
    "不懂",
    "看不懂",
    "什么意思",
    "是什么",
    "干什么",
    "有什么用",
    "有啥用",
    "怎么用",
    "作用",
    "用途",
    "接下来",
    "然后呢",
    "怎么走",
    "怎么过去",
    "怎么进去",
    "怎么出去",
    "怎么开",
    "怎么拿",
    "怎么解",
    "怎么避开",
    "怎么躲",
    "找不到",
    "进不去",
    "过不去",
    "打不开",
    "没反应",
    "该不该",
    "要不要",
    "能不能",
    "可不可以",
    "安全吗",
    "危险吗",
    "会不会",
    "靠近",
    "进去吗",
    "碰它吗",
    "帮我",
    "提示",
    "直接给",
    "直接给下一步",
    "直接给路线",
    "直接告诉我",
    "别绕",
    "省时间",
    "我想省时间",
    "快一点",
    "直接点",
    "hint",
    "stuck",
    "where next",
    "what now",
    "should i",
    "can i",
    "is it safe",
    "where am i",
    "what is this",
    "what does this do",
    "how do i use this",
    "what should i do",
    "what should i do next",
)
VISUAL_HELP_PATTERNS = (
    "你看这个",
    "看这个",
    "你看这",
    "看这",
    "这个守卫",
    "鹿角守卫",
    "这个鹿角",
    "这个警钟",
    "这个家伙",
)
HELP_REQUEST_INTENT_TOKENS = (
    "哪里",
    "在哪",
    "去哪",
    "去哪里",
    "接下来",
    "然后呢",
    "下一步",
    "直接给",
    "直接路线",
    "直接说",
    "省时间",
    "快一点",
    "怎么走",
    "怎么过去",
    "怎么进去",
    "怎么出去",
    "怎么开",
    "怎么拿",
    "怎么用",
    "怎么解",
    "怎么避开",
    "怎么躲",
    "是什么",
    "什么意思",
    "干什么",
    "有什么用",
    "作用",
    "用途",
    "有啥用",
    "该不该",
    "要不要",
    "能不能",
    "可不可以",
    "安全吗",
    "危险吗",
    "会不会",
    "能过去吗",
    "进得去",
    "进不去",
    "过不去",
    "打不开",
    "没反应",
    "找不到",
    "靠近",
    "进去吗",
    "碰它吗",
    "where",
    "where next",
    "what is",
    "what does",
    "what now",
    "how do",
    "how to",
    "should i",
    "can i",
    "safe",
    "stuck",
)
QUESTION_ENDING_TOKENS = ("?", "？", "吗", "呢", "么", "嘛")
CASUAL_CHAT_PATTERNS = (
    "你在吗",
    "还在吗",
    "在吗",
    "你好",
    "hello",
    "hi",
    "早上好",
    "晚上好",
    "谢谢",
)
SCENE_RULES = (
    {
        "scene": "quantum_moon",
        "tokens": ("quantum moon", "量子月亮", "量子月", "solanum", "索拉纳姆"),
        "tags": ("quantum", "moon", "late_game"),
    },
    {
        "scene": "ash_twin_project",
        "tokens": (
            "ash twin",
            "灰烬双星",
            "ash twin project",
            "atp",
            "warp tower",
            "传送塔",
            "high energy lab",
            "高能实验室",
            "sun station",
            "太阳站",
        ),
        "tags": ("warp", "timing", "project_thread"),
    },
    {
        "scene": "vessel_route",
        "tokens": (
            "vessel",
            "dark bramble",
            "黑棘星",
            "逃生舱",
            "escape pod",
            "eye coordinates",
            "坐标",
        ),
        "tags": ("endgame", "route", "vessel"),
    },
    {
        "scene": "signals_and_travelers",
        "tokens": (
            "signal scope",
            "signalscope",
            "信号望远镜",
            "traveler",
            "旅行者",
            "esker",
            "riebeck",
            "chert",
            "gabbro",
            "feldspar",
        ),
        "tags": ("signals", "traveler"),
    },
    {
        "scene": "nomai_ruins",
        "tokens": ("translator", "翻译器", "nomai", "诺麦", "遗迹", "文字"),
        "tags": ("nomai", "translation", "ruins"),
    },
    {
        "scene": "ghost_matter",
        "tokens": ("ghost matter", "幽灵物质"),
        "tags": ("hazard", "ghost_matter"),
    },
    {
        "scene": "dlc_stranger",
        "tokens": (
            "stranger",
            "the stranger",
            "echoes",
            "陌生人",
            "星际异客",
            "reel",
            "幻灯片",
            "artifact",
            "遗物",
            "文物",
            "提灯",
            "打着灯",
            "绿火",
            "篝火",
            "dream",
            "梦境",
            "梦里",
            "木筏",
            "暗河",
            "警钟",
            "守卫",
            "鹿角守卫",
            "星光海湾",
        ),
        "tags": ("dlc", "stranger", "dream"),
    },
    {
        "scene": "brittle_hollow",
        "tokens": ("brittle hollow", "脆空星"),
        "tags": ("planet", "brittle_hollow"),
    },
    {
        "scene": "giants_deep",
        "tokens": ("giant's deep", "giants deep", "深巨星"),
        "tags": ("planet", "giants_deep"),
    },
    {
        "scene": "ember_twin",
        "tokens": ("ember twin", "余烬双星"),
        "tags": ("planet", "ember_twin"),
    },
    {
        "scene": "timber_hearth",
        "tokens": ("timber hearth", "木炉星"),
        "tags": ("planet", "timber_hearth"),
    },
)
DIRECT_RESPONSE_MARKERS = (
    "1.",
    "2.",
    "step",
    "first",
    "then",
    "然后",
    "接着",
    "步骤",
    "第一步",
)
HINT_RESPONSE_MARKERS = (
    "hint",
    "提示",
    "留意",
    "试着",
    "可以先",
    "先观察",
)
CLARIFY_RESPONSE_MARKERS = (
    "你周围",
    "你看到",
    "你看到了什么",
    "告诉我",
    "描述一下",
    "是在",
    "还是",
)
UNCERTAIN_RESPONSE_MARKERS = (
    "不确定",
    "我不知道",
    "看不到",
    "need more context",
    "need a screenshot",
    "not enough context",
)


def get_case_log_path(adapter_dir: str = "") -> str:
    return get_runtime_file(FILE_NAME, adapter_dir)


def _load_case_log(path: str) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists():
        return json.loads(json.dumps(DEFAULT_CASE_LOG))

    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(DEFAULT_CASE_LOG))

    if not isinstance(data, dict):
        return json.loads(json.dumps(DEFAULT_CASE_LOG))
    if not isinstance(data.get("cases"), list):
        data["cases"] = []
    if "version" not in data:
        data["version"] = 1
    if "updated_at" not in data:
        data["updated_at"] = ""
    auto_log_state = data.get("auto_log_state", {})
    if not isinstance(auto_log_state, dict):
        auto_log_state = {}
    recent_signatures = auto_log_state.get("recent_signatures", {})
    if not isinstance(recent_signatures, dict):
        recent_signatures = {}
    cleaned_signatures: dict[str, float] = {}
    for key, value in recent_signatures.items():
        try:
            cleaned_signatures[str(key)] = float(value)
        except Exception:
            continue
    data["auto_log_state"] = {
        "last_auto_logged_at": str(auto_log_state.get("last_auto_logged_at", "")).strip(),
        "recent_signatures": cleaned_signatures,
    }
    return data


def load_case_log(adapter_dir: str = "") -> dict[str, Any]:
    return _load_case_log(get_case_log_path(adapter_dir))


def save_case_log(data: dict[str, Any], adapter_dir: str = "") -> None:
    path = Path(get_case_log_path(adapter_dir))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)


def _normalize_text(text: str) -> str:
    return WHITESPACE_RE.sub(" ", str(text or "").strip().lower())


def _clip_text(text: str, limit: int = 160) -> str:
    clean_text = str(text or "").strip().replace("\n", " ")
    if len(clean_text) <= limit:
        return clean_text
    return clean_text[:limit].rstrip() + "..."


def _ensure_auto_log_state(data: dict[str, Any]) -> dict[str, Any]:
    state = data.setdefault("auto_log_state", {})
    if not isinstance(state, dict):
        state = {}
        data["auto_log_state"] = state
    recent_signatures = state.get("recent_signatures", {})
    if not isinstance(recent_signatures, dict):
        recent_signatures = {}
    cleaned: dict[str, float] = {}
    for key, value in recent_signatures.items():
        try:
            cleaned[str(key)] = float(value)
        except Exception:
            continue
    state["recent_signatures"] = cleaned
    state["last_auto_logged_at"] = str(state.get("last_auto_logged_at", "")).strip()
    return state


def _prune_recent_signatures(state: dict[str, Any], now: float) -> None:
    recent_signatures = state.setdefault("recent_signatures", {})
    valid_items = [
        (signature, timestamp)
        for signature, timestamp in recent_signatures.items()
        if now - float(timestamp) <= AUTO_CASE_SIGNATURE_TTL_SECONDS
    ]
    valid_items.sort(key=lambda item: item[1], reverse=True)
    state["recent_signatures"] = {
        signature: timestamp for signature, timestamp in valid_items[:MAX_AUTO_SIGNATURES]
    }


def _top_need_types(cases: list[dict[str, Any]], limit: int = 3) -> list[str]:
    counts: dict[str, int] = {}
    for case in cases:
        need_type = str(case.get("player_need_type", "")).strip()
        if not need_type:
            continue
        counts[need_type] = counts.get(need_type, 0) + 1
    return [item for item, _count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]]


def _tokenize(text: str) -> set[str]:
    tokens = {
        token.lower()
        for token in TOKEN_RE.findall(text or "")
        if len(token.strip()) >= 1 and token.lower() not in STOPWORDS
    }
    return tokens


def _join_case_text(case: dict[str, Any]) -> str:
    fields = (
        "progress_segment",
        "scene_guess",
        "player_question",
        "player_need_type",
        "ai_response_type",
        "missing_knowledge",
        "followup_needed",
        "spoiler_level",
        "note",
    )
    return " ".join(str(case.get(field, "")).strip() for field in fields)


def _score_case(
    case: dict[str, Any],
    *,
    query: str,
    progress_segment: str,
    scene_guess: str,
    player_need_type: str,
) -> int:
    score = 0
    if progress_segment and str(case.get("progress_segment", "")).strip() == progress_segment.strip():
        score += 5
    if scene_guess:
        case_scene = str(case.get("scene_guess", "")).strip().lower()
        query_scene = scene_guess.strip().lower()
        if case_scene == query_scene:
            score += 5
        elif case_scene and query_scene and (case_scene in query_scene or query_scene in case_scene):
            score += 3
    if player_need_type and str(case.get("player_need_type", "")).strip() == player_need_type.strip():
        score += 4

    query_tokens = _tokenize(query)
    case_tokens = _tokenize(_join_case_text(case))
    overlap = len(query_tokens & case_tokens)
    score += min(overlap, 5)

    if bool(case.get("resolved")):
        score += 1
    return score


def _infer_help_request_type(user_text: str) -> str:
    lowered = (user_text or "").strip().lower()
    if not lowered:
        return "none"
    if any(
        keyword in lowered
        for keyword in (
            "哪里",
            "在哪",
            "这是哪",
            "这里是哪",
            "到哪了",
            "我在哪",
            "去哪里",
            "去哪",
            "接下来",
            "然后呢",
            "where",
            "where next",
            "next",
            "路",
            "路线",
            "入口",
            "出口",
        )
    ):
        return "navigation"
    if any(
        keyword in lowered
        for keyword in (
            "干什么",
            "有什么用",
            "怎么用",
            "用法",
            "作用",
            "用途",
            "有啥用",
            "artifact",
            "遗物",
            "文物",
            "提灯",
            "警钟",
        )
    ):
        return "mechanic_explanation"
    if any(
        keyword in lowered
        for keyword in (
            "该不该",
            "要不要",
            "能不能",
            "可不可以",
            "should i",
            "can i",
            "safe",
            "安全吗",
            "危险吗",
            "会不会",
            "能过去",
            "可以过去",
            "靠近",
            "进去",
            "碰它",
            "打着灯",
            "守卫",
            "警钟",
            "鹿角",
        )
    ):
        return "risk_check"
    if any(keyword in lowered for keyword in ("什么意思", "是什么", "lore", "背景", "设定", "谁", "why")):
        return "lore_explanation"
    if any(
        keyword in lowered
        for keyword in (
            "提示",
            "怎么",
            "如何",
            "怎么办",
            "怎么过去",
            "怎么进去",
            "怎么出去",
            "怎么开",
            "怎么拿",
            "怎么解",
            "怎么避开",
            "怎么躲",
            "stuck",
            "卡住",
            "不会",
            "进不去",
            "过不去",
            "打不开",
            "没反应",
            "找不到",
        )
    ):
        return "stuck_hint"
    return "generic_help"


def infer_help_request_type(user_text: str) -> str:
    return _infer_help_request_type(user_text)


def _contains_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in text for pattern in patterns)


def is_help_request(user_text: str) -> bool:
    lowered = (user_text or "").strip().lower()
    if not lowered:
        return False
    if _contains_any(lowered, CASUAL_CHAT_PATTERNS):
        return False
    if _contains_any(lowered, VISUAL_HELP_PATTERNS):
        return True
    if _contains_any(lowered, HELP_REQUEST_PATTERNS):
        return True

    has_question_shape = _contains_any(lowered, QUESTION_ENDING_TOKENS)
    if not has_question_shape:
        return False

    return _contains_any(lowered, HELP_REQUEST_INTENT_TOKENS)


def is_case_candidate_turn(user_text: str) -> bool:
    lowered = _normalize_text(user_text)
    if not lowered:
        return False
    if _contains_any(lowered, CASUAL_CHAT_PATTERNS):
        return False
    if not re.search(r"[\u4e00-\u9fffa-z0-9]", lowered):
        return False
    if len(lowered) < MIN_AUTO_CASE_TEXT_CHARS and not _contains_any(lowered, SHORT_LOCATION_QUERY_PATTERNS):
        return False
    if _contains_any(lowered, VISUAL_HELP_PATTERNS):
        return True
    if is_help_request(lowered):
        return True
    if _contains_any(lowered, SHORT_LOCATION_QUERY_PATTERNS):
        return True
    if _contains_any(lowered, QUESTION_ENDING_TOKENS):
        return True
    return False


def infer_scene_context(
    user_text: str,
    *,
    progress_segment: str = "",
    dlc_segment: str = "",
) -> dict[str, Any]:
    lowered = _normalize_text(user_text)
    matched_rules = [rule for rule in SCENE_RULES if any(token in lowered for token in rule["tokens"])]
    scene_tags: list[str] = []
    for rule in matched_rules:
        for tag in rule.get("tags", ()):
            if tag not in scene_tags:
                scene_tags.append(str(tag))

    if matched_rules:
        return {
            "scene_guess": str(matched_rules[0]["scene"]),
            "scene_tags": ",".join(scene_tags),
            "specificity": "scene",
        }

    if dlc_segment and dlc_segment not in {"", "unknown", "dlc_unseen"} and any(
        token in lowered for token in ("梦境", "陌生人", "dlc", "stranger", "echoes")
    ):
        return {
            "scene_guess": f"segment:{dlc_segment}",
            "scene_tags": "dlc,segment",
            "specificity": "segment",
        }

    if progress_segment and progress_segment != "unknown":
        return {
            "scene_guess": f"segment:{progress_segment}",
            "scene_tags": "segment",
            "specificity": "segment",
        }

    return {
        "scene_guess": "",
        "scene_tags": "",
        "specificity": "unknown",
    }


def _infer_ai_response_type(
    assistant_reply: str,
    *,
    spoiler_level: str = "",
    player_need_type: str = "",
) -> str:
    lowered = _normalize_text(assistant_reply)
    if not lowered:
        return "empty_reply"
    if any(marker in lowered for marker in CLARIFY_RESPONSE_MARKERS) and any(symbol in assistant_reply for symbol in ("?", "？")):
        return "clarification_request"
    if player_need_type == "lore_explanation":
        return "lore_explanation"
    if player_need_type == "mechanic_explanation":
        return "mechanic_explanation"
    if player_need_type == "risk_check":
        return "risk_guidance"
    if spoiler_level == "explicit":
        return "direct_solution"
    if any(marker in lowered for marker in DIRECT_RESPONSE_MARKERS):
        return "step_by_step"
    if any(marker in lowered for marker in HINT_RESPONSE_MARKERS):
        return "hint_guidance"
    if player_need_type == "navigation":
        return "route_guidance"
    return "short_guidance"


def _infer_missing_knowledge(
    *,
    player_need_type: str,
    scene_guess: str,
    scene_tags: str,
) -> str:
    tags = {item.strip() for item in scene_tags.split(",") if item.strip()}
    if "quantum" in tags:
        return "The player was missing a quantum-rule connection for the current scene."
    if scene_guess == "ash_twin_project":
        return "The player was missing a timing or warp-chain understanding."
    if scene_guess == "vessel_route":
        return "The player was missing a route chain for the endgame thread."
    if scene_guess == "signals_and_travelers":
        return "The player needed help connecting traveler or signal clues."
    if player_need_type == "navigation":
        return "The player needed a clearer next destination or route."
    if player_need_type == "mechanic_explanation":
        return "The player needed to understand what an observed item or interaction is used for."
    if player_need_type == "risk_check":
        return "The player needed a safety, stealth, or approach judgment for the current encounter."
    if player_need_type == "lore_explanation":
        return "The player needed the meaning behind an observed clue or text."
    if player_need_type == "stuck_hint":
        return "The player was missing one key rule, clue, or interaction."
    return "The player needed concrete scene-level guidance."


def infer_missing_knowledge(
    *,
    player_need_type: str,
    scene_guess: str,
    scene_tags: str,
) -> str:
    return _infer_missing_knowledge(
        player_need_type=player_need_type,
        scene_guess=scene_guess,
        scene_tags=scene_tags,
    )


def _infer_followup_needed(
    *,
    resolved: bool,
    specificity: str,
    scene_guess: str,
) -> str:
    if not resolved:
        return "Need more scene detail or screenshot context on the next similar request."
    if specificity != "scene":
        return f"Refine this segment-level case into a concrete sub-scene when more data appears: {scene_guess or 'unknown'}."
    return ""


def _infer_case_resolved(assistant_reply: str) -> bool:
    lowered = _normalize_text(assistant_reply)
    if not lowered:
        return False
    return not any(marker in lowered for marker in UNCERTAIN_RESPONSE_MARKERS)


def _build_case_signature(
    *,
    progress_segment: str,
    scene_guess: str,
    player_need_type: str,
    player_question: str,
) -> str:
    signature_source = "|".join(
        [
            progress_segment.strip(),
            scene_guess.strip(),
            player_need_type.strip(),
            " ".join(sorted(_tokenize(player_question)))[:120],
        ]
    )
    return hashlib.sha1(signature_source.encode("utf-8")).hexdigest()


def _append_case_entry(data: dict[str, Any], entry: dict[str, Any]) -> str:
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    case_id = f"case-{int(time.time() * 1000)}"
    case_entry = {
        "id": case_id,
        "timestamp": timestamp,
        "progress_segment": str(entry.get("progress_segment", "")).strip(),
        "scene_guess": str(entry.get("scene_guess", "")).strip(),
        "player_question": str(entry.get("player_question", "")).strip(),
        "player_need_type": str(entry.get("player_need_type", "")).strip(),
        "ai_response_type": str(entry.get("ai_response_type", "")).strip(),
        "missing_knowledge": str(entry.get("missing_knowledge", "")).strip(),
        "resolved": bool(entry.get("resolved")),
        "followup_needed": str(entry.get("followup_needed", "")).strip(),
        "spoiler_level": str(entry.get("spoiler_level", "")).strip(),
        "note": str(entry.get("note", "")).strip(),
        "used_wiki_topics": str(entry.get("used_wiki_topics", "")).strip(),
        "scene_tags": str(entry.get("scene_tags", "")).strip(),
        "source": str(entry.get("source", "manual")).strip() or "manual",
    }
    data.setdefault("cases", []).append(case_entry)
    data["cases"] = data["cases"][-MAX_CASES:]
    data["updated_at"] = timestamp
    return case_id


def format_case_log_summary(data: dict[str, Any], recent_limit: int = 3) -> str:
    cases = [case for case in data.get("cases", []) if isinstance(case, dict)]
    unresolved = [case for case in cases if not bool(case.get("resolved"))]
    top_need_types = _top_need_types(cases)

    lines = [
        "Case memory:",
        f"- total_cases={len(cases)} | unresolved={len(unresolved)}",
    ]
    if top_need_types:
        lines.append(f"- common_help_patterns={' / '.join(top_need_types)}")

    for case in cases[-recent_limit:]:
        question = str(case.get("player_question", "")).strip().replace("\n", " ")
        if len(question) > 40:
            question = question[:40].rstrip() + "..."
        lines.append(
            "- recent_case="
            f"{case.get('progress_segment', 'unknown')} | {case.get('scene_guess', 'unknown')} | "
            f"{case.get('player_need_type', 'unknown')} | {question or 'no_question'}"
        )
    return "\n".join(lines)


def _summarize_missing_knowledge(cases: list[dict[str, Any]], limit: int = 3) -> list[str]:
    counts: dict[str, int] = {}
    for case in cases:
        text = str(case.get("missing_knowledge", "")).strip()
        if not text:
            continue
        counts[text] = counts.get(text, 0) + 1
    return [item for item, _count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]]


def read_case_log(view: str = "summary", adapter_dir: str = "", **_kwargs) -> str:
    data = load_case_log(adapter_dir)
    if view == "all":
        return json.dumps(data, ensure_ascii=False, indent=2)
    return format_case_log_summary(data)


def query_case_recall(
    query: str = "",
    progress_segment: str = "",
    scene_guess: str = "",
    player_need_type: str = "",
    limit: int = 3,
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    data = load_case_log(adapter_dir)
    cases = [case for case in data.get("cases", []) if isinstance(case, dict)]
    effective_need_type = player_need_type.strip() or _infer_help_request_type(query)
    scored_cases: list[tuple[int, dict[str, Any]]] = []
    for case in cases:
        score = _score_case(
            case,
            query=query,
            progress_segment=progress_segment,
            scene_guess=scene_guess,
            player_need_type=effective_need_type,
        )
        if score > 0:
            scored_cases.append((score, case))

    scored_cases.sort(key=lambda item: (-item[0], str(item[1].get("timestamp", ""))), reverse=False)
    top_cases = [case for _score, case in scored_cases[: max(1, min(limit, 5))]]
    if not top_cases:
        return "No similar case was found."

    common_missing = _summarize_missing_knowledge(top_cases)
    lines = ["Similar cases:"]
    if effective_need_type and effective_need_type != "none":
        lines.append(f"- inferred_need_type={effective_need_type}")
    if common_missing:
        lines.append("- common_missing_knowledge=" + " / ".join(common_missing))
    for score, case in scored_cases[: max(1, min(limit, 5))]:
        question = str(case.get("player_question", "")).strip().replace("\n", " ")
        if len(question) > 50:
            question = question[:50].rstrip() + "..."
        lines.append(
            "- "
            f"score={score} | {case.get('progress_segment', 'unknown')} | {case.get('scene_guess', 'unknown')} | "
            f"{case.get('player_need_type', 'unknown')} | resolved={bool(case.get('resolved'))} | "
            f"question={question or 'no_question'}"
        )
        missing = str(case.get("missing_knowledge", "")).strip()
        followup = str(case.get("followup_needed", "")).strip()
        if missing:
            lines.append(f"  missing_knowledge={missing}")
        if followup:
            lines.append(f"  followup_needed={followup}")
    return "\n".join(lines)


def _fallback_ai_response_type(player_need_type: str) -> str:
    lowered = str(player_need_type or "").strip().lower()
    if lowered == "navigation":
        return "route_guidance"
    if lowered == "lore_explanation":
        return "lore_explanation"
    if lowered == "mechanic_explanation":
        return "mechanic_explanation"
    if lowered == "risk_check":
        return "risk_guidance"
    if lowered == "stuck_hint":
        return "hint_guidance"
    return "short_guidance"


def append_case_log(
    progress_segment: str = "",
    scene_guess: str = "",
    player_question: str = "",
    player_need_type: str = "",
    ai_response_type: str = "",
    missing_knowledge: str = "",
    resolved: bool = False,
    followup_needed: str = "",
    spoiler_level: str = "",
    note: str = "",
    used_wiki_topics: str = "",
    scene_tags: str = "",
    source: str = "manual",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    inferred_flags: list[str] = []
    clean_question = str(player_question or "").strip() or str(_kwargs.get("user_text", "") or "").strip()
    if clean_question and not str(player_question or "").strip():
        inferred_flags.append("player_question")

    snapshot = get_progress_snapshot(save_dir=save_dir)
    snapshot_progress = "unknown"
    snapshot_dlc = ""
    if snapshot.get("available"):
        snapshot_progress = str(snapshot.get("primary_segment", {}).get("key", "")).strip() or "unknown"
        snapshot_dlc = str(snapshot.get("dlc_segment", {}).get("key", "")).strip()

    effective_progress_segment = str(progress_segment or "").strip() or snapshot_progress
    if effective_progress_segment and not str(progress_segment or "").strip():
        inferred_flags.append("progress_segment")

    scene_context = infer_scene_context(
        clean_question,
        progress_segment=effective_progress_segment,
        dlc_segment=snapshot_dlc,
    )
    effective_scene_guess = str(scene_guess or "").strip() or str(scene_context.get("scene_guess", "")).strip()
    effective_scene_tags = str(scene_tags or "").strip() or str(scene_context.get("scene_tags", "")).strip()
    specificity = str(scene_context.get("specificity", "unknown")).strip() or "unknown"
    if effective_scene_guess and not str(scene_guess or "").strip():
        inferred_flags.append("scene_guess")
    if effective_scene_tags and not str(scene_tags or "").strip():
        inferred_flags.append("scene_tags")

    effective_need_type = str(player_need_type or "").strip() or _infer_help_request_type(clean_question)
    if effective_need_type and not str(player_need_type or "").strip():
        inferred_flags.append("player_need_type")

    effective_ai_response_type = str(ai_response_type or "").strip() or _fallback_ai_response_type(effective_need_type)
    if effective_ai_response_type and not str(ai_response_type or "").strip():
        inferred_flags.append("ai_response_type")

    effective_missing_knowledge = str(missing_knowledge or "").strip()
    if not effective_missing_knowledge:
        effective_missing_knowledge = _infer_missing_knowledge(
            player_need_type=effective_need_type,
            scene_guess=effective_scene_guess,
            scene_tags=effective_scene_tags,
        )
        if effective_missing_knowledge:
            inferred_flags.append("missing_knowledge")

    effective_followup_needed = str(followup_needed or "").strip()
    if not effective_followup_needed:
        effective_followup_needed = _infer_followup_needed(
            resolved=bool(resolved),
            specificity=specificity,
            scene_guess=effective_scene_guess,
        )
        if effective_followup_needed:
            inferred_flags.append("followup_needed")

    effective_note = str(note or "").strip()
    if inferred_flags:
        fallback_note = "manual_fallback_fields:" + ",".join(sorted(set(inferred_flags)))
        effective_note = f"{effective_note} | {fallback_note}".strip(" |") if effective_note else fallback_note

    if not clean_question:
        return "Skipped case log: missing player question."

    data = load_case_log(adapter_dir)
    case_id = _append_case_entry(
        data,
        {
            "progress_segment": effective_progress_segment,
            "scene_guess": effective_scene_guess or f"segment:{effective_progress_segment}",
            "player_question": clean_question,
            "player_need_type": effective_need_type,
            "ai_response_type": effective_ai_response_type,
            "missing_knowledge": effective_missing_knowledge,
            "resolved": resolved,
            "followup_needed": effective_followup_needed,
            "spoiler_level": spoiler_level,
            "note": effective_note,
            "used_wiki_topics": used_wiki_topics,
            "scene_tags": effective_scene_tags,
            "source": source,
        },
    )
    save_case_log(data, adapter_dir)
    return f"Saved case log entry {case_id}."


def auto_append_case_from_turn(
    user_text: str,
    assistant_reply: str,
    tool_names: list[str] | None = None,
    save_dir: str = "",
    adapter_dir: str = "",
    spoiler_level: str = "",
    interaction_mode: str = "",
    fast_path: bool = False,
    **_kwargs,
) -> str:
    clean_user_text = str(user_text or "").strip()
    clean_reply = str(assistant_reply or "").strip()
    used_tool_names = [str(item).strip() for item in (tool_names or []) if str(item).strip()]

    if "append_case_log" in used_tool_names:
        return "Skipped auto case log: model already wrote a case."
    if not is_case_candidate_turn(clean_user_text):
        return "Skipped auto case log: not a case candidate turn."
    if not clean_reply:
        return "Skipped auto case log: empty assistant reply."

    snapshot = get_progress_snapshot(save_dir=save_dir)
    progress_segment = "unknown"
    dlc_segment = ""
    if snapshot.get("available"):
        progress_segment = str(snapshot.get("primary_segment", {}).get("key", "")).strip() or "unknown"
        dlc_segment = str(snapshot.get("dlc_segment", {}).get("key", "")).strip()

    player_need_type = _infer_help_request_type(clean_user_text)
    scene_context = infer_scene_context(
        clean_user_text,
        progress_segment=progress_segment,
        dlc_segment=dlc_segment,
    )
    scene_guess = str(scene_context.get("scene_guess", "")).strip()
    scene_tags = str(scene_context.get("scene_tags", "")).strip()
    specificity = str(scene_context.get("specificity", "unknown")).strip()
    if not scene_guess:
        scene_guess = f"segment:{progress_segment}" if progress_segment and progress_segment != "unknown" else "unknown_scene"
        scene_tags = scene_tags or "segment"
        specificity = specificity if specificity != "unknown" else "segment"

    data = load_case_log(adapter_dir)
    auto_log_state = _ensure_auto_log_state(data)
    now = time.time()
    _prune_recent_signatures(auto_log_state, now)

    signature = _build_case_signature(
        progress_segment=progress_segment,
        scene_guess=scene_guess,
        player_need_type=player_need_type,
        player_question=clean_user_text,
    )
    recent_signatures = auto_log_state.setdefault("recent_signatures", {})
    last_seen = float(recent_signatures.get(signature, 0.0) or 0.0)
    if now - last_seen < AUTO_CASE_COOLDOWN_SECONDS:
        return "Skipped auto case log: duplicate case cooldown."

    resolved = _infer_case_resolved(clean_reply)
    ai_response_type = _infer_ai_response_type(
        clean_reply,
        spoiler_level=spoiler_level,
        player_need_type=player_need_type,
    )
    missing_knowledge = _infer_missing_knowledge(
        player_need_type=player_need_type,
        scene_guess=scene_guess,
        scene_tags=scene_tags,
    )
    followup_needed = _infer_followup_needed(
        resolved=resolved,
        specificity=specificity,
        scene_guess=scene_guess,
    )

    note_parts = ["auto_logged"]
    if interaction_mode:
        note_parts.append(f"mode:{interaction_mode}")
    if fast_path:
        note_parts.append("fast_path")
    non_logging_tools = sorted({name for name in used_tool_names if name != "append_case_log"})
    if non_logging_tools:
        note_parts.append("tools:" + ",".join(non_logging_tools))

    used_wiki_topics = "tool:search_ow_wiki" if "search_ow_wiki" in used_tool_names else ""
    case_id = _append_case_entry(
        data,
        {
            "progress_segment": progress_segment,
            "scene_guess": scene_guess,
            "player_question": _clip_text(clean_user_text, 220),
            "player_need_type": player_need_type,
            "ai_response_type": ai_response_type,
            "missing_knowledge": missing_knowledge,
            "resolved": resolved,
            "followup_needed": followup_needed,
            "spoiler_level": spoiler_level,
            "note": " | ".join(note_parts),
            "used_wiki_topics": used_wiki_topics,
            "scene_tags": scene_tags,
            "source": "auto",
        },
    )
    recent_signatures[signature] = round(now, 1)
    auto_log_state["last_auto_logged_at"] = data.get("updated_at", "")
    save_case_log(data, adapter_dir)
    return f"Saved auto case log entry {case_id}."
