from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from knowledge_store import SUPPORTED_TEXT_EXTENSIONS
from video_reader import looks_like_video_request, looks_like_video_url, read_video_page
from webpage_reader import (
    extract_url_from_image,
    extract_url_from_text,
    fetch_webpage,
    try_read_current_browser_page,
)


SPACE_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,24}|[A-Za-z0-9_./:+-]{2,48}")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")


def _clean(text: str) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _clip(text: str, limit: int = 240) -> str:
    clean = _clean(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 1, 0)].rstrip() + "..."


def _safe_slug(text: str, fallback: str = "general") -> str:
    clean = SAFE_NAME_RE.sub("-", _clean(text)).strip("-._")
    return clean[:48] or fallback


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _guide_root(adapter_dir: str = "") -> Path:
    base = Path(adapter_dir).resolve() if adapter_dir else Path(__file__).resolve().parent.parent
    return base / "guide_library"


def _guide_bucket(game: str = "") -> str:
    return _safe_slug(game, fallback="general")


def ensure_guide_library_layout(adapter_dir: str = "", game: str = "") -> Path:
    root = _guide_root(adapter_dir)
    root.mkdir(parents=True, exist_ok=True)
    bucket_dir = root / _guide_bucket(game)
    bucket_dir.mkdir(parents=True, exist_ok=True)
    return bucket_dir


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _tokenize(query: str) -> list[str]:
    clean = _clean(query)
    if not clean:
        return []

    tokens: list[str] = []
    for raw in TOKEN_RE.findall(clean):
        token = raw.strip()
        if len(token) < 2:
            continue
        tokens.append(token)
        if re.fullmatch(r"[\u4e00-\u9fff]{5,24}", token):
            for width in (2, 3):
                for index in range(0, max(len(token) - width + 1, 0)):
                    gram = token[index : index + width]
                    if gram not in tokens:
                        tokens.append(gram)

    deduped: list[str] = []
    for token in tokens:
        if token not in deduped:
            deduped.append(token)
    return deduped[:18]


def _iter_guide_files(adapter_dir: str = "", game: str = "") -> list[Path]:
    root = _guide_root(adapter_dir)
    if not root.exists():
        return []

    target_root = root / _guide_bucket(game) if _clean(game) else root
    if not target_root.exists():
        return []

    files: list[Path] = []
    for path in target_root.rglob("*"):
        if path.is_file() and path.suffix.lower() in SUPPORTED_TEXT_EXTENSIONS:
            files.append(path)
    return files


def _extract_snippet(text: str, query: str, terms: list[str]) -> str:
    clean = str(text or "")
    lowered = clean.lower()
    positions = []
    for token in [query] + terms:
        probe = str(token or "").strip().lower()
        if not probe:
            continue
        found = lowered.find(probe)
        if found >= 0:
            positions.append(found)
    if not positions:
        return _clip(clean, 240)

    start = max(min(positions) - 80, 0)
    end = min(start + 240, len(clean))
    return _clip(clean[start:end], 240)


def search_guide_library(query: str, top_k: int = 5, game: str = "", adapter_dir: str = "") -> dict[str, object]:
    clean_query = _clean(query)
    if not clean_query:
        return {
            "status": "empty_query",
            "query": "",
            "game": _clean(game),
            "total_hits": 0,
            "hits": [],
            "content_preview": "还没有拿到攻略检索词，暂时无法检索本地攻略库。",
        }

    terms = _tokenize(clean_query)
    hits: list[dict[str, object]] = []

    for path in _iter_guide_files(adapter_dir=adapter_dir, game=game):
        text = _read_text(path)
        if not text:
            continue
        lowered = text.lower()
        score = 0.0
        query_lower = clean_query.lower()
        if query_lower in lowered:
            score += 8.0
        for token in terms:
            probe = token.lower()
            occurrences = lowered.count(probe)
            if occurrences > 0:
                score += min(occurrences, 4) * (1.4 if len(probe) >= 4 else 0.8)

        path_text = str(path).lower()
        if query_lower in path_text:
            score += 3.0
        for token in terms:
            probe = token.lower()
            if probe in path_text:
                score += 1.0

        if score <= 0:
            continue

        snippet = _extract_snippet(text, clean_query, terms)
        hits.append(
            {
                "path": str(path),
                "title": path.stem,
                "score": round(score, 2),
                "snippet": snippet,
                "char_count": len(_clean(text)),
            }
        )

    hits.sort(key=lambda entry: (-float(entry["score"]), -int(entry["char_count"]), str(entry["title"])))
    limited_hits = hits[: max(min(int(top_k or 5), 8), 1)]

    preview_lines = []
    if limited_hits:
        for index, hit in enumerate(limited_hits, 1):
            preview_lines.append(f"{index}. {hit['title']}")
            preview_lines.append(f"   {hit['snippet']}")
    else:
        preview_lines.append("本地攻略库里还没有搜到明显相关的内容。")

    return {
        "status": "ok",
        "query": clean_query,
        "game": _clean(game),
        "total_hits": len(hits),
        "hits": limited_hits,
        "content_preview": "\n".join(preview_lines).strip(),
    }


