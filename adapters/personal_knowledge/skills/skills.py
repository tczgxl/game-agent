from __future__ import annotations

import os
import sys
import time
from pathlib import Path


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADAPTER_DIR = os.path.dirname(CURRENT_DIR)
PROJECT_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))

for path in (CURRENT_DIR, ADAPTER_DIR, PROJECT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from knowledge_store import (
    ensure_follow_up_question,
    format_state_brief,
    load_state,
    save_state,
    scan_library_metrics,
    select_next_question,
    state_snapshot,
    update_state_from_assistant_reply,
    update_state_from_user_message,
)
from library_tools import (
    append_exchange_to_library,
    build_library_browser_payload,
    build_structured_knowledge_from_exchange,
    rebuild_library_index,
    save_source_to_library,
    scan_library_health,
    search_library,
    upgrade_library_structure,
)
from guide_library import prepare_local_first_guide as _prepare_local_first_guide
from knowledge_upgrade import upgrade_knowledge_library_from_bilibili as _upgrade_knowledge_library_from_bilibili
from video_reader import looks_like_video_request, read_video_page
from webpage_reader import (
    build_webpage_tool_result,
    extract_url_from_image,
    extract_url_from_text,
    fetch_webpage,
    looks_like_webpage_request,
    save_webpage_cache,
    try_read_current_browser_page,
)


WINDOW_TITLE = "Personal Knowledge Atlas"

LIBRARY_SEARCH_TERMS = (
    "知识库",
    "资料",
    "文档",
    "来源",
    "source",
    "根据知识库",
    "根据资料",
    "在库里",
    "搜索",
    "检索",
    "查找",
    "总结我的资料",
    "上传的内容",
    "rag",
)
SAVE_NOTE_TERMS = (
    "记到知识库",
    "存到知识库",
    "存进知识库",
    "加入知识库",
    "收录到知识库",
    "归档到知识库",
    "保存这段",
    "记一下",
    "存档",
)
WEBPAGE_SAVE_TERMS = (
    "保存网页",
    "收录网页",
    "把这个网页存",
    "把网页加入知识库",
    "网页存到知识库",
    "网页加入知识库",
)
VIDEO_SAVE_TERMS = (
    "保存视频",
    "收录视频",
    "保存字幕",
    "收录字幕",
    "存到知识库",
    "加入知识库",
    "写入知识库",
    "做进知识库",
    "入库",
)


KNOWLEDGE_UPGRADE_TERMS = (
    "升级知识库",
    "维护知识库",
    "b站知识库",
    "bilibili知识库",
    "rag文档",
    "企业知识库",
    "个人知识库",
    "knowledge upgrade",
    "knowledge base upgrade",
    "bilibili",
)

KNOWLEDGE_STRUCTURE_UPGRADE_TERMS = (
    "升级知识库结构",
    "知识库架构升级",
    "重构知识库",
    "知识库体检",
    "扫描知识库健康",
    "重建知识库索引",
    "优化知识库检索",
    "library structure upgrade",
    "knowledge health scan",
)


GUIDE_REQUEST_TERMS = (
    "\u653b\u7565",
    "\u56fe\u6587\u653b\u7565",
    "\u89c6\u9891\u653b\u7565",
    "\u6253\u6cd5",
    "\u600e\u4e48\u6253",
    "\u600e\u4e48\u8fc7",
    "\u5361\u5173",
    "\u5361\u5728",
    "\u6253\u4e0d\u8fc7",
    "\u914d\u88c5",
    "\u51fa\u88c5",
    "\u6784\u7b51",
    "\u9635\u5bb9",
    "\u914d\u961f",
    "\u52a0\u70b9",
    "\u5929\u8d4b",
    "\u5f00\u8352",
    "\u65b0\u624b",
    "\u901f\u901a",
    "\u8def\u7ebf",
    "walkthrough",
    "build guide",
    "boss guide",
)


KNOWLEDGE_BASE_FORMAT_SYSTEM_MESSAGES = [
    "当你在生成将被沉淀到知识库的内容时，必须采用统一的课程化结构，不要写成随意散文、碎片清单或长聊天记录。",
    "参考成熟教学网站的共同骨架：Khan Academy 强调单元、课程、练习、测验与单元测试；Coursera 强调学习目标、模块、时长与作业；MIT OpenCourseWare 强调课程说明、讲义、作业、考试与延伸资料；Brilliant 强调按概念递进的小步引导和即时反馈。",
    "知识库内容默认使用下面的 Markdown 骨架：# 标题；元信息行包含 所属领域 / 学习阶段 / 前置知识 / 学完你能 / 关联主题；然后依次写 ## 01_概览、## 02_知识地图、## 03_模块A、## 04_模块B，最后写 ## 90_练习与应用、## 91_延伸阅读、## 92_关联主题。",
    "每个模块内部尽量保持同一结构：### 核心概念、### 例子、### 常见误区、### 自测问题。不要只给结论，一定要给例子和误区。",
    "先给地图，再展开细节。单层并列模块控制在 3 到 6 个；单个模块下的并列子点控制在 2 到 5 个；尽量遵循 课程 -> 模块 -> 主题 -> 内容 的层级。",
    "如果用户只是短追问，可以用简版：核心判断 -> 关键依据 -> 继续追问；但只要是在介绍知识、搭目录、补知识库、做资料卡、系统讲解，就必须切换到完整模板。",
]


def _tool_schema() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "build_local_first_guide",
                "description": "Search the local guide library first. If there is no local hit, import the current guide webpage or video from the active browser page or explicit URL, save it into the local guide library, and return normalized guide context.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The player's current guide question, stuck point, build request, or strategy need.",
                        },
                        "game": {
                            "type": "string",
                            "description": "Optional game name used as the guide-library bucket.",
                        },
                        "url": {
                            "type": "string",
                            "description": "Optional explicit guide page or video URL.",
                        },
                        "source_kind": {
                            "type": "string",
                            "description": "Optional source hint: auto, webpage, or video.",
                        },
                        "title": {
                            "type": "string",
                            "description": "Optional saved title override for imported guide material.",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_current_webpage",
                "description": "Read the current webpage by using an explicit URL or recovering the URL from the latest screenshot, then fetch and summarize the full page.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "Optional explicit webpage URL. If omitted, the tool will try to recover the URL from the latest screenshot.",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_current_video_page",
                "description": "Read the current video page by using an explicit URL or screenshot clues, then extract title, creator, platform, and subtitles when available.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "Optional explicit video URL. If omitted, the tool will try screenshot recognition and platform search recovery.",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_knowledge_library",
                "description": "Search the local knowledge library and return the most relevant source snippets before answering.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query for the local knowledge library."},
                        "top_k": {"type": "integer", "description": "Maximum number of hits to return. Default 5."},
                        "category": {"type": "string", "description": "Optional top-level category filter."},
                        "subtopic": {"type": "string", "description": "Optional subtopic filter."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "save_knowledge_note",
                "description": "Save the user's current note or a key conversation fragment into the local knowledge library.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "The note content to save."},
                        "title": {"type": "string", "description": "Optional note title."},
                        "category": {"type": "string", "description": "Optional top-level category."},
                        "subtopic": {"type": "string", "description": "Optional subtopic."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "save_current_webpage_to_library",
                "description": "Fetch the current webpage and save its full text into the local knowledge library with automatic categorization.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "Optional explicit webpage URL."},
                        "title": {"type": "string", "description": "Optional saved title override."},
                        "category": {"type": "string", "description": "Optional top-level category."},
                        "subtopic": {"type": "string", "description": "Optional subtopic."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "save_current_video_to_library",
                "description": "Read the current video page or screenshot clues, extract subtitles and metadata, and save them into the local knowledge library.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "Optional explicit video URL."},
                        "title": {"type": "string", "description": "Optional saved title override."},
                        "category": {"type": "string", "description": "Optional top-level category."},
                        "subtopic": {"type": "string", "description": "Optional subtopic."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "upgrade_knowledge_library_from_bilibili",
                "description": "Use the local Bilibili bridge to search and collect videos by topics, extract high-value RAG/knowledge-base insights, and save them into the local knowledge library.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "topics": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional topic list, such as personal knowledge management, enterprise knowledge base, and RAG workflow.",
                        },
                        "per_topic_limit": {
                            "type": "integer",
                            "description": "Maximum selected videos per topic. Default 2.",
                        },
                        "max_collect": {
                            "type": "integer",
                            "description": "Maximum total videos to collect in this run. Default 6.",
                        },
                        "include_processed": {
                            "type": "boolean",
                            "description": "Whether to include URLs that were already processed in previous upgrade runs.",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "upgrade_knowledge_library_structure",
                "description": "Upgrade local knowledge-base architecture by rebuilding metadata index, improving retrieval prerequisites, and generating a health report.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "run_health_scan": {
                            "type": "boolean",
                            "description": "Whether to run a full health scan after rebuilding index. Default true.",
                        }
                    },
                },
            },
        },
    ]


