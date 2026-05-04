from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from adapter_paths import get_runtime_file


BASE_DISCUSSIONS_URL = "https://steamcommunity.com/app/753640/discussions/0/"
SEARCH_URL = "https://steamcommunity.com/app/753640/discussions/search/"
FORUM_GID = "1698293703772846343"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "close",
}
HELP_TITLE_MARKERS = (
    "stuck",
    "help",
    "no spoilers",
    "what now",
    "where am i",
    "how do i",
    "can't",
    "cannot",
    "no idea what to do",
    "bug",
)
CASE_TYPE_RULES = (
    ("location_identification", ("where am i", "where is this", "what area", "what place", "which area")),
    (
        "object_mechanic",
        ("what is", "what does", "artifact", "signalscope", "scout", "how do i use", "what's this"),
    ),
    (
        "where_next",
        ("what now", "where do i go", "what do i do", "what to do", "where next", "no idea what to do"),
    ),
    (
        "rule_misunderstanding",
        ("doing it right", "is this a bug", "how am i supposed", "is this intended", "understand"),
    ),
    (
        "route_block",
        ("can't get", "cannot get", "can't enter", "can't reach", "how do i get", "how to get", "the well"),
    ),
    ("risk_check", ("should i", "is it safe", "safe to", "danger", "dangerous", "scary")),
    (
        "experience_pain",
        ("too hard", "frustrating", "demotivated", "confusing", "lost", "motion sickness", "scary"),
    ),
)
SCENE_RULES = (
    ("ash_twin_project", ("ash twin project", "ash twin", "atp", "warp tower")),
    ("quantum_moon", ("quantum moon", "sixth location", "solanum")),
    ("vessel_route", ("vessel", "dark bramble", "eye coordinates")),
    ("black_hole_forge", ("black hole forge",)),
    ("high_energy_lab", ("high energy lab",)),
    ("starlit_cove", ("starlit cove",)),
    ("endless_canyon", ("endless canyon",)),
    ("shrouded_woodland", ("shrouded woodland",)),
    ("dream_world", ("dream world", "dream realm", "artifact", "owlk", "stranger")),
    ("signalscope", ("signalscope", "signal scope")),
)
PROMPT_SIGNAL_RULES = (
    ("non_spoiler_framing", ("without spoiling", "without spoilers", "avoid spoilers", "not spoiling", "no spoilers")),
    (
        "ask_for_context",
        (
            "what area",
            "where you're",
            "where are you",
            "where you're currently",
            "ship log screenshot",
            "if you say what",
            "what dead ends",
            "post a screenshot",
        ),
    ),
    (
        "ground_in_existing_artifacts",
        ("ship log", "reread the notes", "adjacent ship log", "the arrows", "? instead of a photo", "read the notes"),
    ),
    (
        "remind_tools",
        ("signalscope", "signal scope", "scout", "camera mode", "use your tools", "frequenc"),
    ),
    ("one_step_focus", ("one specific lead", "focus on one", "one lead", "one thread")),
    (
        "hint_not_solution",
        (
            "point you in the direction",
            "think outside the box",
            "you may have missed",
            "at least tell you",
            "look for",
            "try and",
            "try to",
        ),
    ),
    ("reassurance", ("don't feel stupid", "great place", "friendly regarding spoilers", "we could tell you")),
)
PROMPT_TAKEAWAY_MAP = {
    "non_spoiler_framing": "Offer help with explicit spoiler boundaries.",
    "ask_for_context": "Ask for the player's current area or ship log state before answering.",
    "ground_in_existing_artifacts": "Point the player back to existing evidence like the ship log or visible clues.",
    "remind_tools": "Nudge the player to use in-game tools before revealing the answer.",
    "one_step_focus": "Reduce the search space to one lead instead of the whole mystery map.",
    "hint_not_solution": "Prefer directional hints over full solutions.",
    "reassurance": "Normalize being stuck and keep the tone supportive.",
}
MONTH_PATTERN = (
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s+\d{1,2},\s+\d{4}\s+@\s+\d{1,2}:\d{2}[ap]m"
)