def save_guide_source(
    *,
    content: str,
    title: str = "",
    query: str = "",
    game: str = "",
    source: str = "guide_import",
    source_url: str = "",
    source_site: str = "",
    source_kind: str = "",
    metadata: dict[str, object] | None = None,
    adapter_dir: str = "",
) -> dict[str, object]:
    body = str(content or "").strip()
    if not body:
        return {
            "status": "empty_content",
            "error": "攻略内容为空，无法写入本地攻略库。",
            "content_preview": "攻略内容为空，无法写入本地攻略库。",
        }

    bucket_dir = ensure_guide_library_layout(adapter_dir=adapter_dir, game=game)
    final_title = _clean(title) or _clip(query, 48) or "Guide Note"
    digest = hashlib.sha1(f"{final_title}\n{source_url}\n{body[:2000]}".encode("utf-8")).hexdigest()[:10]
    file_name = f"{time.strftime('%Y%m%d_%H%M%S', time.localtime())}_{_safe_slug(final_title, fallback='guide')}_{digest}.md"
    path = bucket_dir / file_name

    lines = [
        f"# {final_title}",
        "",
        f"- saved_at: {_now()}",
        f"- source: {source}",
        f"- game: {_clean(game) or 'general'}",
    ]
    if _clean(query):
        lines.append(f"- guide_query: {_clean(query)}")
    if _clean(source_kind):
        lines.append(f"- source_kind: {_clean(source_kind)}")
    if _clean(source_site):
        lines.append(f"- source_site: {_clean(source_site)}")
    if _clean(source_url):
        lines.append(f"- url: {_clean(source_url)}")
    if isinstance(metadata, dict) and metadata:
        lines.extend(["", "## Metadata", "", "```json", json.dumps(metadata, ensure_ascii=False, indent=2), "```"])
    lines.extend(["", body.strip(), ""])
    path.write_text("\n".join(lines), encoding="utf-8")

    preview = "\n".join(
        [
            f"已写入本地攻略库：{final_title}",
            f"游戏分桶：{_clean(game) or 'general'}",
            f"位置：{path}",
        ]
    ).strip()
    return {
        "status": "ok",
        "title": final_title,
        "path": str(path),
        "game": _clean(game) or "general",
        "char_count": len(_clean(body)),
        "content_preview": preview,
    }


def _get_runtime_capture(request_state: dict | None = None) -> dict[str, str]:
    if not isinstance(request_state, dict):
        return {}
    capture = request_state.get("runtime_capture")
    return capture if isinstance(capture, dict) else {}


def _looks_like_video_source(url: str = "", user_text: str = "", source_kind: str = "") -> bool:
    clean_kind = _clean(source_kind).lower()
    if clean_kind == "video":
        return True
    if clean_kind == "webpage":
        return False
    resolved_url = extract_url_from_text(url) or extract_url_from_text(user_text)
    if resolved_url and looks_like_video_url(resolved_url):
        return True
    return looks_like_video_request(user_text)


def _page_site_name(url: str = "") -> str:
    parsed = urlparse(str(url or "").strip())
    host = str(parsed.netloc or "").strip().lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _build_video_guide_body(result: dict[str, object], query: str) -> str:
    lines = [
        "## Guide Source Summary",
        "",
        f"- query: {_clean(query) or 'unknown'}",
        f"- title: {str(result.get('title', '') or '').strip() or 'unknown'}",
        f"- platform: {str(result.get('platform', '') or '').strip() or 'unknown'}",
        f"- creator: {str(result.get('creator', '') or '').strip() or 'unknown'}",
        f"- published_at: {str(result.get('published_at', '') or '').strip() or 'unknown'}",
        f"- duration: {str(result.get('duration', '') or '').strip() or 'unknown'}",
        f"- transcript_source: {str(result.get('transcript_source', '') or '').strip() or 'none'}",
        "",
    ]
    description = str(result.get("description", "") or "").strip()
    transcript_text = str(result.get("transcript_text", "") or "").strip()
    page_excerpt = str(result.get("page_text_excerpt", "") or "").strip()
    if description:
        lines.extend(["## Description", "", description, ""])
    if transcript_text:
        lines.extend(["## Transcript", "", transcript_text, ""])
    if page_excerpt:
        lines.extend(["## Page Text Excerpt", "", page_excerpt, ""])
    if not description and not transcript_text and not page_excerpt:
        lines.extend(["## Notes", "", str(result.get("content_preview", "") or "").strip(), ""])
    return "\n".join(line for line in lines if line is not None).strip()


