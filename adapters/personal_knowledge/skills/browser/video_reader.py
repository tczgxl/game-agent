from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from html import unescape
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import requests
import project_config

from chromium_devtools import read_current_browser_page
from webpage_reader import _clean_text, _clip, _load_ai_client, extract_url_from_text, fetch_webpage


VIDEO_REQUEST_TERMS = (
    "视频",
    "字幕",
    "转录",
    "讲了什么",
    "视频页",
    "视频内容",
    "爬视频",
    "读视频",
    "看视频",
    "up主",
    "b站",
    "bilibili",
    "youtube",
    "caption",
    "captions",
    "subtitle",
    "subtitles",
    "transcript",
    "video",
)
VIDEO_HOSTS = (
    "bilibili.com",
    "b23.tv",
    "youtube.com",
    "youtu.be",
    "douyin.com",
    "v.qq.com",
    "ixigua.com",
)
JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
JSON_LD_RE = re.compile(r'(?is)<script[^>]+type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>')
META_WITH_NAME_RE = r'(?is)<meta[^>]+(?:name|property|itemprop)\s*=\s*["\']{key}["\'][^>]+content\s*=\s*["\'](.*?)["\']'
META_WITH_CONTENT_RE = r'(?is)<meta[^>]+content\s*=\s*["\'](.*?)["\'][^>]+(?:name|property|itemprop)\s*=\s*["\']{key}["\']'
YOUTUBE_ID_RE = re.compile(r'"videoId":"([A-Za-z0-9_-]{11})"')
BILIBILI_VIDEO_RE = re.compile(r'(?:https?:)?//www\.bilibili\.com/video/((?:BV[0-9A-Za-z]+)|(?:av\d+))')
BILIBILI_BVID_RE = re.compile(r'"bvid"\s*:\s*"(BV[0-9A-Za-z]+)"')
BILIBILI_CID_RE = re.compile(r'"cid"\s*:\s*(\d+)')
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
BILI_BRIDGE_TIMEOUT_SECONDS = 8


def _build_browser_help_lines(browser_page: dict[str, object] | None = None) -> list[str]:
    if not isinstance(browser_page, dict):
        return []

    lines: list[str] = []
    browser_error = str(browser_page.get("error", "") or "").strip()
    if browser_error:
        lines.append(f"本地浏览器直读状态：{browser_error}")

    raw_hint_lines = browser_page.get("hint_lines", [])
    if isinstance(raw_hint_lines, list):
        for item in raw_hint_lines:
            line = str(item or "").strip()
            if line and line not in lines:
                lines.append(line)
    return lines


def looks_like_video_request(user_text: str = "") -> bool:
    clean = str(user_text or "").strip().lower()
    if not clean:
        return False
    url = extract_url_from_text(clean)
    if url and looks_like_video_url(url):
        return True
    return any(term in clean for term in VIDEO_REQUEST_TERMS)


def looks_like_video_url(url: str = "") -> bool:
    parsed = urlparse(str(url or "").strip())
    host = parsed.netloc.lower()
    if any(item in host for item in VIDEO_HOSTS):
        return True
    path = parsed.path.lower()
    return "video" in path or "watch" in path or "shorts" in path


def extract_video_clues_from_image(image_base64: str = "", user_text: str = "") -> dict[str, object]:
    image_base64 = str(image_base64 or "").strip()
    if not image_base64:
        return _empty_vision_result("missing image")

    client, model = _load_ai_client()
    if client is None or not model:
        return _empty_vision_result("missing ai client")

    prompt = (
        "You are reading a screenshot of a browser tab, webpage, or video page. "
        "Extract reliable clues that help locate and understand the current video. "
        "Return only one JSON object with keys: "
        "url, platform, page_type, title, creator, visible_subtitles, visible_text, search_query, confidence. "
        "Use an empty string when a field is not reliable. Arrays must contain short strings."
    )
    if str(user_text or "").strip():
        prompt += f" User request: {str(user_text or '').strip()}"

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "Be precise. Return only JSON."},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                    ],
                },
            ],
            max_tokens=400,
        )
        raw = ""
        choices = getattr(response, "choices", None)
        if isinstance(choices, list) and choices:
            message = getattr(choices[0], "message", None)
            raw = str(getattr(message, "content", "") or "").strip()
        parsed = _parse_json_response(raw)
        parsed["raw"] = raw
        parsed["error"] = ""
        return parsed
    except Exception as error:
        return _empty_vision_result(str(error))