def _runtime_path(file_name: str) -> Path:
    return Path(get_runtime_file(file_name, str(ADAPTER_DIR)))


def _load_queries(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    queries: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        query = str(item.get("query", "")).strip()
        if not query:
            continue
        tags = [str(tag).strip() for tag in item.get("tags", []) if str(tag).strip()]
        queries.append({"query": query, "tags": tags})
    return queries


def _load_seed_urls(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    seeds: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        thread_url = str(item.get("thread_url", "")).strip()
        if not thread_url:
            continue
        seeds.append(
            {
                "thread_url": thread_url,
                "source_title": str(item.get("source_title", "")).strip(),
                "list_reply_count": int(item.get("list_reply_count", 0) or 0),
                "op_author": str(item.get("op_author", "")).strip(),
                "list_last_post": str(item.get("list_last_post", "")).strip(),
                "source_queries": [str(value).strip() for value in item.get("source_queries", []) if str(value).strip()],
                "source_query_tags": [
                    str(value).strip() for value in item.get("source_query_tags", []) if str(value).strip()
                ],
            }
        )
    return seeds


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _clip_text(text: str, limit: int) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: max(0, limit - 3)].rstrip() + "..."


def _parse_int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits or 0)


def _parse_timestamp(text: str) -> str:
    match = re.search(MONTH_PATTERN, text or "")
    if match:
        return match.group(0)
    return " ".join(str(text or "").split())


def _fetch_html(
    session: requests.Session,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    sleep_seconds: float = 0.0,
    max_attempts: int = 4,
) -> str:
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = session.get(url, params=params, timeout=(15, 30))
            response.raise_for_status()
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)
            return response.text
        except requests.RequestException as exc:
            last_error = exc
            if attempt >= max_attempts:
                break
            time.sleep(min(1.5 * attempt, 5.0))
    assert last_error is not None
    raise last_error


def _parse_search_page(html: str, *, source_query: str, source_query_tags: list[str]) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, Any]] = []
    for node in soup.select(".forum_topic"):
        title_node = node.select_one(".forum_topic_name")
        link_node = node.select_one(".forum_topic_overlay")
        if not title_node or not link_node:
            continue
        title = " ".join(title_node.get_text(" ", strip=True).split())
        if title.startswith("PINNED:"):
            continue
        thread_url = str(link_node.get("href", "")).strip()
        if not thread_url:
            continue
        results.append(
            {
                "thread_url": urljoin(BASE_DISCUSSIONS_URL, thread_url),
                "source_title": title,
                "list_reply_count": _parse_int(
                    node.select_one(".forum_topic_reply_count").get_text(" ", strip=True)
                    if node.select_one(".forum_topic_reply_count")
                    else ""
                ),
                "op_author": (
                    " ".join(node.select_one(".forum_topic_op").get_text(" ", strip=True).split())
                    if node.select_one(".forum_topic_op")
                    else ""
                ),
                "list_last_post": (
                    " ".join(node.select_one(".forum_topic_lastpost").get_text(" ", strip=True).split())
                    if node.select_one(".forum_topic_lastpost")
                    else ""
                ),
                "source_queries": [source_query],
                "source_query_tags": list(source_query_tags),
            }
        )
    return results


def _looks_like_help_title(title: str) -> bool:
    lowered = _normalize_text(title)
    return any(marker in lowered for marker in HELP_TITLE_MARKERS)


def _parse_forum_page(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, Any]] = []
    for node in soup.select(".forum_topic"):
        title_node = node.select_one(".forum_topic_name")
        link_node = node.select_one(".forum_topic_overlay")
        if not title_node or not link_node:
            continue
        title = " ".join(title_node.get_text(" ", strip=True).split())
        if title.startswith("PINNED:") or not _looks_like_help_title(title):
            continue
        thread_url = str(link_node.get("href", "")).strip()
        if not thread_url:
            continue
        results.append(
            {
                "thread_url": urljoin(BASE_DISCUSSIONS_URL, thread_url),
                "source_title": title,
                "list_reply_count": _parse_int(
                    node.select_one(".forum_topic_reply_count").get_text(" ", strip=True)
                    if node.select_one(".forum_topic_reply_count")
                    else ""
                ),
                "op_author": (
                    " ".join(node.select_one(".forum_topic_op").get_text(" ", strip=True).split())
                    if node.select_one(".forum_topic_op")
                    else ""
                ),
                "list_last_post": (
                    " ".join(node.select_one(".forum_topic_lastpost").get_text(" ", strip=True).split())
                    if node.select_one(".forum_topic_lastpost")
                    else ""
                ),
                "source_queries": ["forum_scan"],
                "source_query_tags": ["forum_scan"],
            }
        )
    return results