TOOLS = _tool_schema()


SKILL_GROUPS = [
    {
        "id": "knowledge_mapping_core",
        "label": "Knowledge Mapping Core",
        "scope": "adapter",
        "description": "Personal-knowledge specific tools for searching, saving, and structuring the local library.",
        "tools": [
            "search_knowledge_library",
            "save_knowledge_note",
            "upgrade_knowledge_library_from_bilibili",
            "upgrade_knowledge_library_structure",
        ],
    },
    {
        "id": "web_guide_ingest",
        "label": "Web Guide Ingest",
        "scope": "shared",
        "description": "Reusable local-first guide crawling and current-page ingestion from webpages or videos.",
        "tools": [
            "build_local_first_guide",
            "read_current_webpage",
            "read_current_video_page",
            "save_current_webpage_to_library",
            "save_current_video_to_library",
        ],
    },
]


def _load(adapter_dir: str = "") -> dict:
    return load_state(adapter_dir=adapter_dir)


def _save(state: dict, adapter_dir: str = "") -> None:
    save_state(state, adapter_dir=adapter_dir)


def _get_game_state_safe(adapter_dir: str = "", **_kwargs) -> dict:
    return state_snapshot(adapter_dir=adapter_dir)


def _is_webpage_request(user_text: str = "") -> bool:
    return not _is_video_request(user_text) and looks_like_webpage_request(user_text)


def _is_video_request(user_text: str = "") -> bool:
    return looks_like_video_request(user_text)


def _is_guide_request(user_text: str = "") -> bool:
    return _contains_any(user_text, GUIDE_REQUEST_TERMS)


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    lowered = str(text or "").strip().lower()
    return any(term.lower() in lowered for term in terms)