def read_video_page(
    *,
    url: str = "",
    user_text: str = "",
    runtime_capture: dict[str, str] | None = None,
) -> dict[str, object]:
    browser_page = {}
    try:
        browser_page = read_current_browser_page(url=url, user_text=user_text, require_video=True)
    except Exception:
        browser_page = {}
    if str(browser_page.get("status", "")).strip() == "ok":
        merged = extract_video_metadata(
            page=browser_page,
            requested_url=str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip(),
        )
        fetched_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        cache_record = dict(merged)
        cache_record["source"] = str(browser_page.get("source", "") or "browser_devtools").strip()
        cache_record["requested_url"] = str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip()
        cache_record["fetched_at"] = fetched_at
        cache_record["page"] = {
            "final_url": str(browser_page.get("final_url", "") or ""),
            "content_type": str(browser_page.get("content_type", "") or ""),
            "title": str(browser_page.get("title", "") or ""),
            "description": str(browser_page.get("description", "") or ""),
            "headings": browser_page.get("headings", []),
        }
        saved_paths = save_video_cache(cache_record)
        result = build_video_tool_result(
            url=str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip(),
            source=str(browser_page.get("source", "") or "browser_devtools").strip(),
            data=merged,
            saved_paths=saved_paths,
        )
        result["fetched_at"] = fetched_at
        result["browser_name"] = str(browser_page.get("browser_name", "") or "").strip()
        result["debug_port"] = int(browser_page.get("debug_port", 0) or 0)
        return result

    resolved_url = extract_url_from_text(url) or extract_url_from_text(user_text)
    source = "user_url" if resolved_url else ""
    vision_clues: dict[str, object] | None = None

    if not resolved_url and isinstance(runtime_capture, dict):
        image_base64 = str(runtime_capture.get("image_base64", "")).strip()
        if image_base64:
            vision_clues = extract_video_clues_from_image(
                image_base64=image_base64,
                user_text=user_text or str(runtime_capture.get("user_text", "")).strip(),
            )
            resolved_url = extract_url_from_text(str(vision_clues.get("url", "") or "").strip())
            if resolved_url:
                source = "vision_url"
            else:
                search_result = resolve_video_url_from_clues(
                    vision_clues,
                    user_text=user_text or str(runtime_capture.get("user_text", "")).strip(),
                )
                resolved_url = str(search_result.get("url", "") or "").strip()
                if resolved_url:
                    source = str(search_result.get("source", "") or "vision_search").strip()

    if not resolved_url:
        if _has_vision_video_content(vision_clues):
            return build_vision_only_video_result(
                vision_clues=vision_clues,
                status="vision_only",
                source="vision_only",
                reason="Could not recover a reliable URL, but extracted video clues from the screenshot.",
            )
        help_lines = [
            "还没有拿到可靠的视频链接，暂时无法抓取完整视频页。",
            "现在可以把浏览器地址栏露出来，或者直接把视频 URL 发给我。",
            "如果截图里已经有标题或字幕，我也可以先做一份局部识别版。",
        ]
        help_lines.extend(_build_browser_help_lines(browser_page))

        return {
            "status": "needs_url",
            "source": "unresolved",
            "url": "",
            "final_url": "",
            "title": "",
            "creator": "",
            "platform": "",
            "published_at": "",
            "duration": "",
            "transcript_text": "",
            "transcript_chars": 0,
            "transcript_source": "",
            "cache_json_path": "",
            "cache_text_path": "",
            "content_preview": "\n".join(help_lines).strip(),
            "error": "missing video url",
        }

    vision_clues = vision_clues if isinstance(vision_clues, dict) else {}
    try:
        page = fetch_webpage(resolved_url)
    except Exception as error:
        if _has_vision_video_content(vision_clues):
            partial = build_vision_only_video_result(
                vision_clues=vision_clues,
                status="vision_only",
                source=source or "vision_only",
                reason=f"Video page fetch failed after URL recovery: {error}",
                resolved_url=resolved_url,
            )
            partial["fetch_error"] = str(error)
            return partial
        return {
            "status": "fetch_error",
            "source": source or "user_url",
            "url": resolved_url,
            "final_url": resolved_url,
            "title": "",
            "creator": "",
            "platform": "",
            "published_at": "",
            "duration": "",
            "transcript_text": "",
            "transcript_chars": 0,
            "transcript_source": "",
            "cache_json_path": "",
            "cache_text_path": "",
            "content_preview": f"视频页抓取失败：{error}",
            "error": str(error),
        }

    merged = extract_video_metadata(page=page, requested_url=resolved_url)
    merged = _merge_video_clues(merged, vision_clues)
    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    cache_record = dict(merged)
    cache_record["source"] = source or "user_url"
    cache_record["requested_url"] = resolved_url
    cache_record["fetched_at"] = fetched_at
    cache_record["page"] = {
        "final_url": str(page.get("final_url", resolved_url) or resolved_url),
        "content_type": str(page.get("content_type", "") or ""),
        "title": str(page.get("title", "") or ""),
        "description": str(page.get("description", "") or ""),
        "headings": page.get("headings", []),
    }
    saved_paths = save_video_cache(cache_record)
    result = build_video_tool_result(url=resolved_url, source=source or "user_url", data=merged, saved_paths=saved_paths)
    result["fetched_at"] = fetched_at
    return result


def extract_video_metadata(*, page: dict[str, object], requested_url: str) -> dict[str, object]:
    parsed_url = urlparse(str(page.get("final_url", requested_url) or requested_url))
    host = parsed_url.netloc.lower()
    if "bilibili.com" in host or "b23.tv" in host:
        data = {
            "title": "",
            "description": "",
            "creator": "",
            "platform": "Bilibili",
            "published_at": "",
            "duration": "",
            "transcript_text": "",
            "transcript_source": "",
            "page_text_excerpt": "",
        }
        data = _merge_data(data, _extract_bilibili_data(page, requested_url))
        if not str(data.get("title", "") or "").strip():
            data["title"] = str(page.get("title", "") or "").strip()
        if not str(data.get("description", "") or "").strip():
            data["description"] = str(page.get("description", "") or "").strip()
    else:
        data = _extract_generic_video_data(page, requested_url)
        if "youtube.com" in host or "youtu.be" in host:
            data = _merge_data(data, _extract_youtube_data(page, requested_url))

    if not str(data.get("transcript_text", "") or "").strip():
        fallback_text = _clean_text(str(page.get("text", "") or ""))
        if fallback_text:
            data["page_text_excerpt"] = _clip(fallback_text, 1800)
    data["final_url"] = str(page.get("final_url", requested_url) or requested_url)
    data["content_type"] = str(page.get("content_type", "") or "")
    data["page_title"] = str(page.get("title", "") or "")
    data["page_description"] = str(page.get("description", "") or "")
    data["headings"] = page.get("headings", []) if isinstance(page.get("headings"), list) else []
    return data