def _build_webpage_guide_body(page: dict[str, object], query: str, source_url: str) -> str:
    lines = [
        "## Guide Source Summary",
        "",
        f"- query: {_clean(query) or 'unknown'}",
        f"- title: {str(page.get('title', '') or '').strip() or 'unknown'}",
        f"- source_site: {_page_site_name(source_url)}",
        "",
    ]
    description = str(page.get("description", "") or "").strip()
    if description:
        lines.extend(["## Description", "", description, ""])
    headings = page.get("headings", []) if isinstance(page.get("headings"), list) else []
    if headings:
        lines.extend(["## Headings", ""])
        for item in headings[:12]:
            text = str(item or "").strip()
            if text:
                lines.append(f"- {text}")
        lines.append("")
    text = str(page.get("text", "") or "").strip()
    if text:
        lines.extend(["## Page Text", "", text, ""])
    return "\n".join(line for line in lines if line is not None).strip()


def prepare_local_first_guide(
    *,
    query: str = "",
    game: str = "",
    url: str = "",
    source_kind: str = "auto",
    title: str = "",
    user_text: str = "",
    request_state: dict | None = None,
    adapter_dir: str = "",
) -> dict[str, object]:
    final_query = _clean(query) or _clean(user_text)
    if not final_query:
        reply = "还没有拿到攻略问题本身。请直接告诉我你卡在哪、想看什么攻略，或者把当前攻略页链接发给我。"
        return {
            "status": "needs_query",
            "decision": "missing_query",
            "query": "",
            "game": _clean(game) or "general",
            "content_preview": reply,
            "direct_reply": reply,
        }

    local_result = search_guide_library(final_query, game=game, adapter_dir=adapter_dir)
    if int(local_result.get("total_hits", 0) or 0) > 0:
        preview_lines = [
            "本地攻略库里已经有相关资料，优先使用本地内容回答。",
            f"检索词：{final_query}",
        ]
        for index, hit in enumerate(list(local_result.get("hits", []))[:3], 1):
            if not isinstance(hit, dict):
                continue
            preview_lines.append(f"{index}. {str(hit.get('title', '') or '').strip()}")
            preview_lines.append(f"   {str(hit.get('snippet', '') or '').strip()}")
        return {
            "status": "local_hit",
            "decision": "use_local_library",
            "query": final_query,
            "game": _clean(game) or "general",
            "local_search": local_result,
            "content_preview": "\n".join(line for line in preview_lines if line).strip(),
        }

    runtime_capture = _get_runtime_capture(request_state)
    if _looks_like_video_source(url=url, user_text=user_text or final_query, source_kind=source_kind):
        video_result = read_video_page(
            url=url,
            user_text=user_text or final_query,
            runtime_capture=runtime_capture,
        )
        if str(video_result.get("status", "")).strip() not in {"ok", "vision_only"}:
            reply = str(video_result.get("content_preview", "") or "").strip() or "本地攻略库未命中，也还没有拿到可读取的视频来源。"
            return {
                "status": "needs_source",
                "decision": "local_miss_remote_failed",
                "query": final_query,
                "game": _clean(game) or "general",
                "local_search": local_result,
                "remote_attempt": video_result,
                "content_preview": reply,
                "direct_reply": reply,
            }

        final_url = str(video_result.get("final_url", video_result.get("url", "")) or "").strip()
        final_title = _clean(title) or str(video_result.get("title", "") or "").strip() or _clip(final_query, 48)
        body = _build_video_guide_body(video_result, final_query)
        saved = save_guide_source(
            content=body,
            title=final_title,
            query=final_query,
            game=game,
            source="guide_video_import",
            source_url=final_url,
            source_site=str(video_result.get("platform", "") or "").strip() or _page_site_name(final_url),
            source_kind="video",
            metadata={
                "platform": video_result.get("platform", ""),
                "creator": video_result.get("creator", ""),
                "published_at": video_result.get("published_at", ""),
                "duration": video_result.get("duration", ""),
                "transcript_source": video_result.get("transcript_source", ""),
                "status": video_result.get("status", ""),
            },
            adapter_dir=adapter_dir,
        )
        preview = "\n".join(
            [
                "本地攻略库未命中，已从网络视频源补全并写回本地攻略库。",
                f"检索词：{final_query}",
                f"来源标题：{final_title}",
                f"来源链接：{final_url or 'unknown'}",
                f"保存位置：{saved.get('path', '')}",
            ]
        ).strip()
        return {
            "status": "web_imported",
            "decision": "remote_imported_to_local_library",
            "query": final_query,
            "game": _clean(game) or "general",
            "local_search": local_result,
            "remote_source": video_result,
            "saved_guide": saved,
            "content_preview": preview,
        }

    browser_page = try_read_current_browser_page(url=url, user_text=user_text or final_query)
    if str(browser_page.get("status", "")).strip() == "ok":
        final_url = str(browser_page.get("final_url", browser_page.get("url", "")) or "").strip()
        final_title = _clean(title) or str(browser_page.get("title", "") or "").strip() or _clip(final_query, 48)
        body = _build_webpage_guide_body(browser_page, final_query, final_url)
        saved = save_guide_source(
            content=body,
            title=final_title,
            query=final_query,
            game=game,
            source="guide_webpage_import",
            source_url=final_url,
            source_site=_page_site_name(final_url),
            source_kind="webpage",
            metadata={
                "browser_name": browser_page.get("browser_name", ""),
                "debug_port": browser_page.get("debug_port", 0),
                "headings": browser_page.get("headings", []),
            },
            adapter_dir=adapter_dir,
        )
        preview = "\n".join(
            [
                "本地攻略库未命中，已从当前网页补全并写回本地攻略库。",
                f"检索词：{final_query}",
                f"来源标题：{final_title}",
                f"来源链接：{final_url or 'unknown'}",
                f"保存位置：{saved.get('path', '')}",
            ]
        ).strip()
        return {
            "status": "web_imported",
            "decision": "remote_imported_to_local_library",
            "query": final_query,
            "game": _clean(game) or "general",
            "local_search": local_result,
            "remote_source": browser_page,
            "saved_guide": saved,
            "content_preview": preview,
        }

    resolved_url = extract_url_from_text(url) or extract_url_from_text(user_text)
    if not resolved_url and isinstance(runtime_capture, dict):
        image_base64 = str(runtime_capture.get("image_base64", "")).strip()
        if image_base64:
            vision_result = extract_url_from_image(
                image_base64=image_base64,
                user_text=user_text or final_query,
            )
            resolved_url = str(vision_result.get("url", "") or "").strip()

    if not resolved_url:
        hint_lines = [
            "本地攻略库里没搜到相关资料。",
            "但现在还没有拿到可抓取的网页链接。",
            "你可以直接发攻略链接，或者把攻略页/视频页打开在 Chrome、Edge 里让我读取当前页。",
        ]
        raw_hint_lines = browser_page.get("hint_lines", []) if isinstance(browser_page, dict) else []
        if isinstance(raw_hint_lines, list):
            for item in raw_hint_lines:
                line = str(item or "").strip()
                if line and line not in hint_lines:
                    hint_lines.append(line)
        reply = "\n".join(hint_lines).strip()
        return {
            "status": "needs_source",
            "decision": "local_miss_missing_url",
            "query": final_query,
            "game": _clean(game) or "general",
            "local_search": local_result,
            "content_preview": reply,
            "direct_reply": reply,
        }

    try:
        page = fetch_webpage(resolved_url)
    except Exception as error:
        reply = f"本地攻略库未命中，但网页抓取失败：{error}"
        return {
            "status": "fetch_error",
            "decision": "local_miss_remote_failed",
            "query": final_query,
            "game": _clean(game) or "general",
            "local_search": local_result,
            "error": str(error),
            "content_preview": reply,
            "direct_reply": reply,
        }

    final_title = _clean(title) or str(page.get("title", "") or "").strip() or _clip(final_query, 48)
    body = _build_webpage_guide_body(page, final_query, resolved_url)
    saved = save_guide_source(
        content=body,
        title=final_title,
        query=final_query,
        game=game,
        source="guide_webpage_import",
        source_url=resolved_url,
        source_site=_page_site_name(resolved_url),
        source_kind="webpage",
        metadata={"headings": page.get("headings", [])},
        adapter_dir=adapter_dir,
    )
    preview = "\n".join(
        [
            "本地攻略库未命中，已从网络网页源补全并写回本地攻略库。",
            f"检索词：{final_query}",
            f"来源标题：{final_title}",
            f"来源链接：{resolved_url}",
            f"保存位置：{saved.get('path', '')}",
        ]
    ).strip()
    return {
        "status": "web_imported",
        "decision": "remote_imported_to_local_library",
        "query": final_query,
        "game": _clean(game) or "general",
        "local_search": local_result,
        "remote_source": page,
        "saved_guide": saved,
        "content_preview": preview,
    }