def _is_webpage_save_request(user_text: str = "") -> bool:
    return _is_webpage_request(user_text) and _contains_any(user_text, WEBPAGE_SAVE_TERMS + SAVE_NOTE_TERMS)


def _is_video_save_request(user_text: str = "") -> bool:
    clean = str(user_text or "").strip().lower()
    if not _is_video_request(user_text):
        return False
    if _contains_any(user_text, VIDEO_SAVE_TERMS + SAVE_NOTE_TERMS + WEBPAGE_SAVE_TERMS):
        return True
    return "知识库" in clean


def _is_note_save_request(user_text: str = "") -> bool:
    return _contains_any(user_text, SAVE_NOTE_TERMS) and not _is_webpage_request(user_text) and not _is_video_request(user_text)


def _is_library_search_request(user_text: str = "") -> bool:
    return _contains_any(user_text, LIBRARY_SEARCH_TERMS) and not _is_note_save_request(user_text)


def _is_library_upgrade_request(user_text: str = "") -> bool:
    return _contains_any(user_text, KNOWLEDGE_UPGRADE_TERMS)


def _is_library_structure_upgrade_request(user_text: str = "") -> bool:
    return _contains_any(user_text, KNOWLEDGE_STRUCTURE_UPGRADE_TERMS)


def _is_operational_request(user_text: str = "") -> bool:
    return (
        _is_guide_request(user_text)
        or _is_video_request(user_text)
        or _is_webpage_request(user_text)
        or _is_note_save_request(user_text)
        or _is_library_search_request(user_text)
        or _is_library_upgrade_request(user_text)
        or _is_library_structure_upgrade_request(user_text)
    )


def _get_runtime_capture(request_state: dict | None = None) -> dict[str, str]:
    if not isinstance(request_state, dict):
        return {}
    capture = request_state.get("runtime_capture")
    return capture if isinstance(capture, dict) else {}


def _pick_explicit_url(url: str = "", user_text: str = "") -> str:
    return extract_url_from_text(url) or extract_url_from_text(user_text)


def _extract_note_content(text: str) -> str:
    clean = str(text or "").strip()
    if not clean:
        return ""

    for marker in ("：", ":", "\n"):
        if marker not in clean:
            continue
        head, tail = clean.split(marker, 1)
        if _contains_any(head, SAVE_NOTE_TERMS):
            return tail.strip()

    prefixes = [
        "请帮我把这段话记到知识库",
        "请帮我记到知识库",
        "请帮我存到知识库",
        "把这段话记到知识库",
        "把这段内容记到知识库",
        "把这段话存到知识库",
        "把这段内容存到知识库",
        "记到知识库",
        "存到知识库",
        "存进知识库",
        "加入知识库",
        "收录到知识库",
        "归档到知识库",
        "保存这段",
        "记一下",
        "存档",
    ]
    for prefix in prefixes:
        if clean.startswith(prefix):
            return clean[len(prefix) :].lstrip("：:，,。 ").strip()

    if _contains_any(clean, SAVE_NOTE_TERMS) and len(clean) <= 24:
        return ""
    return clean


def _append_browser_help_lines(help_lines: list[str], browser_page: dict[str, object] | None = None) -> None:
    if not isinstance(browser_page, dict):
        return

    browser_error = str(browser_page.get("error", "") or "").strip()
    if browser_error:
        help_lines.append(f"本地浏览器直读状态：{browser_error}")

    raw_hint_lines = browser_page.get("hint_lines", [])
    if not isinstance(raw_hint_lines, list):
        return

    for item in raw_hint_lines:
        line = str(item or "").strip()
        if line and line not in help_lines:
            help_lines.append(line)


def _build_webpage_error_result(
    *,
    status: str,
    reason: str,
    user_text: str = "",
    resolved_url: str = "",
    source: str = "",
    vision_result: dict[str, str] | None = None,
    capture: dict[str, str] | None = None,
    browser_page: dict[str, object] | None = None,
) -> dict[str, object]:
    help_lines = [reason.strip() or "网页读取失败。"]
    _append_browser_help_lines(help_lines, browser_page)
    if resolved_url:
        help_lines.append(f"链接：{resolved_url}")
    if source == "vision_url":
        help_lines.append("该链接来自最近一次截图里的地址栏识别。")

    vision_raw = ""
    if isinstance(vision_result, dict):
        vision_raw = str(vision_result.get("raw", "") or "").strip()
        vision_error = str(vision_result.get("error", "") or "").strip()
        if vision_error:
            help_lines.append(f"视觉识别状态：{vision_error}")
        if vision_raw and not resolved_url:
            help_lines.append(f"视觉识别原始结果：{vision_raw}")

    capture_error = ""
    if isinstance(capture, dict):
        capture_error = str(capture.get("vision_error", "") or "").strip()
        if capture_error:
            help_lines.append(f"最近截图状态：{capture_error}")

    if not resolved_url:
        help_lines.append("请尽量让浏览器地址栏出现在截图里，或者直接把网页 URL 发给我。")
    elif _is_webpage_request(user_text):
        help_lines.append("如果这个页面需要登录、强依赖前端脚本，或者当前网络不可达，抓取可能会失败。")

    return {
        "status": status,
        "source": source or "unresolved",
        "url": resolved_url,
        "final_url": resolved_url,
        "title": "",
        "description": "",
        "content_type": "",
        "page_text_chars": 0,
        "cache_json_path": "",
        "cache_text_path": "",
        "content_preview": "\n".join(line for line in help_lines if line).strip(),
        "error": reason.strip(),
        "vision_url_raw": vision_raw,
    }