def _discover_threads(
    session: requests.Session,
    queries: list[dict[str, Any]],
    *,
    max_queries: int,
    pages_per_query: int,
    threads_per_query: int,
    max_threads: int,
    sleep_seconds: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    discovered: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    for query_item in queries[:max_queries]:
        query = query_item["query"]
        tags = query_item["tags"]
        kept_for_query = 0
        for page in range(1, pages_per_query + 1):
            try:
                html = _fetch_html(
                    session,
                    SEARCH_URL,
                    params={
                        "q": query,
                        "gidforum": FORUM_GID,
                        "include_deleted": "1",
                        "p": page,
                    },
                    sleep_seconds=sleep_seconds,
                )
            except requests.RequestException as exc:
                errors.append(
                    {
                        "stage": "search",
                        "query": query,
                        "page": page,
                        "url": SEARCH_URL,
                        "error": repr(exc),
                    }
                )
                continue
            page_results = _parse_search_page(html, source_query=query, source_query_tags=tags)
            if not page_results:
                break
            for result in page_results:
                if kept_for_query >= threads_per_query or len(discovered) >= max_threads:
                    break
                thread_url = result["thread_url"]
                existing = discovered.get(thread_url)
                if existing is None:
                    discovered[thread_url] = result
                    kept_for_query += 1
                    continue
                existing["list_reply_count"] = max(
                    int(existing.get("list_reply_count", 0)),
                    int(result.get("list_reply_count", 0)),
                )
                existing["source_queries"] = sorted(
                    {str(item) for item in existing.get("source_queries", []) + result.get("source_queries", [])}
                )
                existing["source_query_tags"] = sorted(
                    {str(item) for item in existing.get("source_query_tags", []) + result.get("source_query_tags", [])}
                )
            if kept_for_query >= threads_per_query or len(discovered) >= max_threads:
                break
    discovered_list = list(discovered.values())
    discovered_list.sort(
        key=lambda item: (
            -len(item.get("source_queries", [])),
            -int(item.get("list_reply_count", 0)),
            str(item.get("source_title", "")).lower(),
        )
    )
    return discovered_list[:max_threads], errors


def _discover_threads_from_forum_scan(
    session: requests.Session,
    *,
    forum_pages: int,
    max_threads: int,
    sleep_seconds: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    discovered: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    for page in range(1, forum_pages + 1):
        url = BASE_DISCUSSIONS_URL if page == 1 else f"{BASE_DISCUSSIONS_URL}?fp={page}"
        try:
            html = _fetch_html(session, url, sleep_seconds=sleep_seconds)
        except requests.RequestException as exc:
            errors.append(
                {
                    "stage": "forum_scan",
                    "page": page,
                    "url": url,
                    "error": repr(exc),
                }
            )
            continue
        for result in _parse_forum_page(html):
            existing = discovered.get(result["thread_url"])
            if existing is None:
                discovered[result["thread_url"]] = result
                continue
            existing["list_reply_count"] = max(
                int(existing.get("list_reply_count", 0)),
                int(result.get("list_reply_count", 0)),
            )
        if len(discovered) >= max_threads:
            break

    discovered_list = list(discovered.values())
    discovered_list.sort(
        key=lambda item: (
            -int(item.get("list_reply_count", 0)),
            str(item.get("source_title", "")).lower(),
        )
    )
    return discovered_list[:max_threads], errors


def _merge_discovered_threads(*groups: list[dict[str, Any]], max_threads: int) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for group in groups:
        for item in group:
            thread_url = str(item.get("thread_url", "")).strip()
            if not thread_url:
                continue
            existing = merged.get(thread_url)
            if existing is None:
                merged[thread_url] = dict(item)
                continue
            existing["list_reply_count"] = max(
                int(existing.get("list_reply_count", 0)),
                int(item.get("list_reply_count", 0)),
            )
            existing["source_queries"] = sorted(
                {str(value) for value in existing.get("source_queries", []) + item.get("source_queries", [])}
            )
            existing["source_query_tags"] = sorted(
                {str(value) for value in existing.get("source_query_tags", []) + item.get("source_query_tags", [])}
            )
    merged_list = list(merged.values())
    merged_list.sort(
        key=lambda item: (
            -len(item.get("source_queries", [])),
            -int(item.get("list_reply_count", 0)),
            str(item.get("source_title", "")).lower(),
        )
    )
    return merged_list[:max_threads]


def _parse_thread_page(html: str, *, comments_per_thread: int) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    topic_node = soup.select_one(".topic")
    op_node = soup.select_one(".forum_op")
    op_header = op_node.select_one(".forum_op_header") if op_node else None
    op_content = op_node.select_one(".content") if op_node else None

    comments: list[dict[str, Any]] = []
    for node in soup.select(".commentthread_comment")[:comments_per_thread]:
        content_node = node.select_one(".commentthread_comment_text")
        content = content_node.get_text("\n", strip=True) if content_node else ""
        content = content.replace("\r\n", "\n").strip()
        comments.append(
            {
                "author": (
                    " ".join(node.select_one(".commentthread_author_link").get_text(" ", strip=True).split())
                    if node.select_one(".commentthread_author_link")
                    else ""
                ),
                "posted_at": (
                    " ".join(node.select_one(".commentthread_comment_timestamp").get_text(" ", strip=True).split())
                    if node.select_one(".commentthread_comment_timestamp")
                    else ""
                ),
                "content": content,
            }
        )

    return {
        "source_title": " ".join(topic_node.get_text(" ", strip=True).split()) if topic_node else "",
        "author_name": (
            " ".join(op_node.select_one(".forum_op_author").get_text(" ", strip=True).split())
            if op_node and op_node.select_one(".forum_op_author")
            else ""
        ),
        "posted_at": _parse_timestamp(op_header.get_text(" ", strip=True) if op_header else ""),
        "raw_user_text": op_content.get_text("\n", strip=True) if op_content else "",
        "comments": comments,
    }


def _infer_case_type(text: str) -> str:
    lowered = _normalize_text(text)
    for case_type, markers in CASE_TYPE_RULES:
        if any(marker in lowered for marker in markers):
            return case_type
    return "where_next"


def _infer_scene_guess(text: str) -> str:
    lowered = _normalize_text(text)
    for scene_name, markers in SCENE_RULES:
        if any(marker in lowered for marker in markers):
            return scene_name
    return ""


def _infer_game_scope(text: str) -> str:
    lowered = _normalize_text(text)
    if any(token in lowered for token in ("echoes of the eye", "starlit cove", "endless canyon", "shrouded woodland")):
        return "dlc"
    if any(token in lowered for token in ("ash twin", "quantum moon", "vessel", "black hole forge", "high energy lab")):
        return "mainline"
    return "unknown"


def _infer_spoiler_stage(text: str) -> str:
    lowered = _normalize_text(text)
    if any(token in lowered for token in ("ending", "final route", "eye of the universe", "true ending")):
        return "explicit"
    if any(
        token in lowered
        for token in ("ash twin project", "vessel", "eye coordinates", "quantum moon", "sixth location", "prisoner")
    ):
        return "late_game"
    if any(token in lowered for token in ("spoiler", "starlit cove", "endless canyon", "archive", "well")):
        return "normal"
    return "none"


def _infer_emotion(text: str) -> str:
    lowered = _normalize_text(text)
    if any(token in lowered for token in ("scary", "terrifying", "afraid", "creepy")):
        return "fear"
    if any(token in lowered for token in ("frustrating", "banging my head", "demotivated", "too hard", "stupid")):
        return "frustration"
    if any(token in lowered for token in ("confusing", "lost", "no idea", "don't understand")):
        return "confusion"
    return ""


def _looks_like_help_thread(title: str, body: str) -> bool:
    lowered = _normalize_text(f"{title} {body}")
    return any(marker in lowered for marker in HELP_TITLE_MARKERS)


def _build_normalized_question(title: str, body: str) -> str:
    clean_title = " ".join(str(title or "").split())
    if clean_title and len(clean_title) >= 8:
        return clean_title
    first_line = next((line.strip() for line in str(body or "").splitlines() if line.strip()), "")
    return _clip_text(first_line, 160)


def _build_blocked_point(body: str) -> str:
    first_line = next((line.strip() for line in str(body or "").splitlines() if line.strip()), "")
    return _clip_text(first_line, 220)


def _extract_prompt_tags(text: str) -> list[str]:
    lowered = _normalize_text(text)
    tags: list[str] = []
    for tag, markers in PROMPT_SIGNAL_RULES:
        if any(marker in lowered for marker in markers):
            tags.append(tag)
    return tags


def _build_prompt_takeaway(tags: list[str]) -> str:
    takeaways = [PROMPT_TAKEAWAY_MAP[tag] for tag in tags if tag in PROMPT_TAKEAWAY_MAP]
    deduped: list[str] = []
    for item in takeaways:
        if item not in deduped:
            deduped.append(item)
    return " ".join(deduped)


def _build_case_record(thread: dict[str, Any]) -> dict[str, Any]:
    text_pool = f"{thread.get('source_title', '')}\n{thread.get('raw_user_text', '')}"
    helpful_replies = thread.get("helpful_replies", [])
    reply_style_tags: list[str] = []
    for reply in helpful_replies:
        for tag in reply.get("style_tags", []):
            if tag not in reply_style_tags:
                reply_style_tags.append(tag)

    return {
        "source_platform": "steam_discussions",
        "source_type": "thread",
        "source_url": thread.get("thread_url", ""),
        "source_title": thread.get("source_title", ""),
        "author_name": thread.get("author_name", ""),
        "posted_at": thread.get("posted_at", ""),
        "engagement_hint": f"reply_count={thread.get('list_reply_count', 0)}",
        "source_query": thread.get("source_queries", []),
        "source_query_tags": thread.get("source_query_tags", []),
        "game_scope": _infer_game_scope(text_pool),
        "raw_user_text": thread.get("raw_user_text", ""),
        "normalized_question": _build_normalized_question(
            thread.get("source_title", ""),
            thread.get("raw_user_text", ""),
        ),
        "case_type": _infer_case_type(text_pool),
        "scene_guess": _infer_scene_guess(text_pool),
        "blocked_point": _build_blocked_point(thread.get("raw_user_text", "")),
        "spoiler_stage": _infer_spoiler_stage(text_pool),
        "emotion": _infer_emotion(text_pool),
        "is_valid_case": bool(_looks_like_help_thread(thread.get("source_title", ""), thread.get("raw_user_text", ""))),
        "invalid_reason": "",
        "reply_style_tags": reply_style_tags,
        "prompt_takeaway": _build_prompt_takeaway(reply_style_tags),
        "helpful_reply_count": len(helpful_replies),
        "helpful_reply_examples": [
            _clip_text(str(reply.get("content", "")), 220) for reply in helpful_replies[:3] if str(reply.get("content", "")).strip()
        ],
        "notes": "",
        "tags": sorted({"outer_wilds", *thread.get("source_query_tags", [])}),
    }


def _extract_prompt_signals(thread: dict[str, Any]) -> list[dict[str, Any]]:
    signals: list[dict[str, Any]] = []
    for comment in thread.get("comments", []):
        content = str(comment.get("content", "")).strip()
        if not content:
            continue
        style_tags = _extract_prompt_tags(content)
        if not style_tags:
            continue
        signals.append(
            {
                "thread_url": thread.get("thread_url", ""),
                "source_title": thread.get("source_title", ""),
                "reply_author": comment.get("author", ""),
                "posted_at": comment.get("posted_at", ""),
                "reply_text": content,
                "style_tags": style_tags,
                "prompt_takeaway": _build_prompt_takeaway(style_tags),
                "source_queries": thread.get("source_queries", []),
                "source_query_tags": thread.get("source_query_tags", []),
            }
        )
    return signals


def _collect_threads(
    session: requests.Session,
    discovered_threads: list[dict[str, Any]],
    *,
    comments_per_thread: int,
    sleep_seconds: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    thread_records: list[dict[str, Any]] = []
    case_records: list[dict[str, Any]] = []
    prompt_signals: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for candidate in discovered_threads:
        try:
            html = _fetch_html(session, candidate["thread_url"], sleep_seconds=sleep_seconds)
        except requests.RequestException as exc:
            errors.append(
                {
                    "stage": "thread",
                    "thread_url": candidate.get("thread_url", ""),
                    "source_title": candidate.get("source_title", ""),
                    "error": repr(exc),
                }
            )
            continue
        parsed = _parse_thread_page(html, comments_per_thread=comments_per_thread)
        thread_record = dict(candidate)
        thread_record.update(parsed)
        thread_record["helpful_replies"] = _extract_prompt_signals(thread_record)
        thread_records.append(thread_record)

        case_record = _build_case_record(thread_record)
        case_records.append(case_record)
        prompt_signals.extend(thread_record["helpful_replies"])

    return thread_records, case_records, prompt_signals, errors


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _build_summary_markdown(
    *,
    query_file: Path,
    seed_file: Path | None,
    discovered_threads: list[dict[str, Any]],
    thread_records: list[dict[str, Any]],
    case_records: list[dict[str, Any]],
    prompt_signals: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> str:
    case_type_counts = Counter(str(item.get("case_type", "")).strip() for item in case_records if item.get("case_type"))
    scene_counts = Counter(str(item.get("scene_guess", "")).strip() for item in case_records if item.get("scene_guess"))
    prompt_tag_counts = Counter(tag for item in prompt_signals for tag in item.get("style_tags", []))

    lines = [
        "# Steam Help Thread Collection",
        "",
        f"- generated_at: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}",
        f"- query_file: {query_file}",
        f"- seed_file: {seed_file if seed_file else 'not used'}",
        f"- discovered_threads: {len(discovered_threads)}",
        f"- fetched_threads: {len(thread_records)}",
        f"- case_candidates: {len(case_records)}",
        f"- helpful_replies: {len(prompt_signals)}",
        f"- fetch_errors: {len(errors)}",
        "",
        "## Top Case Types",
    ]
    if case_type_counts:
        for name, count in case_type_counts.most_common(8):
            lines.append(f"- {name}: {count}")
    else:
        lines.append("- none")

    lines.extend(["", "## Top Scenes"])
    if scene_counts:
        for name, count in scene_counts.most_common(8):
            lines.append(f"- {name}: {count}")
    else:
        lines.append("- none")

    lines.extend(["", "## Top Prompt Tags"])
    if prompt_tag_counts:
        for name, count in prompt_tag_counts.most_common(8):
            lines.append(f"- {name}: {count}")
    else:
        lines.append("- none")

    lines.extend(["", "## Sample Threads"])
    for item in thread_records[:10]:
        lines.append(
            "- "
            f"{item.get('source_title', '')} | "
            f"reply_count={item.get('list_reply_count', 0)} | "
            f"queries={', '.join(item.get('source_queries', []))} | "
            f"helpful_replies={len(item.get('helpful_replies', []))}"
        )

    if errors:
        lines.extend(["", "## Sample Errors"])
        for item in errors[:8]:
            lines.append(
                "- "
                f"stage={item.get('stage', '')} | "
                f"url={item.get('thread_url', item.get('url', ''))} | "
                f"error={item.get('error', '')}"
            )

    return "\n".join(lines).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect Steam help threads for Outer Wilds.")
    parser.add_argument(
        "--query-file",
        default=str(ADAPTER_DIR / "data" / "steam_help_queries.json"),
        help="Path to the Steam search query JSON file.",
    )
    parser.add_argument(
        "--seed-file",
        default=str(ADAPTER_DIR / "data" / "steam_help_seed_urls.json"),
        help="Optional JSON file containing fallback Steam thread URLs.",
    )
    parser.add_argument(
        "--seed-only",
        action="store_true",
        help="Skip search and forum discovery, and only use seed URLs.",
    )
    parser.add_argument("--max-queries", type=int, default=8, help="How many search queries to use.")
    parser.add_argument("--pages-per-query", type=int, default=2, help="How many search result pages to scan per query.")
    parser.add_argument("--threads-per-query", type=int, default=8, help="How many threads to keep per query.")
    parser.add_argument("--max-threads", type=int, default=40, help="Overall cap on fetched threads.")
    parser.add_argument("--forum-pages", type=int, default=8, help="How many forum list pages to scan as fallback.")
    parser.add_argument("--comments-per-thread", type=int, default=10, help="How many comments to parse per thread page.")
    parser.add_argument("--sleep-ms", type=int, default=150, help="Delay between HTTP requests in milliseconds.")
    args = parser.parse_args()

    query_file = Path(args.query_file).resolve()
    seed_file = Path(args.seed_file).resolve()
    queries = _load_queries(query_file)
    seed_urls = _load_seed_urls(seed_file)
    if not queries:
        raise SystemExit("No valid Steam search queries were found.")

    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    sleep_seconds = max(0, args.sleep_ms) / 1000.0

    discovered_threads: list[dict[str, Any]] = []
    discovery_errors: list[dict[str, Any]] = []
    forum_discovered: list[dict[str, Any]] = []
    forum_errors: list[dict[str, Any]] = []
    if not args.seed_only:
        discovered_threads, discovery_errors = _discover_threads(
            session,
            queries,
            max_queries=max(1, args.max_queries),
            pages_per_query=max(1, args.pages_per_query),
            threads_per_query=max(1, args.threads_per_query),
            max_threads=max(1, args.max_threads),
            sleep_seconds=sleep_seconds,
        )
        forum_discovered, forum_errors = _discover_threads_from_forum_scan(
            session,
            forum_pages=max(1, args.forum_pages),
            max_threads=max(1, args.max_threads),
            sleep_seconds=sleep_seconds,
        )
    discovered_threads = _merge_discovered_threads(
        discovered_threads,
        forum_discovered,
        seed_urls,
        max_threads=max(1, args.max_threads),
    )
    thread_records, case_records, prompt_signals, thread_errors = _collect_threads(
        session,
        discovered_threads,
        comments_per_thread=max(1, args.comments_per_thread),
        sleep_seconds=sleep_seconds,
    )
    all_errors = discovery_errors + forum_errors + thread_errors

    discovery_path = _runtime_path("steam_help_threads_discovery.json")
    threads_path = _runtime_path("steam_help_threads_threads.json")
    cases_path = _runtime_path("steam_help_threads_cases.json")
    prompt_path = _runtime_path("steam_help_threads_prompt_signals.json")
    errors_path = _runtime_path("steam_help_threads_errors.json")
    summary_path = _runtime_path("steam_help_threads_summary.md")

    _write_json(discovery_path, discovered_threads)
    _write_json(threads_path, thread_records)
    _write_json(cases_path, case_records)
    _write_json(prompt_path, prompt_signals)
    _write_json(errors_path, all_errors)
    summary_path.write_text(
        _build_summary_markdown(
            query_file=query_file,
            seed_file=seed_file if seed_urls else None,
            discovered_threads=discovered_threads,
            thread_records=thread_records,
            case_records=case_records,
            prompt_signals=prompt_signals,
            errors=all_errors,
        ),
        encoding="utf-8",
    )

    print("Steam help thread collection completed.")
    print(f"discovery: {discovery_path}")
    print(f"threads:   {threads_path}")
    print(f"cases:     {cases_path}")
    print(f"prompts:   {prompt_path}")
    print(f"errors:    {errors_path}")
    print(f"summary:   {summary_path}")
    print(
        "counts: "
        f"discovered={len(discovered_threads)}, "
        f"fetched={len(thread_records)}, "
        f"case_candidates={len(case_records)}, "
        f"helpful_replies={len(prompt_signals)}, "
        f"errors={len(all_errors)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
