from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime

from knowledge_store import CATEGORY_TREE, SUPPORTED_TEXT_EXTENSIONS, ensure_library_layout, get_library_root


SPACE_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,24}|[A-Za-z0-9_./:+-]{2,48}")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
ORDERED_ITEM_RE = re.compile(r"^\s{0,3}(\d+)[\.\)]\s+(.+?)\s*$")
BULLET_ITEM_RE = re.compile(r"^\s{0,6}[-*+]\s+(.+?)\s*$")
URL_RE = re.compile(r"https?://[^\s)>\]]+")
TRUST_LEVEL_SCORES = {"low": 0.2, "medium": 0.6, "high": 1.0}
TRUST_SOURCE_PREFIX = {
    "official_doc": "high",
    "research_paper": "high",
    "github": "high",
    "video_import": "medium",
    "webpage_import": "medium",
    "bili_bridge_topic_upgrade": "medium",
    "conversation_note": "low",
    "realtime_exchange_stream": "low",
}
LIBRARY_INDEX_FILENAME = "library_index_v1.json"
LIBRARY_HEALTH_REPORT_FILENAME = "library_health_report_v1.json"
GARBLED_MARKERS = ("閵", "閿", "缁", "鐏", "锟", "鈥", "銆")


def _clean(text: str) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _clip(text: str, limit: int = 220) -> str:
    clean = _clean(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 1, 0)].rstrip() + "…"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _runtime_dir(adapter_dir: str = "") -> Path:
    base = Path(adapter_dir).resolve() if adapter_dir else Path(__file__).resolve().parent.parent
    return base / "runtime"


def _library_index_path(adapter_dir: str = "") -> Path:
    return _runtime_dir(adapter_dir) / LIBRARY_INDEX_FILENAME


def _library_health_report_path(adapter_dir: str = "") -> Path:
    return _runtime_dir(adapter_dir) / LIBRARY_HEALTH_REPORT_FILENAME


def _load_library_index(adapter_dir: str = "") -> dict[str, object]:
    path = _library_index_path(adapter_dir)
    if not path.exists():
        return {"updated_at": "", "entries": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"updated_at": "", "entries": {}}
    if not isinstance(payload, dict):
        return {"updated_at": "", "entries": {}}
    entries = payload.get("entries")
    if not isinstance(entries, dict):
        entries = {}
    return {"updated_at": str(payload.get("updated_at", "")).strip(), "entries": entries}


