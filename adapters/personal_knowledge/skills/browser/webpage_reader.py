from __future__ import annotations

import json
import os
import re
import time
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

import requests
from openai import OpenAI

import project_config
from chromium_devtools import read_current_browser_page


URL_RE = re.compile(r"https?://[^\s<>'\"`]+", re.IGNORECASE)
HTML_TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
META_DESC_RE = re.compile(
    r'(?is)<meta[^>]+(?:name|property)\s*=\s*["\'](?:description|og:description)["\'][^>]+content\s*=\s*["\'](.*?)["\']'
)
HEADING_RE = re.compile(r"(?is)<h[1-3][^>]*>(.*?)</h[1-3]>")
SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>")
TAG_RE = re.compile(r"(?is)<[^>]+>")
BLOCK_TAG_RE = re.compile(r"(?is)</?(p|div|section|article|main|aside|header|footer|li|ul|ol|table|tr|td|h1|h2|h3|h4|h5|h6|br)[^>]*>")
SPACE_RE = re.compile(r"\s+")
WEBPAGE_REQUEST_TERMS = (
    "网页",
    "页面",
    "网址",
    "链接",
    "抓取",
    "爬取",
    "读取网页",
    "读网页",
    "网页内容",
    "当前网页",
    "这个网页",
    "这个页面",
    "article",
    "page",
    "website",
    "url",
    "link",
    "webpage",
)


def looks_like_webpage_request(user_text: str = "") -> bool:
    clean = str(user_text or "").strip().lower()
    if not clean:
        return False
    if URL_RE.search(clean):
        return True
    return any(term in clean for term in WEBPAGE_REQUEST_TERMS)


def _clean_text(text: str) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _clip(text: str, limit: int = 1200) -> str:
    clean = _clean_text(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 1, 0)].rstrip() + "…"


def extract_url_from_text(text: str = "") -> str:
    match = URL_RE.search(str(text or ""))
    if not match:
        return ""
    candidate = match.group(0).rstrip(").,]")
    parsed = urlparse(candidate)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return candidate
    return ""


def _load_ai_client() -> tuple[OpenAI | None, str]:
    settings = project_config.load_settings()
    ai_settings = settings.get("ai", {}) if isinstance(settings.get("ai"), dict) else {}
    api_key = str(ai_settings.get("api_key", "")).strip()
    base_url = str(ai_settings.get("base_url", "")).strip()
    model = str(ai_settings.get("model", "")).strip()
    timeout = max(float(ai_settings.get("request_timeout_seconds", 45) or 45), 5.0)
    if not api_key:
        return None, model
    return OpenAI(api_key=api_key, base_url=base_url or None, timeout=timeout, max_retries=1), model


def extract_url_from_image(image_base64: str = "", user_text: str = "") -> dict[str, str]:
    image_base64 = str(image_base64 or "").strip()
    if not image_base64:
        return {"url": "", "raw": "", "error": "missing image"}

    client, model = _load_ai_client()
    if client is None or not model:
        return {"url": "", "raw": "", "error": "missing ai client"}

    prompt = (
        "You are reading a screenshot of a browser or webpage. "
        "Extract the full current page URL from the screenshot if it is visible. "
        "Return only the URL, or NONE if no reliable URL is visible."
    )
    if str(user_text or "").strip():
        prompt += f" User request: {str(user_text or '').strip()}"

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "Be precise. Return only a URL or NONE."},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                    ],
                },
            ],
            max_tokens=80,
        )
        raw = ""
        choices = getattr(response, "choices", None)
        if isinstance(choices, list) and choices:
            message = getattr(choices[0], "message", None)
            raw = str(getattr(message, "content", "") or "").strip()
        url = extract_url_from_text(raw)
        if raw.upper() == "NONE":
            url = ""
        return {"url": url, "raw": raw, "error": ""}
    except Exception as error:
        return {"url": "", "raw": "", "error": str(error)}