def save_video_cache(result: dict[str, object], adapter_dir: str = "") -> dict[str, str]:
    base_dir = adapter_dir or str(Path(__file__).resolve().parent.parent)
    cache_dir = Path(project_config.get_adapter_runtime_subdir(base_dir, "video_cache", create=True))
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    json_path = cache_dir / f"video_{stamp}.json"
    txt_path = cache_dir / f"video_{stamp}.txt"
    transcript = str(result.get("transcript_text", "") or "").strip() or str(result.get("page_text_excerpt", "") or "").strip()
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path.write_text(transcript, encoding="utf-8")
    (cache_dir / "latest_video.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (cache_dir / "latest_video.txt").write_text(transcript, encoding="utf-8")
    return {"json_path": str(json_path), "text_path": str(txt_path)}


def build_video_tool_result(*, url: str, source: str, data: dict[str, object], saved_paths: dict[str, str]) -> dict[str, object]:
    title = str(data.get("title", "") or "").strip()
    creator = str(data.get("creator", "") or "").strip()
    platform = str(data.get("platform", "") or "").strip()
    published_at = str(data.get("published_at", "") or "").strip()
    duration = str(data.get("duration", "") or "").strip()
    transcript_text = str(data.get("transcript_text", "") or "").strip()
    transcript_source = str(data.get("transcript_source", "") or "").strip()
    excerpt = str(data.get("page_text_excerpt", "") or "").strip()
    preview_lines = []
    if title:
        preview_lines.append(f"标题：{title}")
    if creator:
        preview_lines.append(f"作者：{creator}")
    if platform:
        preview_lines.append(f"平台：{platform}")
    if published_at:
        preview_lines.append(f"发布时间：{published_at}")
    if duration:
        preview_lines.append(f"时长：{duration}")
    if transcript_source:
        preview_lines.append(f"字幕来源：{transcript_source}")
    if transcript_text:
        preview_lines.append(f"字幕摘录：{_clip(transcript_text, 900)}")
    elif excerpt:
        preview_lines.append(f"页面文本摘录：{_clip(excerpt, 900)}")
    if saved_paths.get("text_path"):
        preview_lines.append(f"缓存文本：{saved_paths['text_path']}")

    return {
        "status": "ok",
        "source": source,
        "url": url,
        "final_url": str(data.get("final_url", url) or url),
        "title": title,
        "creator": creator,
        "platform": platform,
        "published_at": published_at,
        "duration": duration,
        "description": str(data.get("description", "") or "").strip(),
        "transcript_text": transcript_text,
        "transcript_chars": len(transcript_text),
        "transcript_source": transcript_source,
        "page_text_excerpt": excerpt,
        "cache_json_path": saved_paths.get("json_path", ""),
        "cache_text_path": saved_paths.get("text_path", ""),
        "content_preview": "\n".join(preview_lines).strip(),
    }


def build_vision_only_video_result(
    *,
    vision_clues: dict[str, object] | None = None,
    status: str,
    source: str,
    reason: str,
    resolved_url: str = "",
) -> dict[str, object]:
    clues = vision_clues if isinstance(vision_clues, dict) else {}
    subtitles = _clean_lines(clues.get("visible_subtitles"))
    visible_text = _clean_lines(clues.get("visible_text"))
    transcript = "\n".join(subtitles or visible_text).strip()
    title = str(clues.get("title", "") or "").strip()
    creator = str(clues.get("creator", "") or "").strip()
    platform = str(clues.get("platform", "") or "").strip()
    preview_lines = [reason.strip()]
    if title:
        preview_lines.append(f"标题线索：{title}")
    if creator:
        preview_lines.append(f"作者线索：{creator}")
    if platform:
        preview_lines.append(f"平台线索：{platform}")
    if resolved_url:
        preview_lines.append(f"恢复链接：{resolved_url}")
    if subtitles:
        preview_lines.append(f"截图可见字幕：{_clip(' '.join(subtitles), 700)}")
    elif visible_text:
        preview_lines.append(f"截图可见文本：{_clip(' '.join(visible_text), 700)}")
    return {
        "status": status,
        "source": source,
        "url": resolved_url,
        "final_url": resolved_url,
        "title": title,
        "creator": creator,
        "platform": platform,
        "published_at": "",
        "duration": "",
        "description": "",
        "transcript_text": transcript,
        "transcript_chars": len(transcript),
        "transcript_source": "vision_screenshot",
        "page_text_excerpt": "",
        "cache_json_path": "",
        "cache_text_path": "",
        "content_preview": "\n".join(preview_lines).strip(),
        "vision_search_query": str(clues.get("search_query", "") or "").strip(),
    }


def resolve_video_url_from_clues(clues: dict[str, object] | None = None, user_text: str = "") -> dict[str, str]:
    payload = clues if isinstance(clues, dict) else {}
    query = str(payload.get("search_query", "") or "").strip()
    title = str(payload.get("title", "") or "").strip()
    creator = str(payload.get("creator", "") or "").strip()
    platform = str(payload.get("platform", "") or "").strip().lower()
    user_lower = str(user_text or "").strip().lower()
    if not query:
        query = " ".join(part for part in (title, creator) if part).strip()
    if not query:
        text_bits = _clean_lines(payload.get("visible_text"))
        if text_bits:
            query = " ".join(text_bits[:3]).strip()
    if not query:
        return {"url": "", "source": "", "error": "missing search query"}

    try:
        if "bilibili" in platform or "b站" in platform or "bilibili" in user_lower or "b站" in user_lower:
            found = _search_bilibili_video(query)
            if found:
                return {"url": found, "source": "vision_search_bilibili", "error": ""}
        if "youtube" in platform or "youtube" in user_lower or "youtu" in user_lower:
            found = _search_youtube_video(query)
            if found:
                return {"url": found, "source": "vision_search_youtube", "error": ""}
        for finder in (_search_bilibili_video, _search_youtube_video):
            found = finder(query)
            if found:
                return {"url": found, "source": "vision_search", "error": ""}
    except Exception as error:
        return {"url": "", "source": "", "error": str(error)}
    return {"url": "", "source": "", "error": "no search match"}


def _search_bilibili_video(query: str) -> str:
    bridge_url = _search_bilibili_video_by_bridge(query)
    if bridge_url:
        return bridge_url

    response = requests.get(
        f"https://search.bilibili.com/all?keyword={quote_plus(query)}",
        headers=HTTP_HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    match = BILIBILI_VIDEO_RE.search(response.text)
    if not match:
        return ""
    return f"https://www.bilibili.com/video/{match.group(1)}"


def _search_bilibili_video_by_bridge(query: str) -> str:
    clean_query = str(query or "").strip()
    if not clean_query:
        return ""
    bridge_base_url = _resolve_bili_bridge_base_url()
    if not bridge_base_url:
        return ""

    try:
        response = requests.post(
            f"{bridge_base_url}/search",
            headers={"Content-Type": "application/json; charset=utf-8"},
            json={"query": clean_query},
            timeout=BILI_BRIDGE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return ""

    results = payload.get("results", []) if isinstance(payload, dict) else []
    if not isinstance(results, list):
        return ""
    for item in results:
        if not isinstance(item, dict):
            continue
        candidate_url = str(item.get("url", "") or "").strip()
        if candidate_url and ("bilibili.com/video/" in candidate_url or "b23.tv/" in candidate_url):
            return candidate_url
    return ""


def _search_youtube_video(query: str) -> str:
    response = requests.get(
        f"https://www.youtube.com/results?search_query={quote_plus(query)}",
        headers=HTTP_HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    match = YOUTUBE_ID_RE.search(response.text)
    if not match:
        return ""
    return f"https://www.youtube.com/watch?v={match.group(1)}"


def _extract_generic_video_data(page: dict[str, object], requested_url: str) -> dict[str, object]:
    html = str(page.get("html", "") or "")
    # Meta tags and JSON-LD are expected near the document head; scanning the full
    # HTML on large pages can become very expensive on some sites.
    html_head = html[:200000]
    final_url = str(page.get("final_url", requested_url) or requested_url)
    site_name = _first_non_empty(
        _extract_meta_content(html_head, "og:site_name"),
        _extract_meta_content(html_head, "twitter:site"),
    )
    title = _first_non_empty(
        _extract_meta_content(html_head, "og:title"),
        _extract_meta_content(html_head, "twitter:title"),
        str(page.get("title", "") or "").strip(),
    )
    description = _first_non_empty(
        _extract_meta_content(html_head, "og:description"),
        _extract_meta_content(html_head, "description"),
        str(page.get("description", "") or "").strip(),
    )
    creator = _first_non_empty(
        _extract_meta_content(html_head, "author"),
        _extract_meta_content(html_head, "article:author"),
    )
    published_at = _first_non_empty(
        _extract_meta_content(html_head, "article:published_time"),
        _extract_meta_content(html_head, "uploadDate"),
        _extract_meta_content(html_head, "datePublished"),
    )
    duration = _normalize_duration(
        _first_non_empty(
            _extract_meta_content(html_head, "video:duration"),
            _extract_meta_content(html_head, "duration"),
        )
    )
    data = {
        "title": title,
        "description": description,
        "creator": creator,
        "platform": _normalize_platform(final_url, site_name),
        "published_at": published_at,
        "duration": duration,
        "transcript_text": "",
        "transcript_source": "",
        "page_text_excerpt": "",
    }

    for item in _extract_json_ld_items(html_head):
        video_types = item.get("@type")
        types = [video_types] if isinstance(video_types, str) else list(video_types or [])
        lowered = {str(value).lower() for value in types}
        if "videoobject" not in lowered:
            continue
        data["title"] = _first_non_empty(str(item.get("name", "")).strip(), data.get("title", ""))
        data["description"] = _first_non_empty(str(item.get("description", "")).strip(), data.get("description", ""))
        data["published_at"] = _first_non_empty(_normalize_publish_date(item.get("uploadDate")), data.get("published_at", ""))
        data["duration"] = _first_non_empty(_normalize_duration(item.get("duration")), data.get("duration", ""))
        author = item.get("author")
        if isinstance(author, dict):
            data["creator"] = _first_non_empty(str(author.get("name", "")).strip(), data.get("creator", ""))
        elif isinstance(author, list):
            for entry in author:
                if isinstance(entry, dict) and str(entry.get("name", "")).strip():
                    data["creator"] = _first_non_empty(str(entry.get("name", "")).strip(), data.get("creator", ""))
                    break
        transcript = item.get("transcript")
        if isinstance(transcript, str) and transcript.strip():
            data["transcript_text"] = transcript.strip()
            data["transcript_source"] = "json_ld"
        break
    return data


def _extract_bilibili_data(page: dict[str, object], requested_url: str) -> dict[str, object]:
    html = str(page.get("html", "") or "")
    bvid, cid = _extract_bilibili_ids(html=html, requested_url=requested_url)
    aid = ""
    data = {"platform": "Bilibili"}

    info = _fetch_bilibili_video_info(bvid)
    if info:
        aid = str(info.get("aid", "") or "").strip()
        cid = str(info.get("cid", "") or "").strip() or cid
        data = _merge_data(
            data,
            {
                "title": str(info.get("title", "") or "").strip(),
                "description": str(info.get("description", "") or "").strip(),
                "creator": str(info.get("author", "") or "").strip(),
                "published_at": _normalize_publish_date(info.get("publish_date")),
                "duration": _normalize_duration(info.get("duration")),
            },
        )

    bridge_data = _collect_bilibili_by_bridge(requested_url=requested_url)
    if bridge_data:
        data = _merge_data(data, bridge_data)
        bridge_transcript = str(bridge_data.get("transcript_text", "") or "").strip()
        if bridge_transcript:
            data["transcript_text"] = bridge_transcript
            data["transcript_source"] = str(bridge_data.get("transcript_source", "") or "bilibili:bridge").strip()

    if str(data.get("transcript_text", "") or "").strip():
        return data

    subtitle = _fetch_bilibili_subtitle(bvid=bvid, cid=cid, aid=aid)
    if subtitle:
        data["transcript_text"] = subtitle["text"]
        data["transcript_source"] = subtitle["source"]
    return data


def _extract_bilibili_ids(*, html: str, requested_url: str) -> tuple[str, str]:
    bvid = ""
    cid = ""
    url_match = BILIBILI_VIDEO_RE.search(str(requested_url or "").strip())
    if url_match:
        bvid = str(url_match.group(1) or "").strip()

    bvid_match = BILIBILI_BVID_RE.search(str(html or ""))
    if bvid_match:
        bvid = str(bvid_match.group(1) or "").strip() or bvid

    cid_match = BILIBILI_CID_RE.search(str(html or ""))
    if cid_match:
        cid = str(cid_match.group(1) or "").strip()

    return bvid, cid


def _fetch_bilibili_video_info(bvid: str = "") -> dict[str, object]:
    clean_bvid = str(bvid or "").strip()
    if not clean_bvid:
        return {}
    try:
        response = requests.get(
            f"https://api.bilibili.com/x/web-interface/view?bvid={quote_plus(clean_bvid)}",
            headers=_bilibili_headers(bvid=clean_bvid),
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return {}

    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    payload_code = payload.get("code", -1) if isinstance(payload, dict) else -1
    if int(payload_code) != 0 or not isinstance(data, dict):
        return {}

    cid = data.get("cid")
    if not cid:
        pages = data.get("pages")
        if isinstance(pages, list) and pages:
            first_page = pages[0]
            if isinstance(first_page, dict):
                cid = first_page.get("cid")

    owner = data.get("owner", {})
    if not isinstance(owner, dict):
        owner = {}

    return {
        "aid": data.get("aid", ""),
        "bvid": data.get("bvid", clean_bvid),
        "cid": cid or "",
        "title": data.get("title", ""),
        "description": data.get("desc", ""),
        "author": owner.get("name", ""),
        "duration": data.get("duration", ""),
        "publish_date": data.get("pubdate") or data.get("ctime") or "",
    }


def _fetch_bilibili_subtitle(bvid: object, cid: object, aid: object = "") -> dict[str, str]:
    clean_bvid = str(bvid or "").strip()
    clean_cid = str(cid or "").strip()
    clean_aid = str(aid or "").strip()
    if not clean_bvid or not clean_cid:
        return {}

    subtitles = _fetch_bilibili_subtitle_tracks(bvid=clean_bvid, cid=clean_cid, aid=clean_aid)
    if subtitles:
        for item in sorted(subtitles, key=_bilibili_subtitle_rank):
            if not isinstance(item, dict):
                continue
            subtitle_url = _format_bilibili_subtitle_url(str(item.get("subtitle_url", "") or "").strip())
            if not subtitle_url and str(item.get("lan", "") or "").strip().lower().startswith("ai-") and clean_aid:
                subtitle_url = _fetch_bilibili_ai_subtitle_url(aid=clean_aid, cid=clean_cid, bvid=clean_bvid)
            if not subtitle_url:
                continue
            text = _fetch_bilibili_subtitle_text(subtitle_url=subtitle_url, bvid=clean_bvid)
            if text:
                lang = str(item.get("lan_doc", "") or item.get("lan", "") or "subtitle").strip()
                return {"text": text, "source": f"bilibili:{lang}"}

    if clean_aid:
        ai_subtitle_url = _fetch_bilibili_ai_subtitle_url(aid=clean_aid, cid=clean_cid, bvid=clean_bvid)
        if ai_subtitle_url:
            text = _fetch_bilibili_subtitle_text(subtitle_url=ai_subtitle_url, bvid=clean_bvid)
            if text:
                return {"text": text, "source": "bilibili:ai-zh"}
    return {}


def _collect_bilibili_by_bridge(*, requested_url: str) -> dict[str, object]:
    clean_url = str(requested_url or "").strip()
    if not clean_url:
        return {}
    if "bilibili.com/video/" not in clean_url and "b23.tv/" not in clean_url:
        return {}

    bridge_base_url = _resolve_bili_bridge_base_url()
    if not bridge_base_url:
        return {}

    try:
        response = requests.post(
            f"{bridge_base_url}/collect",
            headers={"Content-Type": "application/json; charset=utf-8"},
            json={
                "topic": "personal_knowledge_video_ingest",
                "source": {
                    "url": clean_url,
                    "sourceType": "video",
                    "platform": "bilibili",
                },
            },
            timeout=BILI_BRIDGE_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return {}

    source_payload = payload.get("source", {}) if isinstance(payload, dict) else {}
    if not isinstance(source_payload, dict):
        return {}

    subtitle_status = str(source_payload.get("subtitleStatus", "") or "").strip().lower()
    content_text = _clean_text(str(source_payload.get("contentText", "") or source_payload.get("transcriptText", "") or ""))
    if subtitle_status != "fetched" or not content_text:
        return {}

    subtitle_meta = source_payload.get("subtitleMeta", {}) if isinstance(source_payload.get("subtitleMeta"), dict) else {}
    language_label = str(subtitle_meta.get("lanDoc", "") or subtitle_meta.get("lan", "") or "bridge").strip()
    return {
        "title": str(source_payload.get("title", "") or "").strip(),
        "creator": str(source_payload.get("author", "") or "").strip(),
        "published_at": str(source_payload.get("publishedAt", "") or "").strip(),
        "platform": str(source_payload.get("platform", "") or "Bilibili").strip(),
        "transcript_text": content_text,
        "transcript_source": f"bilibili:{language_label}",
    }


def _resolve_bili_bridge_base_url() -> str:
    candidates = (
        os.environ.get("OW_BILI_BRIDGE_BASE_URL", ""),
        os.environ.get("MIND_AGENT_BILI_BRIDGE_BASE_URL", ""),
        os.environ.get("MIND_AGENT_CRAWLER_BASE_URL", ""),
    )
    for raw in candidates:
        value = str(raw or "").strip()
        if not value:
            continue
        if not value.startswith(("http://", "https://")):
            continue
        return value.rstrip("/")
    return ""


def _fetch_bilibili_subtitle_tracks(*, bvid: str, cid: str, aid: str = "") -> list[dict[str, object]]:
    candidate_urls: list[str] = []
    if aid:
        candidate_urls.append(f"https://api.bilibili.com/x/player/wbi/v2?aid={quote_plus(aid)}&cid={quote_plus(cid)}")
        candidate_urls.append(
            f"https://api.bilibili.com/x/player/wbi/v2?aid={quote_plus(aid)}&cid={quote_plus(cid)}&isGaiaAvoided=false"
        )
    candidate_urls.append(f"https://api.bilibili.com/x/player/v2?bvid={quote_plus(bvid)}&cid={quote_plus(cid)}")

    for url in candidate_urls:
        try:
            response = requests.get(url, headers=_bilibili_headers(bvid=bvid), timeout=20)
            response.raise_for_status()
            payload = response.json()
        except Exception:
            continue
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        subtitle = data.get("subtitle", {}) if isinstance(data, dict) else {}
        subtitles = subtitle.get("subtitles", []) if isinstance(subtitle, dict) else []
        if isinstance(subtitles, list) and subtitles:
            return [item for item in subtitles if isinstance(item, dict)]
    return []


def _fetch_bilibili_ai_subtitle_url(*, aid: str, cid: str, bvid: str = "") -> str:
    if not aid or not cid:
        return ""
    try:
        response = requests.get(
            f"https://api.bilibili.com/x/player/v2/ai/subtitle/search/stat?aid={quote_plus(aid)}&cid={quote_plus(cid)}",
            headers=_bilibili_headers(bvid=bvid),
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return ""

    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    payload_code = payload.get("code", -1) if isinstance(payload, dict) else -1
    if int(payload_code) != 0 or not isinstance(data, dict):
        return ""
    return _format_bilibili_subtitle_url(str(data.get("subtitle_url", "") or "").strip())


def _fetch_bilibili_subtitle_text(*, subtitle_url: str, bvid: str = "") -> str:
    clean_url = _format_bilibili_subtitle_url(subtitle_url)
    if not clean_url:
        return ""
    try:
        response = requests.get(clean_url, headers=_bilibili_headers(bvid=bvid), timeout=20)
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return ""
    return _subtitle_payload_to_text(payload)


def _format_bilibili_subtitle_url(url: str = "") -> str:
    clean_url = str(url or "").strip()
    if not clean_url:
        return ""
    if clean_url.startswith("//"):
        return "https:" + clean_url
    if clean_url.startswith("/"):
        return "https://api.bilibili.com" + clean_url
    return clean_url


def _subtitle_payload_to_text(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    body = payload.get("body", [])
    if not isinstance(body, list):
        return ""
    lines: list[str] = []
    for row in body:
        if not isinstance(row, dict):
            continue
        content = _clean_text(str(row.get("content", "") or ""))
        if content:
            lines.append(content)
    return "\n".join(lines).strip()


def _bilibili_headers(*, bvid: str = "") -> dict[str, str]:
    headers = dict(HTTP_HEADERS)
    headers["Accept"] = "application/json, text/plain, */*"
    headers["Origin"] = "https://www.bilibili.com"
    headers["Referer"] = f"https://www.bilibili.com/video/{bvid}" if str(bvid or "").strip() else "https://www.bilibili.com/"
    return headers


def _bilibili_subtitle_rank(item: object) -> tuple[int, int]:
    if not isinstance(item, dict):
        return (9, 9)
    lang = str(item.get("lan", "") or item.get("lan_doc", "") or "").lower()
    subtitle_url = str(item.get("subtitle_url", "") or "").strip()
    if lang.startswith("ai-zh"):
        return (0, 0 if subtitle_url else 1)
    if lang.startswith("zh") or "涓枃" in lang:
        return (1, 0 if subtitle_url else 1)
    if lang.startswith("en"):
        return (2, 0 if subtitle_url else 1)
    return (5, 0 if subtitle_url else 1)


def _subtitle_rank(item: object) -> tuple[int, int]:
    if not isinstance(item, dict):
        return (9, 9)
    lang = str(item.get("lan", "") or item.get("lan_doc", "") or "").lower()
    if lang.startswith("zh") or "中文" in lang:
        return (0, 0)
    if lang.startswith("en"):
        return (1, 0)
    return (5, 0)


def _extract_youtube_data(page: dict[str, object], requested_url: str) -> dict[str, object]:
    del requested_url
    html = str(page.get("html", "") or "")
    player = _find_json_after_markers(html, ("var ytInitialPlayerResponse = ", "ytInitialPlayerResponse = "))
    if not isinstance(player, dict):
        return {}

    video_details = player.get("videoDetails")
    if not isinstance(video_details, dict):
        video_details = {}
    micro = player.get("microformat", {})
    if isinstance(micro, dict):
        micro = micro.get("playerMicroformatRenderer", micro)
    if not isinstance(micro, dict):
        micro = {}
    data = {
        "title": str(video_details.get("title", "") or "").strip(),
        "description": str(video_details.get("shortDescription", "") or "").strip(),
        "creator": str(video_details.get("author", "") or "").strip(),
        "platform": "YouTube",
        "published_at": _first_non_empty(
            str(micro.get("publishDate", "") or "").strip(),
            str(micro.get("uploadDate", "") or "").strip(),
        ),
        "duration": _normalize_duration(video_details.get("lengthSeconds")),
    }
    subtitle = _fetch_youtube_subtitle(player)
    if subtitle:
        data["transcript_text"] = subtitle["text"]
        data["transcript_source"] = subtitle["source"]
    return data


def _fetch_youtube_subtitle(player: dict[str, object]) -> dict[str, str]:
    captions = player.get("captions", {})
    if not isinstance(captions, dict):
        return {}
    renderer = captions.get("playerCaptionsTracklistRenderer", {})
    if not isinstance(renderer, dict):
        return {}
    tracks = renderer.get("captionTracks", [])
    if not isinstance(tracks, list) or not tracks:
        return {}

    ranked = sorted((item for item in tracks if isinstance(item, dict)), key=_youtube_caption_rank)
    for track in ranked:
        base_url = str(track.get("baseUrl", "") or "").strip()
        if not base_url:
            continue
        response = requests.get(base_url, headers=HTTP_HEADERS, timeout=20)
        response.raise_for_status()
        text = _caption_xml_to_text(response.text)
        if text:
            lang = str(track.get("languageCode", "") or "caption").strip()
            return {"text": text, "source": f"youtube:{lang}"}
    return {}


def _youtube_caption_rank(track: dict[str, object]) -> tuple[int, int]:
    language_code = str(track.get("languageCode", "") or "").lower()
    if language_code.startswith("zh"):
        return (0, 0)
    if language_code.startswith("en"):
        return (1, 0)
    if track.get("kind") == "asr":
        return (4, 1)
    return (3, 0)


def _caption_xml_to_text(text: str) -> str:
    try:
        root = ET.fromstring(text)
    except Exception:
        return ""
    lines = []
    for node in root.iter():
        if node.tag.endswith("text"):
            content = _clean_text(unescape("".join(node.itertext())))
            if content:
                lines.append(content)
    return "\n".join(lines).strip()


def _empty_vision_result(error: str) -> dict[str, object]:
    return {
        "url": "",
        "platform": "",
        "page_type": "",
        "title": "",
        "creator": "",
        "visible_subtitles": [],
        "visible_text": [],
        "search_query": "",
        "confidence": "",
        "raw": "",
        "error": error,
    }


def _parse_json_response(raw: str) -> dict[str, object]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    parsed: object = {}
    try:
        parsed = json.loads(text)
    except Exception:
        match = JSON_BLOCK_RE.search(text)
        if match:
            try:
                parsed = json.loads(match.group(0))
            except Exception:
                parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    return {
        "url": extract_url_from_text(str(parsed.get("url", "") or "").strip()),
        "platform": str(parsed.get("platform", "") or "").strip(),
        "page_type": str(parsed.get("page_type", "") or "").strip(),
        "title": str(parsed.get("title", "") or "").strip(),
        "creator": str(parsed.get("creator", "") or "").strip(),
        "visible_subtitles": _clean_lines(parsed.get("visible_subtitles")),
        "visible_text": _clean_lines(parsed.get("visible_text")),
        "search_query": str(parsed.get("search_query", "") or "").strip(),
        "confidence": str(parsed.get("confidence", "") or "").strip(),
    }


def _clean_lines(value: object) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        items = []
    cleaned = []
    for item in items:
        line = _clean_text(item)
        if line and line not in cleaned:
            cleaned.append(line)
    return cleaned[:16]


def _has_vision_video_content(clues: dict[str, object] | None = None) -> bool:
    payload = clues if isinstance(clues, dict) else {}
    return bool(
        str(payload.get("title", "") or "").strip()
        or str(payload.get("creator", "") or "").strip()
        or _clean_lines(payload.get("visible_subtitles"))
        or _clean_lines(payload.get("visible_text"))
    )


def _extract_meta_content(html: str, key: str) -> str:
    if not html or not key:
        return ""
    escaped = re.escape(str(key))
    for pattern in (META_WITH_NAME_RE, META_WITH_CONTENT_RE):
        match = re.search(pattern.format(key=escaped), html)
        if match:
            return unescape(_clean_text(match.group(1)))
    return ""


def _extract_json_ld_items(html: str) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for raw in JSON_LD_RE.findall(str(html or "")):
        blob = str(raw or "").strip()
        if not blob:
            continue
        try:
            parsed = json.loads(blob)
        except Exception:
            continue
        for item in _flatten_json(parsed):
            if isinstance(item, dict):
                items.append(item)
    return items


def _flatten_json(value: object) -> list[object]:
    if isinstance(value, dict):
        items = [value]
        graph = value.get("@graph")
        if isinstance(graph, list):
            items.extend(_flatten_json(graph))
        return items
    if isinstance(value, list):
        flattened: list[object] = []
        for item in value:
            flattened.extend(_flatten_json(item))
        return flattened
    return []


def _find_json_after_markers(text: str, markers: tuple[str, ...]) -> object:
    for marker in markers:
        index = text.find(marker)
        if index < 0:
            continue
        start = text.find("{", index + len(marker))
        if start < 0:
            continue
        block = _extract_balanced_json(text, start)
        if not block:
            continue
        try:
            return json.loads(block)
        except Exception:
            continue
    return {}


def _extract_balanced_json(text: str, start: int) -> str:
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "{":
            depth += 1
            continue
        if char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return ""


def _merge_video_clues(data: dict[str, object], clues: dict[str, object] | None = None) -> dict[str, object]:
    payload = clues if isinstance(clues, dict) else {}
    data["title"] = _first_non_empty(str(data.get("title", "") or "").strip(), str(payload.get("title", "") or "").strip())
    data["creator"] = _first_non_empty(str(data.get("creator", "") or "").strip(), str(payload.get("creator", "") or "").strip())
    data["platform"] = _first_non_empty(str(data.get("platform", "") or "").strip(), str(payload.get("platform", "") or "").strip())
    if not str(data.get("transcript_text", "") or "").strip():
        visible_subtitles = _clean_lines(payload.get("visible_subtitles"))
        if visible_subtitles:
            data["transcript_text"] = "\n".join(visible_subtitles)
            data["transcript_source"] = "vision_screenshot"
    return data


def _merge_data(base: dict[str, object], extra: dict[str, object]) -> dict[str, object]:
    merged = dict(base)
    for key, value in extra.items():
        if value in ("", [], {}, None):
            continue
        if merged.get(key) in ("", [], {}, None):
            merged[key] = value
    return merged


def _normalize_platform(url: str, site_name: str = "") -> str:
    host = urlparse(str(url or "").strip()).netloc.lower()
    if "bilibili" in host or "b23.tv" in host:
        return "Bilibili"
    if "youtube" in host or "youtu.be" in host:
        return "YouTube"
    if str(site_name or "").strip():
        return str(site_name).strip()
    return host


def _normalize_publish_date(value: object) -> str:
    if isinstance(value, (int, float)) and float(value) > 0:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(value)))
    return str(value or "").strip()


def _normalize_duration(value: object) -> str:
    if value in (None, "", 0):
        return ""
    if isinstance(value, (int, float)) or str(value).isdigit():
        total_seconds = int(float(value))
        hours, rem = divmod(total_seconds, 3600)
        minutes, seconds = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"
    text = str(value).strip()
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text)
    if match:
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        seconds = int(match.group(3) or 0)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"
    return text


def _first_non_empty(*values: object) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""