def _save_library_index(index_payload: dict[str, object], adapter_dir: str = "") -> None:
    path = _library_index_path(adapter_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = index_payload.get("entries")
    if not isinstance(entries, dict):
        entries = {}
    payload = {
        "updated_at": _now(),
        "entries": entries,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _infer_source_kind(source: str = "", source_url: str = "") -> str:
    source_text = str(source or "").strip().lower()
    url_text = str(source_url or "").strip().lower()
    host = urlparse(url_text).netloc.lower()
    if "arxiv.org" in host or "acm.org" in host or "ieee.org" in host:
        return "research_paper"
    if "github.com" in host or "gist.githubusercontent.com" in host or "raw.githubusercontent.com" in host:
        return "github"
    if "docs." in host or "developer." in host or "readthedocs" in host:
        return "official_doc"
    if "bilibili.com" in host or source_text.startswith("video_"):
        return "video_import"
    if source_text:
        for prefix in TRUST_SOURCE_PREFIX:
            if source_text.startswith(prefix):
                return prefix
    if url_text:
        return "webpage_import"
    return source_text or "manual_note"


def _infer_trust_level(source_kind: str = "", source: str = "") -> str:
    kind_text = str(source_kind or "").strip().lower()
    if kind_text in TRUST_SOURCE_PREFIX:
        return TRUST_SOURCE_PREFIX[kind_text]
    source_text = str(source or "").strip().lower()
    for prefix, level in TRUST_SOURCE_PREFIX.items():
        if source_text.startswith(prefix):
            return level
    return "medium"


def _count_headings(text: str) -> int:
    return sum(1 for line in str(text or "").splitlines() if HEADING_RE.match(line.rstrip()))


def _estimate_quality_score(body_raw: str = "", source_url: str = "", trust_level: str = "medium") -> int:
    normalized = _normalize_multiline_body(body_raw)
    char_count = len(_clean(normalized))
    heading_count = _count_headings(normalized)
    line_count = len([line for line in normalized.splitlines() if line.strip()])
    score = 20.0
    score += min(char_count / 1200.0, 1.0) * 38.0
    score += min(heading_count / 4.0, 1.0) * 16.0
    score += min(line_count / 28.0, 1.0) * 12.0
    if str(source_url or "").strip():
        score += 8.0
    score += TRUST_LEVEL_SCORES.get(str(trust_level).strip().lower(), 0.6) * 12.0
    return int(max(0, min(round(score), 100)))


def _parse_doc_metadata(text: str) -> dict[str, str]:
    metadata: dict[str, str] = {}
    lines = str(text or "").splitlines()
    for line in lines[0:24]:
        clean = line.strip()
        if not clean.startswith("- "):
            if clean and not clean.startswith("#"):
                break
            continue
        if ":" not in clean:
            continue
        key, value = clean[2:].split(":", 1)
        key_text = _clean(key).lower()
        value_text = str(value or "").strip()
        if key_text:
            metadata[key_text] = value_text
    return metadata


def _recover_source_url(metadata: dict[str, str], text: str) -> str:
    for key in ("url", "source_url", "original_url", "raw_url"):
        candidate = str(metadata.get(key, "")).strip()
        if candidate.startswith("http://") or candidate.startswith("https://"):
            return candidate
    for line in str(text or "").splitlines()[:80]:
        if ":" not in line:
            continue
        clean = line.strip()
        if not clean.startswith("- "):
            continue
        key_text, value = clean[2:].split(":", 1)
        key_norm = _clean(key_text).lower()
        if key_norm not in {"url", "source_url", "original_url", "raw_url"}:
            continue
        candidate = str(value or "").strip()
        if candidate.startswith("http://") or candidate.startswith("https://"):
            return candidate
    match = URL_RE.search(str(text or ""))
    return str(match.group(0)).strip() if match else ""


def _upsert_library_index_entry(entry: dict[str, object], adapter_dir: str = "") -> None:
    path_text = str(entry.get("path", "")).strip()
    if not path_text:
        return
    payload = _load_library_index(adapter_dir)
    entries = payload.get("entries")
    if not isinstance(entries, dict):
        entries = {}
    entries[path_text] = entry
    payload["entries"] = entries
    _save_library_index(payload, adapter_dir)

def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _build_indexes() -> tuple[dict[str, dict], dict[str, dict]]:
    top_index: dict[str, dict] = {}
    node_index: dict[str, dict] = {}

    for top in CATEGORY_TREE:
        top_id = str(top["id"])
        top_label = str(top["label"])
        top_index[top_id] = {"id": top_id, "label": top_label}
        top_index[top_label] = {"id": top_id, "label": top_label}
        top_index[top_label.lower()] = {"id": top_id, "label": top_label}

        for child in top.get("children", []):
            child_id = str(child["id"])
            child_label = str(child["label"])
            node_id = f"{top_id}.{child_id}"
            entry = {
                "id": node_id,
                "top_id": top_id,
                "top_label": top_label,
                "child_id": child_id,
                "child_label": child_label,
                "keywords": [str(item).strip() for item in child.get("keywords", []) if str(item).strip()],
                "top_keywords": [str(item).strip() for item in top.get("keywords", []) if str(item).strip()],
            }
            for key in (
                node_id,
                child_id,
                child_label,
                child_label.lower(),
                f"{top_label}.{child_label}",
                f"{top_id}.{child_id}",
            ):
                node_index[key] = entry

    return top_index, node_index


TOP_INDEX, NODE_INDEX = _build_indexes()


def resolve_category(category: str = "", subtopic: str = "") -> dict[str, str]:
    category_key = _clean(category)
    subtopic_key = _clean(subtopic)

    if subtopic_key:
        entry = NODE_INDEX.get(subtopic_key) or NODE_INDEX.get(subtopic_key.lower())
        if entry:
            return {
                "top_id": entry["top_id"],
                "top_label": entry["top_label"],
                "node_id": entry["id"],
                "subtopic_id": entry["child_id"],
                "subtopic_label": entry["child_label"],
            }

    if category_key:
        entry = NODE_INDEX.get(category_key) or NODE_INDEX.get(category_key.lower())
        if entry:
            return {
                "top_id": entry["top_id"],
                "top_label": entry["top_label"],
                "node_id": entry["id"],
                "subtopic_id": entry["child_id"],
                "subtopic_label": entry["child_label"],
            }

        top = TOP_INDEX.get(category_key) or TOP_INDEX.get(category_key.lower())
        if top:
            top_id = top["id"]
            first_child = next(item for item in CATEGORY_TREE if item["id"] == top_id)["children"][0]
            return {
                "top_id": top_id,
                "top_label": top["label"],
                "node_id": f"{top_id}.{first_child['id']}",
                "subtopic_id": str(first_child["id"]),
                "subtopic_label": str(first_child["label"]),
            }

    return {}


def infer_category(text: str = "", *, fallback_top_id: str = "engineering") -> dict[str, str]:
    lowered = _clean(text).lower()
    best_entry: dict | None = None
    best_score = -1.0

    for entry in {value["id"]: value for value in NODE_INDEX.values()}.values():
        score = 0.0
        for keyword in entry.get("keywords", []):
            keyword_text = keyword.lower()
            if keyword_text and keyword_text in lowered:
                score += 2.2 if len(keyword_text) >= 3 else 1.2
        for keyword in entry.get("top_keywords", []):
            keyword_text = keyword.lower()
            if keyword_text and keyword_text in lowered:
                score += 0.7
        if score > best_score:
            best_score = score
            best_entry = entry

    if best_entry and best_score > 0:
        return {
            "top_id": best_entry["top_id"],
            "top_label": best_entry["top_label"],
            "node_id": best_entry["id"],
            "subtopic_id": best_entry["child_id"],
            "subtopic_label": best_entry["child_label"],
        }

    fallback_top = TOP_INDEX.get(fallback_top_id) or TOP_INDEX.get("engineering") or TOP_INDEX.get("science")
    top_id = str(fallback_top["id"])
    top_label = str(fallback_top["label"])
    top = next(item for item in CATEGORY_TREE if item["id"] == top_id)
    first_child = top["children"][0]
    return {
        "top_id": top_id,
        "top_label": top_label,
        "node_id": f"{top_id}.{first_child['id']}",
        "subtopic_id": str(first_child["id"]),
        "subtopic_label": str(first_child["label"]),
    }


def _iter_library_files(adapter_dir: str = "", selection: dict[str, str] | None = None) -> list[dict]:
    ensure_library_layout(adapter_dir)
    library_root = get_library_root(adapter_dir)
    selected_top_id = str((selection or {}).get("top_id", "")).strip()
    selected_subtopic_id = str((selection or {}).get("subtopic_id", "")).strip()

    files: list[dict] = []
    for path in library_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in SUPPORTED_TEXT_EXTENSIONS:
            continue
        try:
            rel = path.relative_to(library_root)
        except Exception:
            continue
        parts = list(rel.parts)
        if len(parts) < 3:
            continue
        top_id, subtopic_id = parts[0], parts[1]
        if selected_top_id and top_id != selected_top_id:
            continue
        if selected_subtopic_id and subtopic_id != selected_subtopic_id:
            continue
        node = resolve_category(top_id, subtopic_id)
        files.append(
            {
                "path": path,
                "top_id": top_id,
                "subtopic_id": subtopic_id,
                "top_label": node.get("top_label", top_id),
                "subtopic_label": node.get("subtopic_label", subtopic_id),
            }
        )
    return files


def _top_entry_from_id(top_id: str) -> dict | None:
    for item in CATEGORY_TREE:
        if str(item.get("id", "")).strip() == str(top_id or "").strip():
            return item
    return None


def _build_browser_node(path: Path) -> dict[str, object]:
    is_dir = path.is_dir()
    node: dict[str, object] = {
        "label": path.name,
        "kind": "directory" if is_dir else "file",
        "path": str(path),
    }
    if is_dir:
        children: list[dict[str, object]] = []
        entries = sorted(
            list(path.iterdir()),
            key=lambda item: (0 if item.is_dir() else 1, item.name.lower()),
        )
        for child in entries:
            if child.is_dir() or child.suffix.lower() in SUPPORTED_TEXT_EXTENSIONS:
                children.append(_build_browser_node(child))
        node["children"] = children
    else:
        node["title"] = path.stem
        node["extension"] = path.suffix.lower()
    return node


def build_library_browser_payload(top_id: str = "", adapter_dir: str = "") -> dict[str, object]:
    ensure_library_layout(adapter_dir)
    clean_top_id = str(top_id or "").strip()
    library_root = get_library_root(adapter_dir)

    if clean_top_id:
        top_dir = library_root / clean_top_id
        top_entry = _top_entry_from_id(clean_top_id)
        if top_dir.exists() and top_dir.is_dir():
            return {
                "status": "ok",
                "root_label": str(top_entry.get("label", clean_top_id)) if isinstance(top_entry, dict) else clean_top_id,
                "root_kind": "directory",
                "root_path": str(top_dir),
                "top_id": clean_top_id,
                "tree": _build_browser_node(top_dir),
            }

    return {
        "status": "ok",
        "root_label": "Knowledge Library",
        "root_kind": "directory",
        "root_path": str(library_root),
        "top_id": "",
        "tree": _build_browser_node(library_root),
    }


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


def search_library(query: str, top_k: int = 5, category: str = "", subtopic: str = "", adapter_dir: str = "") -> dict[str, object]:
    clean_query = _clean(query)
    if not clean_query:
        return {
            "status": "empty_query",
            "query": "",
            "total_hits": 0,
            "hits": [],
            "content_preview": "还没有检索词，暂时无法搜索知识库。",
        }

    selection = resolve_category(category, subtopic)
    terms = _tokenize(clean_query)
    hits: list[dict] = []

    for item in _iter_library_files(adapter_dir, selection):
        text = _read_text(item["path"])
        if not text:
            continue
        metadata = _parse_doc_metadata(text)
        lowered = text.lower()
        score = 0.0
        if clean_query.lower() in lowered:
            score += 8.0
        for token in terms:
            probe = token.lower()
            occurrences = lowered.count(probe)
            if occurrences <= 0:
                continue
            score += min(occurrences, 4) * (1.4 if len(probe) >= 4 else 0.8)

        path_text = str(item["path"].name).lower()
        if clean_query.lower() in path_text:
            score += 3.0
        for token in terms:
            probe = token.lower()
            if probe in path_text:
                score += 1.0
            if probe in str(item["top_label"]).lower() or probe in str(item["subtopic_label"]).lower():
                score += 0.6

        quality_score = 0
        try:
            quality_score = int(float(metadata.get("quality_score", "0") or 0))
        except Exception:
            quality_score = 0
        trust_level = str(metadata.get("trust_level", "")).strip().lower()
        source_kind = str(metadata.get("source_kind", "")).strip().lower()
        heading_count = _count_headings(text)

        score += min(max(quality_score, 0), 100) / 100.0 * 2.2
        score += TRUST_LEVEL_SCORES.get(trust_level, 0.5) * 1.1
        score += min(heading_count, 6) * 0.08
        if source_kind in {"official_doc", "research_paper", "github"}:
            score += 0.45

        if score <= 0:
            continue

        snippet = _extract_snippet(text, clean_query, terms)
        hits.append(
            {
                "path": str(item["path"]),
                "title": item["path"].stem,
                "top_label": item["top_label"],
                "subtopic_label": item["subtopic_label"],
                "score": round(score, 2),
                "snippet": snippet,
                "char_count": len(_clean(text)),
                "quality_score": quality_score,
                "trust_level": trust_level or "medium",
                "source_kind": source_kind or "unknown",
                "source_url": str(metadata.get("url", "")).strip(),
            }
        )

    hits.sort(key=lambda entry: (-float(entry["score"]), -int(entry["char_count"]), entry["title"]))
    limited_hits = hits[: max(min(int(top_k or 5), 8), 1)]

    preview_lines = []
    if limited_hits:
        for index, hit in enumerate(limited_hits, 1):
            preview_lines.append(
                f"{index}. {hit['title']} [{hit['top_label']}/{hit['subtopic_label']}] (Q{hit['quality_score']}, {hit['trust_level']})"
            )
            preview_lines.append(f"   {hit['snippet']}")
    else:
        preview_lines.append("没有检索到明显相关的知识库内容。")

    return {
        "status": "ok",
        "query": clean_query,
        "total_hits": len(hits),
        "hits": limited_hits,
        "content_preview": "\n".join(preview_lines).strip(),
        "selected_category": selection,
    }


def _safe_slug(text: str) -> str:
    clean = SAFE_NAME_RE.sub("-", _clean(text)).strip("-._")
    return clean[:48] or "note"


def _default_title(content: str, url: str = "", title: str = "") -> str:
    if _clean(title):
        return _clean(title)
    if _clean(url):
        parsed = urlparse(url)
        host = parsed.netloc or "web"
        tail = (parsed.path.rstrip("/").split("/")[-1] if parsed.path else "") or "page"
        return _clean(f"{host} {tail}")
    clipped = _clip(content, 24)
    return clipped or "Knowledge Note"


def _normalize_multiline_body(text: str) -> str:
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    compact: list[str] = []
    blank_count = 0
    for line in lines:
        if not line.strip():
            blank_count += 1
            if blank_count <= 2:
                compact.append("")
            continue
        blank_count = 0
        compact.append(line)
    return "\n".join(compact).strip()


def _strip_markdown_title(text: str) -> str:
    clean = str(text or "").strip()
    if not clean:
        return ""
    clean = re.sub(r"`([^`]+)`", r"\1", clean)
    clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", clean)
    clean = re.sub(r"\*([^*]+)\*", r"\1", clean)
    clean = re.sub(r"__([^_]+)__", r"\1", clean)
    clean = re.sub(r"_([^_]+)_", r"\1", clean)
    clean = re.sub(r"^[A-Za-z]\.\s*", "", clean)
    clean = re.sub(r"^[（(【\[]?\d+[）)\]】]?\s*", "", clean)
    clean = clean.strip("：:;；- ")
    return _clean(clean)


def _looks_like_knowledge_outline(text: str) -> bool:
    clean = str(text or "").strip()
    if len(clean) < 80:
        return False
    return bool(
        HEADING_RE.search(clean)
        or ORDERED_ITEM_RE.search(clean)
        or clean.count("\n") >= 5
    )


def _extract_topic_folder_title(user_text: str = "", assistant_reply: str = "") -> str:
    for line in str(assistant_reply or "").splitlines():
        match = HEADING_RE.match(line)
        if not match:
            continue
        title = _strip_markdown_title(match.group(2))
        if 2 <= len(title) <= 32:
            return title
    prompt_title = _strip_markdown_title(_clip(user_text, 28))
    if prompt_title:
        return prompt_title
    reply_title = _strip_markdown_title(_clip(assistant_reply, 28))
    return reply_title or "Knowledge Topic"


def _extract_ordered_sections(text: str) -> list[dict[str, object]]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.rstrip()
        ordered_match = ORDERED_ITEM_RE.match(line)
        if ordered_match:
            title = _strip_markdown_title(ordered_match.group(2))
            if title:
                current = {"title": title, "lines": [], "bullets": []}
                sections.append(current)
            continue
        if current is None:
            continue
        bullet_match = BULLET_ITEM_RE.match(line)
        if bullet_match:
            bullet_title = _strip_markdown_title(bullet_match.group(1))
            if bullet_title:
                bullets = current.get("bullets")
                if isinstance(bullets, list):
                    bullets.append(bullet_title)
            continue
        stripped = line.strip()
        if stripped:
            lines = current.get("lines")
            if isinstance(lines, list):
                lines.append(stripped)
    return sections if len(sections) >= 2 else []


def _extract_heading_sections(text: str) -> list[dict[str, object]]:
    sections: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw_line in str(text or "").splitlines():
        line = raw_line.rstrip()
        heading_match = HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            title = _strip_markdown_title(heading_match.group(2))
            if not title:
                continue
            if level <= 2:
                current = {"title": title, "lines": [], "bullets": []}
                sections.append(current)
            elif current is not None:
                bullets = current.get("bullets")
                if isinstance(bullets, list):
                    bullets.append(title)
            continue
        if current is None:
            continue
        bullet_match = BULLET_ITEM_RE.match(line)
        if bullet_match:
            bullet_title = _strip_markdown_title(bullet_match.group(1))
            if bullet_title:
                bullets = current.get("bullets")
                if isinstance(bullets, list):
                    bullets.append(bullet_title)
            continue
        stripped = line.strip()
        if stripped:
            lines = current.get("lines")
            if isinstance(lines, list):
                lines.append(stripped)
    return sections


def _extract_outline_sections(text: str) -> list[dict[str, object]]:
    ordered_sections = _extract_ordered_sections(text)
    if ordered_sections:
        return ordered_sections
    heading_sections = _extract_heading_sections(text)
    return [section for section in heading_sections if str(section.get("title", "")).strip()]


def _conversation_state_path(adapter_dir: str = "") -> Path:
    return _runtime_dir(adapter_dir) / "conversation_ingest_state.json"


def _load_conversation_state(adapter_dir: str = "") -> dict[str, object]:
    path = _conversation_state_path(adapter_dir)
    if not path.exists():
        return {"recent_digests": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"recent_digests": []}
    if not isinstance(data, dict):
        return {"recent_digests": []}
    digests = data.get("recent_digests")
    if not isinstance(digests, list):
        digests = []
    return {"recent_digests": [str(item).strip() for item in digests if str(item).strip()]}


def _save_conversation_state(state: dict[str, object], adapter_dir: str = "") -> None:
    path = _conversation_state_path(adapter_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    recent = state.get("recent_digests")
    if not isinstance(recent, list):
        recent = []
    payload = {"recent_digests": [str(item).strip() for item in recent if str(item).strip()][-80:]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def append_exchange_to_library(
    *,
    user_text: str = "",
    assistant_reply: str = "",
    category: str = "",
    subtopic: str = "",
    adapter_dir: str = "",
) -> dict[str, object]:
    clean_user = str(user_text or "").strip()
    clean_assistant = str(assistant_reply or "").strip()
    if not clean_user and not clean_assistant:
        return {
            "status": "empty_exchange",
            "content_preview": "本轮没有可写入知识库的对话内容。",
        }

    ensure_library_layout(adapter_dir)
    state = _load_conversation_state(adapter_dir)
    digest = hashlib.sha1(f"{clean_user}\n---\n{clean_assistant}".encode("utf-8")).hexdigest()[:16]
    recent_digests = state.get("recent_digests", [])
    if isinstance(recent_digests, list) and digest in recent_digests:
        return {
            "status": "duplicate",
            "digest": digest,
            "content_preview": "这轮对话已经自动写入过知识库，已跳过重复入库。",
        }

    selected = resolve_category(category, subtopic)
    inferred = infer_category("\n".join(part for part in (clean_user, clean_assistant) if part))
    target = selected or inferred
    target_dir = get_library_root(adapter_dir) / target["top_id"] / target["subtopic_id"]
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = time.strftime("%Y%m%d", time.localtime())
    file_path = target_dir / f"conversation_stream_{stamp}.md"
    if not file_path.exists():
        header = [
            f"# Realtime Conversation Stream {stamp}",
            "",
            f"- category: {target['top_label']} / {target['subtopic_label']}",
            f"- source: realtime_exchange_stream",
            "",
        ]
        file_path.write_text("\n".join(header), encoding="utf-8")

    entry_lines = [
        f"## {_now()}",
        f"- digest: {digest}",
        f"- user_chars: {len(_clean(clean_user))}",
        f"- assistant_chars: {len(_clean(clean_assistant))}",
        "",
    ]
    if clean_user:
        entry_lines.extend(["### User", "", clean_user, ""])
    if clean_assistant:
        entry_lines.extend(["### Assistant", "", clean_assistant, ""])
    entry_lines.append("---")
    entry_lines.append("")

    with file_path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(entry_lines))

    recent_list = [str(item).strip() for item in recent_digests if str(item).strip()] if isinstance(recent_digests, list) else []
    recent_list.append(digest)
    _save_conversation_state({"recent_digests": recent_list}, adapter_dir=adapter_dir)

    preview = "\n".join(
        [
            "本轮对话已实时写入知识库。",
            f"分类：{target['top_label']} / {target['subtopic_label']}",
            f"路径：{file_path}",
        ]
    ).strip()
    return {
        "status": "ok",
        "digest": digest,
        "path": str(file_path),
        "top_id": target["top_id"],
        "top_label": target["top_label"],
        "subtopic_id": target["subtopic_id"],
        "subtopic_label": target["subtopic_label"],
        "content_preview": preview,
    }


def build_structured_knowledge_from_exchange(
    *,
    user_text: str = "",
    assistant_reply: str = "",
    category: str = "",
    subtopic: str = "",
    adapter_dir: str = "",
) -> dict[str, object]:
    clean_user = str(user_text or "").strip()
    clean_assistant = str(assistant_reply or "").strip()
    if not _looks_like_knowledge_outline(clean_assistant):
        return {
            "status": "skipped",
            "content_preview": "Skip structured folder generation for this reply.",
        }

    ensure_library_layout(adapter_dir)
    selected = resolve_category(category, subtopic)
    inferred = infer_category("\n".join(part for part in (clean_user, clean_assistant) if part))
    target = selected or inferred
    target_dir = get_library_root(adapter_dir) / target["top_id"] / target["subtopic_id"]
    target_dir.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha1(f"{clean_user}\n===\n{clean_assistant}".encode("utf-8")).hexdigest()[:10]
    topic_title = _extract_topic_folder_title(clean_user, clean_assistant)
    topic_dir = target_dir / f"{time.strftime('%Y%m%d_%H%M%S', time.localtime())}_{_safe_slug(topic_title)}_{digest}"
    if topic_dir.exists():
        return {
            "status": "duplicate",
            "path": str(topic_dir),
            "content_preview": "Structured folder already exists for this reply.",
        }
    topic_dir.mkdir(parents=True, exist_ok=True)

    sections = _extract_outline_sections(clean_assistant)
    root_lines = [
        f"# {topic_title}",
        "",
        f"- saved_at: {_now()}",
        "- source: auto_structured_knowledge",
        f"- category: {target['top_label']} / {target['subtopic_label']}",
        f"- prompt: {_clean(clean_user)}",
        "",
        "## Full Reply",
        "",
        clean_assistant,
        "",
    ]
    root_index_path = topic_dir / "index.md"
    root_index_path.write_text("\n".join(root_lines), encoding="utf-8")

    created_paths: list[str] = [str(root_index_path)]
    for section_index, section in enumerate(sections, 1):
        title = _strip_markdown_title(section.get("title", ""))
        if not title:
            continue
        section_dir = topic_dir / f"{section_index:02d}_{_safe_slug(title)}"
        section_dir.mkdir(parents=True, exist_ok=True)
        section_lines = [
            f"# {title}",
            "",
            "- source: auto_structured_knowledge",
            f"- parent_topic: {topic_title}",
            "",
        ]
        intro_lines = section.get("lines")
        if isinstance(intro_lines, list) and any(str(item).strip() for item in intro_lines):
            section_lines.extend([str(item).rstrip() for item in intro_lines if str(item).strip()])
            section_lines.append("")
        bullets = section.get("bullets")
        if isinstance(bullets, list) and bullets:
            section_lines.append("## Subtopics")
            section_lines.append("")
            for bullet in bullets:
                bullet_title = _strip_markdown_title(str(bullet))
                if bullet_title:
                    section_lines.append(f"- {bullet_title}")
            section_lines.append("")
        section_index_path = section_dir / "index.md"
        section_index_path.write_text("\n".join(section_lines), encoding="utf-8")
        created_paths.append(str(section_index_path))

        if isinstance(bullets, list):
            for bullet_index, bullet in enumerate(bullets[:24], 1):
                bullet_title = _strip_markdown_title(str(bullet))
                if not bullet_title:
                    continue
                bullet_lines = [
                    f"# {bullet_title}",
                    "",
                    "- source: auto_structured_knowledge",
                    f"- parent_topic: {topic_title}",
                    f"- parent_section: {title}",
                    "",
                    "## 定义",
                    "",
                    "待补充",
                    "",
                    "## 关键点",
                    "",
                    "- 待补充",
                    "",
                    "## 例子",
                    "",
                    "- 待补充",
                    "",
                    "## 常见误区",
                    "",
                    "- 待补充",
                    "",
                    "## 自测问题",
                    "",
                    "- 待补充",
                    "",
                    "## 延伸",
                    "",
                    "- 待补充",
                    "",
                ]
                bullet_path = section_dir / f"{bullet_index:02d}_{_safe_slug(bullet_title)}.md"
                bullet_path.write_text("\n".join(bullet_lines), encoding="utf-8")
                created_paths.append(str(bullet_path))

    return {
        "status": "ok",
        "path": str(topic_dir),
        "created_paths": created_paths,
        "top_id": target["top_id"],
        "top_label": target["top_label"],
        "subtopic_id": target["subtopic_id"],
        "subtopic_label": target["subtopic_label"],
        "content_preview": "\n".join(
            [
                "Structured knowledge folder created.",
                f"Category: {target['top_label']} / {target['subtopic_label']}",
                f"Path: {topic_dir}",
            ]
        ).strip(),
    }


def save_source_to_library(
    *,
    content: str,
    title: str = "",
    category: str = "",
    subtopic: str = "",
    source: str = "manual_note",
    source_url: str = "",
    adapter_dir: str = "",
) -> dict[str, object]:
    body_raw = _normalize_multiline_body(content)
    body = _clean(body_raw)
    if not body:
        return {
            "status": "empty_content",
            "error": "内容为空，无法写入知识库。",
            "content_preview": "内容为空，无法写入知识库。",
        }

    ensure_library_layout(adapter_dir)
    selected = resolve_category(category, subtopic)
    inferred = infer_category(" ".join(part for part in (title, source_url, body[:1200]) if part))
    target = selected or inferred

    library_root = get_library_root(adapter_dir)
    target_dir = library_root / target["top_id"] / target["subtopic_id"]
    target_dir.mkdir(parents=True, exist_ok=True)

    final_title = _default_title(body, source_url, title)
    source_kind = _infer_source_kind(source, source_url)
    trust_level = _infer_trust_level(source_kind, source)
    quality_score = _estimate_quality_score(body_raw=body_raw, source_url=source_url, trust_level=trust_level)
    heading_count = _count_headings(body_raw)
    timestamp = time.strftime("%Y%m%d_%H%M%S", time.localtime())
    file_name = f"{timestamp}_{_safe_slug(final_title)}.md"
    path = target_dir / file_name

    lines = [
        f"# {final_title}",
        "",
        f"- saved_at: {_now()}",
        f"- source: {source}",
        f"- category: {target['top_label']} / {target['subtopic_label']}",
        f"- source_kind: {source_kind}",
        f"- trust_level: {trust_level}",
        f"- quality_score: {quality_score}",
        f"- last_verified: {_now()}",
    ]
    if source_url:
        lines.append(f"- url: {source_url}")
    lines.extend(["", body_raw, ""])
    path.write_text("\n".join(lines), encoding="utf-8")

    index_entry = {
        "path": str(path),
        "title": final_title,
        "top_id": target["top_id"],
        "top_label": target["top_label"],
        "subtopic_id": target["subtopic_id"],
        "subtopic_label": target["subtopic_label"],
        "saved_at": _now(),
        "source": str(source or "").strip(),
        "source_url": str(source_url or "").strip(),
        "source_kind": source_kind,
        "trust_level": trust_level,
        "quality_score": quality_score,
        "last_verified": _now(),
        "char_count": len(body),
        "heading_count": heading_count,
    }
    _upsert_library_index_entry(index_entry, adapter_dir)

    preview = "\n".join(
        [
            f"已写入知识库：{final_title}",
            f"分类：{target['top_label']} / {target['subtopic_label']}",
            f"路径：{path}",
        ]
    ).strip()

    return {
        "status": "ok",
        "title": final_title,
        "path": str(path),
        "top_id": target["top_id"],
        "top_label": target["top_label"],
        "subtopic_id": target["subtopic_id"],
        "subtopic_label": target["subtopic_label"],
        "char_count": len(body),
        "source_kind": source_kind,
        "trust_level": trust_level,
        "quality_score": quality_score,
        "content_preview": preview,
        "direct_reply": preview,
    }


def rebuild_library_index(adapter_dir: str = "") -> dict[str, object]:
    ensure_library_layout(adapter_dir)
    entries: dict[str, object] = {}
    scanned = 0
    for item in _iter_library_files(adapter_dir):
        path = item["path"]
        text = _read_text(path)
        if not text:
            continue
        scanned += 1
        metadata = _parse_doc_metadata(text)
        source = str(metadata.get("source", "")).strip()
        source_url = _recover_source_url(metadata, text)
        source_kind = str(metadata.get("source_kind", "")).strip() or _infer_source_kind(source, source_url)
        trust_level = str(metadata.get("trust_level", "")).strip() or _infer_trust_level(source_kind, source)
        try:
            quality_score = int(float(metadata.get("quality_score", "0") or 0))
        except Exception:
            quality_score = 0
        if quality_score <= 0:
            quality_score = _estimate_quality_score(text, source_url, trust_level)
        heading_count = _count_headings(text)
        char_count = len(_clean(text))
        title = str(path.stem).strip()
        saved_at = str(metadata.get("saved_at", "")).strip()
        last_verified = str(metadata.get("last_verified", "")).strip() or saved_at or _now()

        entry = {
            "path": str(path),
            "title": title,
            "top_id": item["top_id"],
            "top_label": item["top_label"],
            "subtopic_id": item["subtopic_id"],
            "subtopic_label": item["subtopic_label"],
            "saved_at": saved_at,
            "source": source,
            "source_url": source_url,
            "source_kind": source_kind,
            "trust_level": trust_level,
            "quality_score": quality_score,
            "last_verified": last_verified,
            "char_count": char_count,
            "heading_count": heading_count,
        }
        entries[str(path)] = entry

    payload = {"updated_at": _now(), "entries": entries}
    _save_library_index(payload, adapter_dir)
    return {
        "status": "ok",
        "index_path": str(_library_index_path(adapter_dir)),
        "updated_at": payload["updated_at"],
        "entry_count": len(entries),
        "scanned_files": scanned,
    }


def scan_library_health(adapter_dir: str = "", max_issues: int = 160) -> dict[str, object]:
    ensure_library_layout(adapter_dir)
    rebuild_result = rebuild_library_index(adapter_dir)
    index_payload = _load_library_index(adapter_dir)
    entries = index_payload.get("entries")
    if not isinstance(entries, dict):
        entries = {}

    issues: list[dict[str, object]] = []
    severity_count = {"low": 0, "medium": 0, "high": 0}
    quality_total = 0.0
    quality_count = 0

    for entry in entries.values():
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", "")).strip()
        quality = float(entry.get("quality_score", 0) or 0)
        quality_total += quality
        quality_count += 1

        char_count = int(entry.get("char_count", 0) or 0)
        heading_count = int(entry.get("heading_count", 0) or 0)
        source_url = str(entry.get("source_url", "")).strip()
        trust_level = str(entry.get("trust_level", "")).strip().lower() or "medium"
        source_kind = str(entry.get("source_kind", "")).strip().lower()
        saved_at = str(entry.get("saved_at", "")).strip()

        if char_count < 220:
            issues.append({"severity": "medium", "path": path, "reason": f"content too short ({char_count} chars)"})
        if heading_count < 2 and char_count > 520:
            issues.append({"severity": "low", "path": path, "reason": "long note has weak section structure"})
        if not source_url and source_kind not in {"conversation_note", "realtime_exchange_stream", "auto_structured_knowledge"}:
            issues.append({"severity": "medium", "path": path, "reason": "missing source url"})
        if trust_level == "low" and char_count > 900:
            issues.append({"severity": "low", "path": path, "reason": "large low-trust note, needs verification"})

        if saved_at:
            try:
                saved_dt = datetime.strptime(saved_at, "%Y-%m-%d %H:%M:%S")
                age_days = max((datetime.now() - saved_dt).days, 0)
                if age_days >= 240:
                    issues.append({"severity": "low", "path": path, "reason": f"stale note ({age_days} days old)"})
            except Exception:
                issues.append({"severity": "low", "path": path, "reason": "saved_at format invalid"})

        text = _read_text(Path(path)) if path else ""
        if any(marker in text for marker in GARBLED_MARKERS):
            issues.append({"severity": "high", "path": path, "reason": "possible garbled encoding fragments"})

    deduped: list[dict[str, object]] = []
    seen = set()
    for issue in issues:
        key = f"{issue.get('severity')}|{issue.get('path')}|{issue.get('reason')}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(issue)

    priority = {"high": 0, "medium": 1, "low": 2}
    deduped.sort(key=lambda item: (priority.get(str(item.get("severity", "low")), 9), str(item.get("path", ""))))
    limited = deduped[: max(1, min(int(max_issues or 160), 500))]

    for issue in limited:
        level = str(issue.get("severity", "low"))
        if level in severity_count:
            severity_count[level] += 1

    avg_quality = round(quality_total / quality_count, 2) if quality_count else 0.0
    report = {
        "status": "ok",
        "generated_at": _now(),
        "index_path": rebuild_result.get("index_path", str(_library_index_path(adapter_dir))),
        "entry_count": quality_count,
        "average_quality_score": avg_quality,
        "issues_total": len(deduped),
        "issues": limited,
        "severity_count": severity_count,
    }
    report_path = _library_health_report_path(adapter_dir)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_path"] = str(report_path)
    return report


def backfill_library_metadata_headers(adapter_dir: str = "") -> dict[str, object]:
    ensure_library_layout(adapter_dir)
    updated = 0
    scanned = 0
    for item in _iter_library_files(adapter_dir):
        path = item["path"]
        text = _read_text(path)
        if not text:
            continue
        scanned += 1
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        metadata = _parse_doc_metadata(text)
        source = str(metadata.get("source", "")).strip() or "manual_note"
        source_url = _recover_source_url(metadata, text)
        source_kind_existing = str(metadata.get("source_kind", "")).strip()
        trust_level_existing = str(metadata.get("trust_level", "")).strip()
        source_kind = source_kind_existing or _infer_source_kind(source, source_url)
        trust_level = trust_level_existing or _infer_trust_level(source_kind, source)
        refreshed = False
        if source_url and source_kind in {"conversation_note", "manual_note", "webpage_import"}:
            upgraded_source_kind = _infer_source_kind(source, source_url)
            upgraded_trust_level = _infer_trust_level(upgraded_source_kind, source)
            if upgraded_source_kind != source_kind or upgraded_trust_level != trust_level:
                source_kind = upgraded_source_kind
                trust_level = upgraded_trust_level
                refreshed = True
        quality_score = str(metadata.get("quality_score", "")).strip()
        if not quality_score:
            quality_score = str(_estimate_quality_score(text, source_url, trust_level))
        last_verified = str(metadata.get("last_verified", "")).strip() or str(metadata.get("saved_at", "")).strip() or _now()

        wanted = {
            "source_kind": source_kind,
            "trust_level": trust_level,
            "quality_score": quality_score,
            "last_verified": last_verified,
        }
        missing = [key for key in wanted if not str(metadata.get(key, "")).strip()]
        needs_url = bool(source_url) and not str(metadata.get("url", "")).strip()
        if not missing and not needs_url and not refreshed:
            continue

        insert_at = 0
        for idx, line in enumerate(lines):
            stripped = line.strip()
            if idx == 0 and stripped.startswith("#"):
                continue
            if stripped.startswith("- "):
                insert_at = idx + 1
                continue
            if stripped == "":
                if insert_at == 0:
                    insert_at = idx + 1
                break
            if insert_at == 0:
                insert_at = idx
                break
        for key in missing:
            lines.insert(insert_at, f"- {key}: {wanted[key]}")
            insert_at += 1
        if needs_url:
            lines.insert(insert_at, f"- url: {source_url}")
            insert_at += 1
        if refreshed:
            def _replace_meta_field(raw_line: str, field: str, value: str) -> str:
                if raw_line.strip().lower().startswith(f"- {field}:"):
                    return f"- {field}: {value}"
                return raw_line
            lines = [_replace_meta_field(line, "source_kind", source_kind) for line in lines]
            lines = [_replace_meta_field(line, "trust_level", trust_level) for line in lines]
        path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        updated += 1

    return {
        "status": "ok",
        "scanned_files": scanned,
        "updated_files": updated,
    }


def upgrade_library_structure(adapter_dir: str = "") -> dict[str, object]:
    backfill_result = backfill_library_metadata_headers(adapter_dir)
    index_result = rebuild_library_index(adapter_dir)
    health_result = scan_library_health(adapter_dir)
    return {
        "status": "ok",
        "backfill": backfill_result,
        "index": index_result,
        "health": health_result,
        "content_preview": "\n".join(
            [
                "Library structure upgrade completed.",
                f"Backfilled files: {backfill_result.get('updated_files', 0)}",
                f"Indexed entries: {index_result.get('entry_count', 0)}",
                f"Health issues: {health_result.get('issues_total', 0)}",
                f"Health report: {health_result.get('report_path', '')}",
            ]
        ).strip(),
    }