def fetch_webpage(url: str) -> dict[str, object]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    response = requests.get(url, headers=headers, timeout=20)
    content_type = str(response.headers.get("Content-Type", "")).lower()
    response.raise_for_status()
    payload: dict[str, object] = {
        "status_code": int(response.status_code),
        "final_url": response.url,
        "content_type": content_type,
        "html": "",
        "text": "",
        "title": "",
        "description": "",
        "headings": [],
    }
    if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
        payload["text"] = _clip(response.text, 4000)
        return payload

    html = response.text
    payload["html"] = html
    payload["title"] = unescape(_clean_text(next(iter(HTML_TITLE_RE.findall(html)), "")))
    payload["description"] = unescape(_clean_text(next(iter(META_DESC_RE.findall(html)), "")))
    headings = [unescape(_clean_text(item)) for item in HEADING_RE.findall(html)]
    payload["headings"] = [item for item in headings if item][:8]

    stripped = SCRIPT_STYLE_RE.sub(" ", html)
    stripped = BLOCK_TAG_RE.sub("\n", stripped)
    stripped = TAG_RE.sub(" ", stripped)
    stripped = unescape(stripped)
    lines = []
    for raw_line in stripped.splitlines():
        line = _clean_text(raw_line)
        if not line:
            continue
        if len(line) <= 1:
            continue
        lines.append(line)
    payload["text"] = "\n".join(lines)
    return payload


def _runtime_cache_dir(adapter_dir: str = "") -> Path:
    base_dir = adapter_dir or str(Path(__file__).resolve().parent.parent)
    return Path(project_config.get_adapter_runtime_subdir(base_dir, "web_cache", create=True))


def save_webpage_cache(result: dict[str, object], adapter_dir: str = "") -> dict[str, str]:
    cache_dir = _runtime_cache_dir(adapter_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    json_path = cache_dir / f"webpage_{timestamp}.json"
    txt_path = cache_dir / f"webpage_{timestamp}.txt"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    txt_path.write_text(str(result.get("text", "") or ""), encoding="utf-8")
    latest_json = cache_dir / "latest_webpage.json"
    latest_txt = cache_dir / "latest_webpage.txt"
    latest_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_txt.write_text(str(result.get("text", "") or ""), encoding="utf-8")
    return {"json_path": str(json_path), "text_path": str(txt_path)}


def try_read_current_browser_page(url: str = "", user_text: str = "") -> dict[str, object]:
    try:
        return read_current_browser_page(url=url, user_text=user_text, require_video=False)
    except Exception as error:
        return {"status": "unavailable", "error": str(error)}


def build_webpage_tool_result(
    *,
    url: str,
    source: str,
    page: dict[str, object],
    saved_paths: dict[str, str],
    image_url_result: dict[str, str] | None = None,
) -> dict[str, object]:
    headings = page.get("headings", []) if isinstance(page.get("headings"), list) else []
    body_text = str(page.get("text", "") or "")
    preview_lines = []
    title = str(page.get("title", "") or "").strip()
    description = str(page.get("description", "") or "").strip()
    if title:
        preview_lines.append(f"标题：{title}")
    if description:
        preview_lines.append(f"摘要：{_clip(description, 180)}")
    if headings:
        preview_lines.append("小标题：" + " | ".join(str(item).strip() for item in headings[:6] if str(item).strip()))
    preview_lines.append("正文摘录：" + _clip(body_text, 700))
    if saved_paths.get("text_path"):
        preview_lines.append(f"全文缓存：{saved_paths['text_path']}")

    result = {
        "status": "ok",
        "source": source,
        "url": url,
        "final_url": str(page.get("final_url", url) or url),
        "title": title,
        "description": description,
        "content_type": str(page.get("content_type", "") or ""),
        "page_text_chars": len(body_text),
        "cache_json_path": saved_paths.get("json_path", ""),
        "cache_text_path": saved_paths.get("text_path", ""),
        "content_preview": "\n".join(preview_lines).strip(),
    }
    if isinstance(image_url_result, dict):
        result["vision_url_raw"] = str(image_url_result.get("raw", "") or "").strip()
    return result
