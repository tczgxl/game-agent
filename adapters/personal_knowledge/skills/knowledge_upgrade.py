from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import requests

from library_tools import save_source_to_library


TIMESTAMP_RE = re.compile(
    r"^\s*\d{2}:\d{2}:\d{2}(?:[.,]\d{1,3})?\s*-->\s*\d{2}:\d{2}:\d{2}(?:[.,]\d{1,3})?\s*$"
)
SPACE_RE = re.compile(r"\s+")
SPLIT_RE = re.compile(r"[。！？!?；;\n]+")
VIDEO_URL_RE = re.compile(r"https?://(?:www\.)?bilibili\.com/video/[A-Za-z0-9]+", re.IGNORECASE)
CORE_VALUE_TERMS = (
    "rag",
    "retrieval",
    "knowledge base",
    "知识库",
    "检索",
    "向量",
    "embedding",
    "chunk",
    "rerank",
    "召回",
    "幻觉",
    "hallucination",
    "企业",
    "私有化",
    "权限",
    "文档",
    "索引",
    "工作流",
    "workflow",
    "评估",
)

DEFAULT_TOPICS = [
    "personal knowledge management",
    "enterprise knowledge base",
    "RAG knowledge base",
    "RAG workflow",
]
DEFAULT_MAX_COLLECT = 6


def _adapter_root(adapter_dir: str = "") -> Path:
    if str(adapter_dir or "").strip():
        return Path(adapter_dir).resolve()
    return Path(__file__).resolve().parent.parent


def _runtime_dir(adapter_dir: str = "") -> Path:
    path = _adapter_root(adapter_dir) / "runtime"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _state_path(adapter_dir: str = "") -> Path:
    return _runtime_dir(adapter_dir) / "bili_upgrade_state.json"


def _report_path(adapter_dir: str = "") -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    return _runtime_dir(adapter_dir) / f"bili_upgrade_report_{stamp}.json"


def _load_state(adapter_dir: str = "") -> dict[str, Any]:
    path = _state_path(adapter_dir)
    if not path.exists():
        return {"processed_urls": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"processed_urls": []}
    if not isinstance(data, dict):
        return {"processed_urls": []}
    processed = data.get("processed_urls")
    if not isinstance(processed, list):
        processed = []
    return {"processed_urls": [str(item).strip() for item in processed if str(item).strip()]}