def get_runtime_host_config(**_kwargs) -> dict[str, object]:
    return {
        "focus_window_title": "",
        "spoiler_rules": {
            "none": "Keep the conversation reflective and gentle.",
            "hint": "Prefer nudges and reflective questions over dumping conclusions.",
            "normal": "Respond clearly, then guide the user into one deeper follow-up question.",
            "explicit": "You may explain directly, but still end with one question that helps map the user's thinking.",
        },
        "extra_system_rules": [
            "This adapter builds a personal knowledge map from conversation.",
            "The donut chart must reflect uploaded library size, not chat intensity.",
            "When the user asks for a gameplay guide or strategy, use the local-first guide tool before direct webpage or video reading.",
            "When the user asks to read the current webpage, rely on the declared webpage tool instead of guessing from the screenshot alone.",
            "When the user asks to read a video page or subtitles, rely on the declared video tool before guessing from the screenshot.",
            "When generating knowledge-base content, prefer a course-like structure with overview, knowledge map, modules, examples, misconceptions, practice, and related topics.",
        ],
    }


def get_request_settings(user_text: str = "", **_kwargs) -> dict[str, object]:
    include_latest_user_image = (
        _is_guide_request(user_text) or _is_webpage_request(user_text) or _is_video_request(user_text)
    )
    return {
        "max_context_visible_messages": 5,
        "max_persisted_visible_messages": 5,
        "restored_visible_messages": 3,
        "include_latest_user_image": include_latest_user_image,
    }


def get_dynamic_context(user_text: str = "", request_state: dict | None = None, adapter_dir: str = "", **_kwargs) -> str:
    snapshot = request_state if isinstance(request_state, dict) else state_snapshot(adapter_dir=adapter_dir)
    summary = str(snapshot.get("prompt_summary", "")).strip()
    library_root = str(snapshot.get("dashboard", {}).get("library_root", "")).strip()
    latest_user_text = str(user_text or "").strip() or "<empty>"
    runtime_capture = _get_runtime_capture(snapshot)
    parts = [
        "你正在作为一个个人知识地图引导 agent 运行。",
        summary,
        f"本轮用户输入：{latest_user_text}",
    ]
    if library_root:
        parts.append(f"知识库目录：{library_root}")
    if _is_guide_request(user_text):
        has_capture = bool(str(runtime_capture.get("image_base64", "")).strip())
        parts.append(f"Guide mode: local-first guide library; latest screenshot: {'available' if has_capture else 'not available'}")
        captured_at = str(runtime_capture.get("captured_at", "")).strip()
        if captured_at:
            parts.append(f"Latest screenshot captured_at: {captured_at}")
    elif _is_video_request(user_text):
        has_capture = bool(str(runtime_capture.get("image_base64", "")).strip())
        parts.append(f"视频读取模式：已启用；最近截图：{'可用' if has_capture else '不可用'}")
        captured_at = str(runtime_capture.get("captured_at", "")).strip()
        if captured_at:
            parts.append(f"最近截图时间：{captured_at}")
    elif _is_webpage_request(user_text):
        has_capture = bool(str(runtime_capture.get("image_base64", "")).strip())
        parts.append(f"网页读取模式：已启用；最近截图：{'可用' if has_capture else '不可用'}")
        captured_at = str(runtime_capture.get("captured_at", "")).strip()
        if captured_at:
            parts.append(f"最近截图时间：{captured_at}")
    return "\n".join(part for part in parts if part).strip()


def get_local_prompt_hints(
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    snapshot = request_state if isinstance(request_state, dict) else state_snapshot(adapter_dir=adapter_dir)

    runtime_capture = _get_runtime_capture(snapshot)
    if _is_guide_request(user_text):
        messages = [
            "This turn is a gameplay-guide request.",
            "Use build_local_first_guide first.",
            "That tool must search the local guide library before trying any current-page or explicit-URL import.",
            "If the tool returns local_hit, answer from the local guide hits and do not do extra crawling in this turn.",
            "If the tool returns web_imported, answer from the imported source and mention that the material has been saved into the local guide library.",
            "If the tool returns needs_source or needs_query, ask the user for the guide URL or ask them to open the target page in Chrome or Edge DevTools mode.",
            "Do not auto-scan the web beyond the current page or the explicit URL for this turn.",
        ]
        if str(runtime_capture.get("image_base64", "")).strip():
            messages.append("A latest screenshot is available and can be used to recover the current page or video URL when needed.")
        return {"system_messages": messages}

    if _is_video_request(user_text):
        messages = [
            "用户这一轮是在请求读取当前视频页。",
            "请先使用 read_current_video_page 工具，再基于工具返回的页面内容、字幕或截图线索回答，不要只凭截图猜测。",
            "如果工具提示本地浏览器直读不可用，请明确告诉用户先用 Chrome 或 Edge 的 DevTools 远程调试模式启动浏览器，或者直接提供视频 URL。",
            "视频读取类请求不要强行追加引导式追问。",
        ]
        if str(runtime_capture.get("image_base64", "")).strip():
            messages.append("本轮请求附带了最近一次截图，可用于恢复视频链接、标题、作者和字幕线索。")
        if _is_video_save_request(user_text):
            messages[0] = "用户这一轮是在请求把当前视频内容或字幕收录进知识库。"
            messages.append("优先使用 save_current_video_to_library，成功后直接告诉用户保存位置和分类。")
        return {"system_messages": messages}

    if _is_webpage_request(user_text):
        messages = [
            "用户这一轮是在请求读取当前网页。",
            "请先使用 read_current_webpage 工具，再基于工具返回的网页内容回答，不要只凭截图猜测。",
            "如果工具提示本地浏览器直读不可用，请明确告诉用户先用 Chrome 或 Edge 的 DevTools 远程调试模式启动浏览器，或者直接粘贴 URL。",
            "网页读取类请求不要强行追加引导式追问。",
        ]
        if str(runtime_capture.get("image_base64", "")).strip():
            messages.append("本轮请求附带了最近一次截图，可用于辅助恢复当前页面 URL。")
        if _is_webpage_save_request(user_text):
            messages[0] = "用户这一轮是在请求把当前网页收录进知识库。"
            messages.append("优先使用 save_current_webpage_to_library，成功后直接告诉用户保存位置和分类。")
        return {"system_messages": messages}

    if _is_note_save_request(user_text):
        return {
            "system_messages": [
                "用户这一轮是在请求把一段内容保存进知识库。",
                "优先使用 save_knowledge_note，并直接告诉用户保存到了哪个分类。",
                "这类事务型请求不要再追加引导式追问。",
            ]
        }

    if _is_library_search_request(user_text):
        messages = [
            "用户这一轮是在请求基于本地知识库回答。",
            "请先使用 search_knowledge_library，再基于检索结果回答，尽量引用命中的标题和分类。",
            "如果没有命中，要明确说明当前知识库里没搜到，而不是编造来源。",
            "检索型请求不要强行追加引导式追问。",
        ]
        messages.extend(KNOWLEDGE_BASE_FORMAT_SYSTEM_MESSAGES)
        return {"system_messages": messages}

    state = snapshot if isinstance(snapshot, dict) else _load(adapter_dir=adapter_dir)
    next_focus = state.get("next_focus_question") or state.get("active_focus_question") or {}
    question_text = str(next_focus.get("text", "")).strip()
    summary = format_state_brief(state, adapter_dir=adapter_dir)
    messages = [
        "你是用户的个人知识库引导者。你的目标是帮助用户把自己的理解、偏好、判断方式和跨学科联想说出来。",
        "每次回答尽量遵循这个节奏：先回应用户刚才的观点，再补一层澄清、比较或连接，最后只问一个短问题推进知识地图。",
        "不要把对话写成考试，不要机械打分，也不要暴露内部分类权重或图表实现细节。",
        summary,
    ]
    messages.extend(KNOWLEDGE_BASE_FORMAT_SYSTEM_MESSAGES)
    if question_text:
        messages.append(f"如果你的回答结尾没有自然出现追问，请用这句收尾：{question_text}")
    return {"system_messages": messages}


def get_active_tools(all_tools: list[dict], user_text: str = "", **_kwargs) -> list[str]:
    del all_tools
    if _is_guide_request(user_text):
        return ["build_local_first_guide"]
    if _is_library_structure_upgrade_request(user_text):
        return ["upgrade_knowledge_library_structure"]
    if _is_library_upgrade_request(user_text):
        return ["upgrade_knowledge_library_from_bilibili"]
    if _is_video_save_request(user_text):
        return ["save_current_video_to_library"]
    if _is_video_request(user_text):
        return ["read_current_video_page"]
    if _is_webpage_save_request(user_text):
        return ["save_current_webpage_to_library"]
    if _is_webpage_request(user_text):
        return ["read_current_webpage"]
    if _is_note_save_request(user_text):
        return ["save_knowledge_note"]
    if _is_library_search_request(user_text):
        return ["search_knowledge_library"]
    return []


def get_forced_tool_plan(user_text: str = "", **_kwargs) -> dict[str, object] | None:
    if _is_guide_request(user_text):
        return {"tools": [{"name": "build_local_first_guide", "arguments": {"query": user_text}}]}
    if _is_library_structure_upgrade_request(user_text):
        return {"tools": [{"name": "upgrade_knowledge_library_structure", "arguments": {}}]}
    if _is_library_upgrade_request(user_text):
        return {"tools": [{"name": "upgrade_knowledge_library_from_bilibili", "arguments": {}}]}
    if _is_video_save_request(user_text):
        return {"tools": [{"name": "save_current_video_to_library", "arguments": {}}]}
    if _is_video_request(user_text):
        return {"tools": [{"name": "read_current_video_page", "arguments": {}}]}
    if _is_webpage_save_request(user_text):
        return {"tools": [{"name": "save_current_webpage_to_library", "arguments": {}}]}
    if _is_webpage_request(user_text):
        return {"tools": [{"name": "read_current_webpage", "arguments": {}}]}
    if _is_note_save_request(user_text):
        extracted_content = _extract_note_content(user_text)
        arguments = {"content": extracted_content} if extracted_content else {}
        return {"tools": [{"name": "save_knowledge_note", "arguments": arguments}]}
    if _is_library_search_request(user_text):
        return {"tools": [{"name": "search_knowledge_library", "arguments": {"query": user_text}}]}
    return None


def try_fast_response(user_text: str = "", adapter_dir: str = "", **_kwargs) -> dict | None:
    if _is_operational_request(user_text):
        return None
    normalized = str(user_text or "").strip().lower()
    triggers = ("开始", "来吧", "你问", "继续", "下一个", "换个问题", "换一个问题", "再问一个")
    if not normalized or (normalized not in triggers and not any(token in normalized for token in triggers)):
        return None
    state = _load(adapter_dir=adapter_dir)
    next_question = select_next_question(state, adapter_dir=adapter_dir)
    state["next_focus_question"] = next_question
    _save(state, adapter_dir=adapter_dir)
    return {
        "reply": f"我们换一个切口。{next_question['text']}",
        "meta": {"source": "knowledge_question_seed", "confidence": 0.95},
    }


def _auto_ingest_exchange(user_text: str = "", assistant_reply: str = "", adapter_dir: str = "") -> dict[str, object] | None:
    clean_user = str(user_text or "").strip()
    clean_assistant = str(assistant_reply or "").strip()
    if not clean_assistant:
        return None
    try:
        stream_result = append_exchange_to_library(
            user_text=clean_user,
            assistant_reply=clean_assistant,
            adapter_dir=adapter_dir,
        )
        build_structured_knowledge_from_exchange(
            user_text=clean_user,
            assistant_reply=clean_assistant,
            adapter_dir=adapter_dir,
        )
        return stream_result
    except Exception:
        return None


def get_library_browser_payload(top_id: str = "", adapter_dir: str = "", **_kwargs) -> dict[str, object]:
    return build_library_browser_payload(top_id=top_id, adapter_dir=adapter_dir)


def on_user_message(user_text: str = "", adapter_dir: str = "", **_kwargs) -> str:
    if _is_operational_request(user_text):
        return "operational_request"
    state = _load(adapter_dir=adapter_dir)
    result = update_state_from_user_message(state, user_text, adapter_dir=adapter_dir)
    _save(state, adapter_dir=adapter_dir)
    if result.get("control_turn"):
        return str(state.get("next_focus_question", {}).get("text", "")).strip()
    return ",".join(result.get("top_level_ids", []))


def postprocess_assistant_reply(
    user_text: str = "",
    assistant_reply: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    clean_reply = str(assistant_reply or "").strip()
    if _is_operational_request(user_text):
        return clean_reply or assistant_reply
    state = _load(adapter_dir=adapter_dir)
    next_focus = state.get("next_focus_question") or state.get("active_focus_question")
    return ensure_follow_up_question(clean_reply, next_focus)


def on_assistant_reply(user_text: str = "", assistant_reply: str = "", adapter_dir: str = "", **_kwargs) -> str:
    _auto_ingest_exchange(user_text=user_text, assistant_reply=assistant_reply, adapter_dir=adapter_dir)
    if _is_operational_request(user_text):
        return ""
    state = _load(adapter_dir=adapter_dir)
    result = update_state_from_assistant_reply(state, assistant_reply, adapter_dir=adapter_dir)
    _save(state, adapter_dir=adapter_dir)
    return str(result.get("active_focus_question", {}).get("text", "")).strip()


def read_current_webpage(
    url: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    runtime_capture = _get_runtime_capture(request_state)
    browser_page = try_read_current_browser_page(url=url, user_text=user_text)
    if str(browser_page.get("status", "")).strip() == "ok":
        fetched_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        cache_record = dict(browser_page)
        cache_record["requested_url"] = str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip()
        cache_record["fetched_at"] = fetched_at
        saved_paths = save_webpage_cache(cache_record, adapter_dir=adapter_dir)
        result = build_webpage_tool_result(
            url=str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip(),
            source=str(browser_page.get("source", "") or "browser_devtools").strip(),
            page=browser_page,
            saved_paths=saved_paths,
            image_url_result=None,
        )
        result["fetched_at"] = fetched_at
        result["headings"] = browser_page.get("headings", []) if isinstance(browser_page.get("headings"), list) else []
        result["browser_name"] = str(browser_page.get("browser_name", "") or "").strip()
        result["debug_port"] = int(browser_page.get("debug_port", 0) or 0)
        return result

    resolved_url = _pick_explicit_url(url, user_text)
    source = "user_url" if resolved_url else ""
    vision_result: dict[str, str] | None = None

    if not resolved_url:
        image_base64 = str(runtime_capture.get("image_base64", "")).strip()
        if image_base64:
            vision_result = extract_url_from_image(
                image_base64=image_base64,
                user_text=user_text or str(runtime_capture.get("user_text", "")).strip(),
            )
            resolved_url = str(vision_result.get("url", "") or "").strip()
            if resolved_url:
                source = "vision_url"

    if not resolved_url:
        return _build_webpage_error_result(
            status="needs_url",
            reason="还没有拿到可靠的网页 URL，暂时无法抓取全文。",
            user_text=user_text,
            source=source,
            vision_result=vision_result,
            capture=runtime_capture,
            browser_page=browser_page,
        )

    try:
        page = fetch_webpage(resolved_url)
    except Exception as error:
        return _build_webpage_error_result(
            status="fetch_error",
            reason=f"网页抓取失败：{error}",
            user_text=user_text,
            resolved_url=resolved_url,
            source=source,
            vision_result=vision_result,
            capture=runtime_capture,
            browser_page=browser_page,
        )

    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    cache_record = dict(page)
    cache_record["source"] = source or "user_url"
    cache_record["requested_url"] = resolved_url
    cache_record["fetched_at"] = fetched_at
    if isinstance(vision_result, dict):
        cache_record["vision_url_raw"] = str(vision_result.get("raw", "") or "").strip()

    saved_paths = save_webpage_cache(cache_record, adapter_dir=adapter_dir)
    result = build_webpage_tool_result(
        url=resolved_url,
        source=source or "user_url",
        page=page,
        saved_paths=saved_paths,
        image_url_result=vision_result,
    )
    result["fetched_at"] = fetched_at
    result["headings"] = page.get("headings", []) if isinstance(page.get("headings"), list) else []
    return result


def read_current_video_page(
    url: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    runtime_capture = _get_runtime_capture(request_state)
    result = read_video_page(
        url=url,
        user_text=user_text,
        runtime_capture=runtime_capture,
    )
    cache_json_path = str(result.get("cache_json_path", "") or "").strip()
    if cache_json_path and not str(result.get("adapter_dir", "")).strip():
        result["adapter_dir"] = adapter_dir
    return result


def build_local_first_guide(
    query: str = "",
    game: str = "",
    url: str = "",
    source_kind: str = "auto",
    title: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    return _prepare_local_first_guide(
        query=query,
        game=game,
        url=url,
        source_kind=source_kind,
        title=title,
        user_text=user_text,
        request_state=request_state,
        adapter_dir=adapter_dir,
    )


def search_knowledge_library(
    query: str = "",
    top_k: int = 5,
    category: str = "",
    subtopic: str = "",
    user_text: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    final_query = str(query or "").strip() or str(user_text or "").strip()
    return search_library(
        final_query,
        top_k=top_k,
        category=category,
        subtopic=subtopic,
        adapter_dir=adapter_dir,
    )


def save_knowledge_note(
    content: str = "",
    title: str = "",
    category: str = "",
    subtopic: str = "",
    user_text: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    final_content = str(content or "").strip() or _extract_note_content(user_text)
    if not final_content:
        return {
            "status": "needs_content",
            "error": "还没有拿到要保存的正文内容。",
            "content_preview": "还没有拿到要保存的正文内容。你可以直接发“记到知识库：你的内容”，或者在工具参数里提供 content。",
            "direct_reply": "还没有拿到要保存的正文内容。你可以直接发“记到知识库：你的内容”，或者在工具参数里提供 content。",
        }
    result = save_source_to_library(
        content=final_content,
        title=title,
        category=category,
        subtopic=subtopic,
        source="conversation_note",
        adapter_dir=adapter_dir,
    )
    if result.get("status") == "ok":
        result["direct_reply"] = (
            f"这段内容已经收进知识库。\n"
            f"分类：{result['top_label']} / {result['subtopic_label']}\n"
            f"位置：{result['path']}"
        )
    return result


def save_current_webpage_to_library(
    url: str = "",
    title: str = "",
    category: str = "",
    subtopic: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    webpage_result = read_current_webpage(
        url=url,
        user_text=user_text,
        request_state=request_state,
        adapter_dir=adapter_dir,
    )
    if str(webpage_result.get("status", "")).strip() != "ok":
        failure = dict(webpage_result)
        failure["direct_reply"] = str(webpage_result.get("content_preview", "")).strip()
        return failure

    page_text = ""
    cache_text_path = str(webpage_result.get("cache_text_path", "") or "").strip()
    if cache_text_path:
        try:
            page_text = Path(cache_text_path).read_text(encoding="utf-8")
        except Exception:
            page_text = ""
    if not page_text:
        page_text = str(webpage_result.get("content_preview", "") or "").strip()

    saved = save_source_to_library(
        content=page_text,
        title=title or str(webpage_result.get("title", "") or "").strip(),
        category=category,
        subtopic=subtopic,
        source="webpage_import",
        source_url=str(webpage_result.get("final_url", webpage_result.get("url", "")) or "").strip(),
        adapter_dir=adapter_dir,
    )
    if saved.get("status") != "ok":
        return saved

    saved["webpage"] = {
        "title": webpage_result.get("title", ""),
        "url": webpage_result.get("final_url", webpage_result.get("url", "")),
        "fetched_at": webpage_result.get("fetched_at", ""),
    }
    saved["direct_reply"] = (
        f"当前网页已经收录进知识库。\n"
        f"标题：{saved['title']}\n"
        f"分类：{saved['top_label']} / {saved['subtopic_label']}\n"
        f"位置：{saved['path']}"
    )
    return saved


def save_current_video_to_library(
    url: str = "",
    title: str = "",
    category: str = "",
    subtopic: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    video_result = read_current_video_page(
        url=url,
        user_text=user_text,
        request_state=request_state,
        adapter_dir=adapter_dir,
    )
    if str(video_result.get("status", "")).strip() not in {"ok", "vision_only"}:
        failure = dict(video_result)
        failure["direct_reply"] = str(video_result.get("content_preview", "")).strip()
        return failure

    transcript_text = str(video_result.get("transcript_text", "") or "").strip()
    page_excerpt = str(video_result.get("page_text_excerpt", "") or "").strip()
    final_url = str(video_result.get("final_url", video_result.get("url", "")) or "").strip()
    final_title = title or str(video_result.get("title", "") or "").strip() or "Video Note"

    body_lines = [
        "## Video Metadata",
        "",
        f"- title: {final_title}",
        f"- platform: {str(video_result.get('platform', '') or '').strip() or 'unknown'}",
        f"- creator: {str(video_result.get('creator', '') or '').strip() or 'unknown'}",
        f"- published_at: {str(video_result.get('published_at', '') or '').strip() or 'unknown'}",
        f"- duration: {str(video_result.get('duration', '') or '').strip() or 'unknown'}",
        f"- transcript_source: {str(video_result.get('transcript_source', '') or '').strip() or 'none'}",
        f"- extraction_status: {str(video_result.get('status', '') or '').strip()}",
    ]
    if final_url:
        body_lines.append(f"- url: {final_url}")
    description = str(video_result.get("description", "") or "").strip()
    if description:
        body_lines.extend(["", "## Description", "", description])
    if transcript_text:
        body_lines.extend(["", "## Transcript", "", transcript_text])
    if page_excerpt:
        body_lines.extend(["", "## Page Text Excerpt", "", page_excerpt])
    if not transcript_text and not page_excerpt:
        body_lines.extend(["", "## Notes", "", str(video_result.get("content_preview", "") or "").strip()])

    saved = save_source_to_library(
        content="\n".join(line for line in body_lines if line is not None).strip(),
        title=final_title,
        category=category,
        subtopic=subtopic,
        source="video_import" if str(video_result.get("status", "")).strip() == "ok" else "video_vision_import",
        source_url=final_url,
        adapter_dir=adapter_dir,
    )
    if saved.get("status") != "ok":
        return saved

    saved["video"] = {
        "title": final_title,
        "url": final_url,
        "platform": video_result.get("platform", ""),
        "creator": video_result.get("creator", ""),
        "fetched_at": video_result.get("fetched_at", ""),
        "status": video_result.get("status", ""),
    }
    saved["direct_reply"] = (
        f"当前视频内容已经收录进知识库。\n"
        f"标题：{saved['title']}\n"
        f"分类：{saved['top_label']} / {saved['subtopic_label']}\n"
        f"位置：{saved['path']}"
    )
    return saved


def upgrade_knowledge_library_from_bilibili(
    topics: list[str] | None = None,
    per_topic_limit: int = 2,
    max_collect: int = 6,
    include_processed: bool = False,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    result = _upgrade_knowledge_library_from_bilibili(
        topics=topics,
        per_topic_limit=per_topic_limit,
        max_collect=max_collect,
        include_processed=include_processed,
        adapter_dir=adapter_dir,
    )
    saved_count = int(result.get("saved_count", 0) or 0)
    skipped_count = int(result.get("skipped_count", 0) or 0)
    report_path = str(result.get("report_path", "") or "").strip()
    result["direct_reply"] = (
        f"B站知识库升级完成：新增 {saved_count} 条，跳过 {skipped_count} 条。"
        + (f"\n报告：{report_path}" if report_path else "")
    )
    return result


def upgrade_knowledge_library_structure(
    run_health_scan: bool = True,
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    if run_health_scan:
        result = upgrade_library_structure(adapter_dir=adapter_dir)
        health_result = result.get("health", {}) if isinstance(result.get("health", {}), dict) else {}
        index_result = result.get("index", {}) if isinstance(result.get("index", {}), dict) else {}
        backfill_result = result.get("backfill", {}) if isinstance(result.get("backfill", {}), dict) else {}
        result["report_path"] = health_result.get("report_path", "")
        result["direct_reply"] = (
            f"知识库结构升级完成：补齐元数据 {backfill_result.get('updated_files', 0)} 条，"
            f"索引 {index_result.get('entry_count', 0)} 条，"
            f"健康问题 {health_result.get('issues_total', 0)} 条。"
            + (f"\n报告：{health_result.get('report_path', '')}" if health_result.get("report_path", "") else "")
        )
        return result

    index_result = rebuild_library_index(adapter_dir=adapter_dir)

    result = {"status": "ok", "index": index_result}
    result["direct_reply"] = f"知识库索引重建完成：{index_result.get('entry_count', 0)} 条。"
    return result


def collect_adapter_diagnostics(adapter_dir: str = "", **_kwargs):
    state = _load(adapter_dir=adapter_dir)
    snapshot = state_snapshot(adapter_dir=adapter_dir)
    library_metrics = scan_library_metrics(adapter_dir)
    diagnostics = [
        ("ok", "personal knowledge atlas adapter loaded"),
        ("ok", f"tracked observations: {len(state.get('recent_observations', []))}"),
        ("ok", f"library files: {library_metrics.get('total_files', 0)}"),
        ("ok", "local-first guide library tool ready"),
        ("ok", "video reader tool ready"),
        ("ok", "webpage reader tool ready"),
        ("ok", "library search tool ready"),
        ("ok", "knowledge note save tool ready"),
        ("ok", "realtime conversation ingest ready"),
    ]
    if str(snapshot.get("dashboard", {}).get("focus_prompt", "")).strip():
        diagnostics.append(("ok", "guiding question pipeline is ready"))
    return diagnostics