def _save_state(state: dict[str, Any], adapter_dir: str = "") -> None:
    path = _state_path(adapter_dir)
    processed = state.get("processed_urls")
    if not isinstance(processed, list):
        processed = []
    payload = {"processed_urls": [str(item).strip() for item in processed if str(item).strip()][-2000:]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _clean(text: str) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _clean_transcript(text: str) -> str:
    lines = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if TIMESTAMP_RE.match(line):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _split_sentences(text: str) -> list[str]:
    sentences = []
    for item in SPLIT_RE.split(str(text or "")):
        line = _clean(item)
        if line:
            sentences.append(line)
    return sentences


def _topic_terms(topic: str) -> list[str]:
    clean = _clean(topic).lower()
    base = [token for token in re.split(r"[^a-z0-9\u4e00-\u9fff]+", clean) if len(token) >= 2]
    merged = list(base)
    for token in CORE_VALUE_TERMS:
        if token not in merged:
            merged.append(token)
    return merged


def _relevance_score(title: str, topic: str) -> float:
    lowered_title = _clean(title).lower()
    terms = _topic_terms(topic)
    score = 0.0
    for term in terms:
        if term and term in lowered_title:
            score += 1.0 if len(term) <= 3 else 1.6
    if "rag" in lowered_title:
        score += 1.2
    if "知识库" in lowered_title or "knowledge base" in lowered_title:
        score += 1.2
    if "企业" in lowered_title or "enterprise" in lowered_title:
        score += 0.8
    if "个人" in lowered_title or "personal" in lowered_title:
        score += 0.8
    return score


def _extract_highlights(transcript: str, topic: str, limit: int = 12) -> list[str]:
    terms = _topic_terms(topic)
    picked: list[str] = []
    for sentence in _split_sentences(transcript):
        lowered = sentence.lower()
        if len(sentence) < 8:
            continue
        if not any(term in lowered for term in terms):
            continue
        if sentence not in picked:
            picked.append(sentence)
        if len(picked) >= limit:
            break
    if picked:
        return picked
    fallback = []
    for sentence in _split_sentences(transcript):
        if len(sentence) >= 10:
            fallback.append(sentence)
        if len(fallback) >= min(limit, 8):
            break
    return fallback


def _pick_category(topic: str, title: str, transcript: str) -> tuple[str, str]:
    lowered = f"{_clean(topic)} {_clean(title)} {_clean(transcript)[:3000]}".lower()
    if "enterprise" in lowered or "企业" in lowered or "组织" in lowered:
        return "social_science", "management"
    if "personal" in lowered or "个人" in lowered or "效率" in lowered:
        return "applied_life", "career"
    if "rag" in lowered or "knowledge base" in lowered or "知识库" in lowered or "agent" in lowered:
        return "engineering", "ai_data"
    return "", ""


def _resolve_bridge_base_url() -> str:
    candidates = (
        os.environ.get("OW_BILI_BRIDGE_BASE_URL", ""),
        os.environ.get("MIND_AGENT_BILI_BRIDGE_BASE_URL", ""),
        os.environ.get("MIND_AGENT_CRAWLER_BASE_URL", ""),
        "http://127.0.0.1:8790",
    )
    for item in candidates:
        clean = str(item or "").strip().rstrip("/")
        if clean:
            return clean
    return ""


def _search_topic(topic: str, bridge_base_url: str, timeout: float = 20.0) -> list[dict[str, Any]]:
    response = requests.post(
        f"{bridge_base_url}/search",
        json={"query": topic},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return []
    filtered: list[dict[str, Any]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "") or "").strip()
        title = str(item.get("title", "") or "").strip()
        if not title:
            continue
        if url and not VIDEO_URL_RE.search(url):
            continue
        score = _relevance_score(title, topic)
        item_copy = dict(item)
        item_copy["__score"] = score
        filtered.append(item_copy)
    filtered.sort(key=lambda row: float(row.get("__score", 0.0)), reverse=True)
    return filtered


def _collect_video(topic: str, url: str, bridge_base_url: str, timeout: float = 50.0) -> dict[str, Any]:
    body = {
        "topic": topic,
        "source": {
            "url": url,
            "sourceType": "video",
            "platform": "bilibili",
        },
    }
    response = requests.post(f"{bridge_base_url}/collect", json=body, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    source = payload.get("source")
    return source if isinstance(source, dict) else {}


def _build_note_content(
    *,
    topic: str,
    title: str,
    author: str,
    published_at: str,
    url: str,
    transcript: str,
) -> str:
    highlights = _extract_highlights(transcript, topic=topic, limit=14)
    lines: list[str] = [
        "## Topic",
        "",
        topic,
        "",
        "## Source Metadata",
        "",
        f"- title: {title or 'unknown'}",
        f"- author: {author or 'unknown'}",
        f"- published_at: {published_at or 'unknown'}",
        f"- url: {url or 'unknown'}",
        "",
        "## High-Value Highlights",
        "",
    ]
    if highlights:
        for index, item in enumerate(highlights, 1):
            lines.append(f"{index}. {item}")
    else:
        lines.append("1. No reliable highlight sentences were extracted.")
    lines.extend(["", "## Transcript (Cleaned)", "", transcript[:18000].strip() or ""])
    return "\n".join(lines).strip()


def upgrade_knowledge_library_from_bilibili(
    *,
    topics: list[str] | None = None,
    per_topic_limit: int = 2,
    max_collect: int = DEFAULT_MAX_COLLECT,
    include_processed: bool = False,
    adapter_dir: str = "",
) -> dict[str, Any]:
    bridge_base_url = _resolve_bridge_base_url()
    if not bridge_base_url:
        return {
            "status": "bridge_unconfigured",
            "error": "Cannot resolve Bilibili bridge base URL.",
            "saved_count": 0,
            "saved_items": [],
        }

    clean_topics = []
    for item in topics or DEFAULT_TOPICS:
        clean = _clean(str(item or ""))
        if clean and clean not in clean_topics:
            clean_topics.append(clean)
    if not clean_topics:
        clean_topics = list(DEFAULT_TOPICS)

    state = _load_state(adapter_dir)
    processed_urls = set(state.get("processed_urls", []))
    per_topic_limit = max(1, min(int(per_topic_limit or 2), 5))
    max_collect = max(1, min(int(max_collect or DEFAULT_MAX_COLLECT), 20))

    queue: list[dict[str, str]] = []
    queue_urls: set[str] = set()
    search_log: list[dict[str, Any]] = []
    for topic in clean_topics:
        try:
            results = _search_topic(topic=topic, bridge_base_url=bridge_base_url)
        except Exception as error:
            search_log.append({"topic": topic, "status": "search_error", "error": str(error)})
            continue
        accepted = 0
        for row in results:
            if accepted >= per_topic_limit:
                break
            url = str(row.get("url", "") or "").strip()
            title = str(row.get("title", "") or "").strip()
            if not url:
                continue
            if url in queue_urls:
                continue
            if (not include_processed) and url in processed_urls:
                continue
            queue.append({"topic": topic, "url": url, "title": title})
            queue_urls.add(url)
            accepted += 1
        search_log.append(
            {
                "topic": topic,
                "status": "ok",
                "raw_count": len(results),
                "accepted_count": accepted,
            }
        )

    saved_items: list[dict[str, Any]] = []
    skipped_items: list[dict[str, Any]] = []
    for item in queue[:max_collect]:
        topic = item["topic"]
        url = item["url"]
        try:
            source = _collect_video(topic=topic, url=url, bridge_base_url=bridge_base_url)
        except Exception as error:
            skipped_items.append({"topic": topic, "url": url, "status": "collect_error", "error": str(error)})
            continue
        title = _clean(str(source.get("title", "") or "")) or _clean(item.get("title", "")) or "Bilibili Knowledge Video"
        author = _clean(str(source.get("author", "") or ""))
        published_at = _clean(str(source.get("publishedAt", "") or ""))
        subtitle_status = _clean(str(source.get("subtitleStatus", "") or ""))
        transcript = _clean_transcript(str(source.get("contentText", "") or ""))
        if len(transcript) < 160:
            skipped_items.append(
                {
                    "topic": topic,
                    "url": url,
                    "title": title,
                    "status": "insufficient_transcript",
                    "subtitle_status": subtitle_status,
                }
            )
            continue

        category, subtopic = _pick_category(topic, title, transcript)
        content = _build_note_content(
            topic=topic,
            title=title,
            author=author,
            published_at=published_at,
            url=url,
            transcript=transcript,
        )
        saved = save_source_to_library(
            content=content,
            title=f"[BiliKB] {title}",
            category=category,
            subtopic=subtopic,
            source="bili_bridge_topic_upgrade",
            source_url=url,
            adapter_dir=adapter_dir,
        )
        if str(saved.get("status", "")).strip() != "ok":
            skipped_items.append(
                {
                    "topic": topic,
                    "url": url,
                    "title": title,
                    "status": "save_failed",
                    "error": str(saved.get("error", "") or saved.get("content_preview", "")).strip(),
                }
            )
            continue

        processed_urls.add(url)
        saved_items.append(
            {
                "topic": topic,
                "url": url,
                "title": title,
                "author": author,
                "subtitle_status": subtitle_status,
                "path": str(saved.get("path", "")),
                "top_label": str(saved.get("top_label", "")),
                "subtopic_label": str(saved.get("subtopic_label", "")),
                "char_count": int(saved.get("char_count", 0) or 0),
            }
        )

    state["processed_urls"] = sorted(processed_urls)
    _save_state(state, adapter_dir=adapter_dir)

    report = {
        "status": "ok",
        "bridge_base_url": bridge_base_url,
        "topics": clean_topics,
        "search_log": search_log,
        "saved_count": len(saved_items),
        "skipped_count": len(skipped_items),
        "saved_items": saved_items,
        "skipped_items": skipped_items,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }
    report_path = _report_path(adapter_dir)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_path"] = str(report_path)
    return report
