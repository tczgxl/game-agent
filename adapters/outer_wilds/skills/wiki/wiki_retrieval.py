from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


PROJECT_DIR = Path(__file__).resolve().parents[3]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

try:
    import project_config
except ImportError:
    project_config = None


WIKI_FILE_NAME = "ow_wiki.json"
DEFAULT_TOP_K = 3
MAX_TOP_K = 5
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_BATCH_SIZE = 32
EMBEDDING_CACHE_VERSION = 1
EMBEDDING_CACHE_FILE_NAME = "wiki_embedding_cache.json"
EMBEDDING_MODEL_HINTS = ("embedding", "embed", "bge", "jina", "e5")
MODEL_LIST_CACHE: dict[tuple[str, str], list[str]] = {}
LATIN_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)
CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")
NON_TEXT_RE = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff]+")
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "at",
    "do",
    "does",
    "for",
    "how",
    "i",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "where",
    "why",
    "with",
    "一下",
    "一个",
    "一些",
    "为什么",
    "什么",
    "这个",
    "去哪",
    "哪里",
    "如何",
    "怎么",
    "怎么办",
    "是不是",
    "是什么",
    "是谁",
    "有什么",
    "什么用",
    "有点",
    "现在",
    "看看",
    "知道",
    "告诉",
}


def _display_path(value: str) -> str:
    clean = str(value or "").strip()
    if not clean:
        return ""

    if project_config is not None:
        try:
            return project_config.compact_path(clean)
        except Exception:
            pass

    resolved = Path(clean).resolve()
    try:
        return resolved.relative_to(PROJECT_DIR).as_posix()
    except ValueError:
        return str(resolved)
QUERY_ALIASES = {
    "量子月": ("量子卫星", "量子月亮", "quantum moon"),
    "量子规则": ("量子三大法则", "quantum rules"),
    "第六位置": ("第六个位置", "六号地点", "北极祭坛", "量子月"),
    "第六个位置": ("第六位置", "六号地点", "北极祭坛", "量子月"),
    "六号地点": ("第六位置", "第六个位置", "北极祭坛", "量子月"),
    "诺麦": ("挪麦", "nomai"),
    "挪麦": ("诺麦", "nomai"),
    "陌生人": ("异星客", "stranger"),
    "陌生人号": ("异星客", "the stranger"),
    "异星客": ("陌生人", "stranger"),
    "太阳站": ("sun station",),
    "vessel": ("航船", "逃生舱", "黑棘星"),
    "航船": ("vessel", "逃生舱", "黑棘星"),
    "信号望远镜": ("signal scope", "signalscope", "旅行者", "乐器信号"),
    "旅行者": ("traveler", "signal scope", "信号望远镜", "乐器信号"),
    "鹿人": ("枭鹿", "owlelks", "strangers"),
    "枭鹿": ("鹿人", "owlelks", "strangers"),
    "梦境": ("梦世界", "dream"),
    "文物": ("遗物", "artifact", "提灯"),
    "遗物": ("文物", "artifact", "提灯"),
    "提灯": ("文物", "遗物", "artifact"),
    "幻灯片": ("reels", "reel", "投影", "烧片"),
    "投影屋": ("reels", "投影", "放映室"),
    "档案室": ("archives", "archive", "密室"),
    "密室": ("档案室", "archives", "archive"),
    "熄灯后": ("黑暗路径", "隐藏路线"),
    "死着入梦": ("死亡入梦", "死亡进入梦境"),
    "死亡入梦": ("死着入梦", "死亡进入梦境"),
    "放下文物": ("放下提灯", "离开文物", "观察模式"),
    "放下提灯": ("放下文物", "离开提灯", "观察模式"),
    "绿火": ("营火", "green fire"),
    "木筏": ("raft", "小船"),
    "守卫": ("鹿角守卫", "枭鹿", "owlelk"),
    "鹿角守卫": ("守卫", "枭鹿", "owlelk"),
    "警钟": ("alarm bell", "钟"),
    "星光海湾": ("starlit cove",),
    "河流低地": ("river lowlands",),
    "燃烬岛屿": ("cinder isles",),
    "隐秘峡谷": ("hidden gorge",),
    "无尽峡谷": ("endless canyon",),
    "林地区域": ("shrouded woodland", "森林区域"),
    "水库": ("reservoir",),
    "大坝": ("dam",),
    "霍恩费尔斯": ("hornfels",),
    "哈尔": ("hal",),
    "加布罗": ("gabbro",),
    "瑞拜克": ("riebeck",),
    "切特": ("chert",),
    "费尔德斯巴": ("feldspar", "费尔德斯帕"),
    "费尔德斯帕": ("feldspar", "费尔德斯巴"),
    "索拉纳姆": ("solanum",),
    "幽禁者": ("prisoner", "the prisoner"),
    "斯雷特": ("slate",),
    "安康鱼": ("anglerfish",),
    "宇宙之眼": ("eye of the universe", "眼坐标", "眼睛坐标"),
    "灰烬双星计划": ("ash twin project", "atp"),
}
STRICT_QUERY_ALIASES = {
    "量子月": ("量子卫星", "量子月亮", "quantum moon"),
    "量子规则": ("量子三大法则", "quantum rules"),
    "第六位置": ("第六个位置", "六号地点", "北极祭坛"),
    "第六个位置": ("第六位置", "六号地点", "北极祭坛"),
    "六号地点": ("第六位置", "第六个位置", "北极祭坛"),
    "诺麦": ("挪麦", "nomai"),
    "挪麦": ("诺麦", "nomai"),
    "陌生人": ("异星客", "stranger"),
    "陌生人号": ("异星客", "the stranger"),
    "异星客": ("陌生人", "stranger"),
    "太阳站": ("sun station",),
    "vessel": ("航船", "逃生舱"),
    "航船": ("vessel", "逃生舱"),
    "信号望远镜": ("signal scope", "signalscope"),
    "旅行者": ("traveler",),
    "鹿人": ("枭鹿", "owlelks", "strangers"),
    "枭鹿": ("鹿人", "owlelks", "strangers"),
    "梦境": ("梦世界", "dream"),
    "文物": ("遗物", "artifact", "提灯"),
    "遗物": ("文物", "artifact", "提灯"),
    "提灯": ("文物", "遗物", "artifact"),
    "幻灯片": ("reels", "reel", "投影", "烧片"),
    "投影屋": ("reels", "投影", "放映室"),
    "档案室": ("archives", "archive", "密室"),
    "密室": ("档案室", "archives", "archive"),
    "熄灯后": ("黑暗路径", "隐藏路线"),
    "死着入梦": ("死亡入梦", "死亡进入梦境"),
    "死亡入梦": ("死着入梦", "死亡进入梦境"),
    "放下文物": ("放下提灯", "离开文物", "观察模式"),
    "放下提灯": ("放下文物", "离开提灯", "观察模式"),
    "绿火": ("营火", "green fire"),
    "木筏": ("raft", "小船"),
    "守卫": ("鹿角守卫", "枭鹿", "owlelk"),
    "鹿角守卫": ("守卫", "枭鹿", "owlelk"),
    "警钟": ("alarm bell", "钟"),
    "星光海湾": ("starlit cove",),
    "河流低地": ("river lowlands",),
    "燃烬岛屿": ("cinder isles",),
    "隐秘峡谷": ("hidden gorge",),
    "无尽峡谷": ("endless canyon",),
    "林地区域": ("shrouded woodland", "森林区域"),
    "水库": ("reservoir",),
    "大坝": ("dam",),
    "霍恩费尔斯": ("hornfels",),
    "哈尔": ("hal",),
    "加布罗": ("gabbro",),
    "瑞拜克": ("riebeck",),
    "切特": ("chert",),
    "费尔德斯巴": ("feldspar", "费尔德斯柏"),
    "费尔德斯柏": ("feldspar", "费尔德斯巴"),
    "索拉纳姆": ("solanum",),
    "幽禁者": ("prisoner", "the prisoner"),
    "斯雷特": ("slate",),
    "安康鱼": ("anglerfish",),
    "宇宙之眼": ("eye of the universe", "眼坐标", "眼睛坐标"),
    "灰烬双星计划": ("ash twin project", "atp"),
}


@dataclass(slots=True)
class WikiEntry:
    key: str
    content_text: str
    display_content: str
    raw_haystack: str
    normalized_key: str
    normalized_text: str
    key_tokens: set[str]
    tokens: set[str]


@dataclass(slots=True)
class EmbeddingBackend:
    available: bool
    model: str
    base_url: str
    reason: str = ""


@dataclass(slots=True)
class RetrievalDecision:
    strategy: str
    reason: str
    query: str
    risk: str
    candidate_pool: int


def _normalize_text(text: str) -> str:
    cleaned = NON_TEXT_RE.sub(" ", str(text or "").lower())
    return " ".join(cleaned.split())


def _unique_in_order(values: Iterable[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for value in values:
        item = str(value or "").strip()
        if not item or item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


def _build_latin_tokens(text: str) -> list[str]:
    words = [word for word in LATIN_TOKEN_RE.findall(text.lower()) if word and word not in STOPWORDS]
    tokens = list(words)
    for size in (2, 3):
        for index in range(len(words) - size + 1):
            phrase = " ".join(words[index : index + size])
            if phrase and phrase not in STOPWORDS:
                tokens.append(phrase)
    return _unique_in_order(tokens)


def _build_cjk_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for segment in CJK_SEQ_RE.findall(text):
        if len(segment) >= 2 and segment not in STOPWORDS:
            tokens.append(segment)
        max_size = min(4, len(segment))
        for size in range(2, max_size + 1):
            for index in range(len(segment) - size + 1):
                token = segment[index : index + size]
                if token not in STOPWORDS:
                    tokens.append(token)
    return _unique_in_order(tokens)


def _tokenize(text: str) -> set[str]:
    normalized = _normalize_text(text)
    return set(_build_latin_tokens(normalized) + _build_cjk_tokens(normalized))


def _expand_query_text(text: str) -> str:
    query_text = str(text or "").strip()
    lowered = _normalize_text(query_text)
    expansions: list[str] = [query_text]
    for anchor, aliases in QUERY_ALIASES.items():
        if anchor in query_text or anchor in lowered:
            expansions.extend(aliases)
    return " ".join(_unique_in_order(expansions))


def _compact_query_text(text: str) -> str:
    normalized = _normalize_text(text)
    if not normalized:
        return ""

    prioritized: list[str] = []
    prioritized.extend(_build_query_anchor_phrases(text))
    for anchor, aliases in STRICT_QUERY_ALIASES.items():
        alias_bundle = (anchor, *aliases)
        if any(alias in normalized for alias in alias_bundle):
            prioritized.append(anchor)

    query_tokens = list(_tokenize(text))
    query_tokens.sort(key=lambda item: (-len(item.replace(" ", "")), item))
    for token in query_tokens:
        token_text = token.replace(" ", "")
        if len(token_text) < 2:
            continue
        if token in STOPWORDS:
            continue
        prioritized.append(token)

    compact = _unique_in_order(prioritized)
    return " ".join(compact[:8])


def _build_query_anchor_phrases(text: str, *, max_segments: int = 3, max_phrases: int = 6) -> list[str]:
    normalized = _normalize_text(text)
    if not normalized:
        return []

    segments = [
        segment
        for segment in normalized.split()
        if len(segment) >= 2 and CJK_SEQ_RE.fullmatch(segment) and segment not in STOPWORDS
    ]
    if len(segments) < 2:
        return []

    phrases: list[str] = []
    for start in range(len(segments)):
        max_window = min(max_segments, len(segments) - start)
        for size in range(max_window, 1, -1):
            phrase = "".join(segments[start : start + size])
            if len(phrase) >= 4:
                phrases.append(phrase)
    return _unique_in_order(phrases)[:max_phrases]


def _has_strict_alias_anchor(text: str) -> bool:
    normalized = _normalize_text(text)
    if not normalized:
        return False
    for anchor, aliases in STRICT_QUERY_ALIASES.items():
        if anchor in normalized:
            return True
        if any(alias in normalized for alias in aliases):
            return True
    return False


def plan_wiki_retrieval(query: str) -> RetrievalDecision:
    query_text = str(query or "").strip()
    normalized = _normalize_text(query_text)
    compact_query = _compact_query_text(query_text)
    expanded_query = _expand_query_text(compact_query or query_text)

    if not normalized:
        return RetrievalDecision(
            strategy="clarify_then_retrieve",
            reason="empty query",
            query="",
            risk="high",
            candidate_pool=0,
        )

    ambiguous_markers = (
        "还是",
        "区别",
        "对比",
        "到底",
        "哪个",
        "怎么选",
        "compare",
        "difference",
        "versus",
        "vs",
    )
    clarification_markers = (
        "这里",
        "这个",
        "那边",
        "这个地方",
        "我现在",
        "where am i",
    )
    is_ambiguous = any(marker in normalized for marker in ambiguous_markers)
    is_under_specified = len(normalized) <= 4 or any(marker in normalized for marker in clarification_markers)
    has_strict_anchor = _has_strict_alias_anchor(query_text)

    if is_under_specified and not has_strict_anchor:
        return RetrievalDecision(
            strategy="clarify_then_retrieve",
            reason="query is too underspecified for reliable wiki retrieval",
            query="",
            risk="high",
            candidate_pool=0,
        )

    if is_ambiguous or len(_tokenize(expanded_query)) >= 5:
        return RetrievalDecision(
            strategy="rag_retrieve_with_rerank",
            reason="query is ambiguous or terminology-heavy, so reranking should stabilize the result",
            query=expanded_query,
            risk="medium",
            candidate_pool=12,
        )

    return RetrievalDecision(
        strategy="rag_retrieve",
        reason="query maps to local wiki knowledge and can use a lighter retrieval path",
        query=expanded_query,
        risk="low",
        candidate_pool=8,
    )


def _display_content(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value)


def _excerpt(text: str, limit: int = 180) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + "..."


def _runtime_data_dir() -> Path:
    if project_config is not None:
        path = Path(project_config.get_runtime_data_dir(create=True))
        return path
    path = PROJECT_DIR / "runtime_data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _embedding_cache_file() -> Path:
    return _runtime_data_dir() / EMBEDDING_CACHE_FILE_NAME


def _load_embedding_settings() -> dict[str, str]:
    api_key = os.getenv("OW_AI_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
    base_url = os.getenv("OW_AI_BASE_URL") or ""
    explicit_embedding_model = os.getenv("OW_WIKI_EMBEDDING_MODEL") or os.getenv("OW_AI_EMBEDDING_MODEL") or ""

    if project_config is not None:
        try:
            settings = project_config.load_settings()
        except Exception:
            settings = {}
        ai_settings = settings.get("ai", {}) if isinstance(settings, dict) else {}
        api_key = str(ai_settings.get("api_key", "")).strip() or api_key
        base_url = str(ai_settings.get("base_url", "")).strip() or base_url
        explicit_embedding_model = str(ai_settings.get("embedding_model", "")).strip() or explicit_embedding_model

    return {
        "api_key": str(api_key).strip(),
        "base_url": str(base_url).strip(),
        "embedding_model": str(explicit_embedding_model).strip(),
    }


def _get_embedding_backend() -> EmbeddingBackend:
    settings = _load_embedding_settings()
    if OpenAI is None:
        return EmbeddingBackend(available=False, model=settings.get("embedding_model", "") or DEFAULT_EMBEDDING_MODEL, base_url=settings["base_url"], reason="openai package missing")
    if not settings["api_key"]:
        return EmbeddingBackend(available=False, model=settings.get("embedding_model", "") or DEFAULT_EMBEDDING_MODEL, base_url=settings["base_url"], reason="api key missing")
    resolved_model = settings.get("embedding_model", "").strip()
    if not resolved_model:
        resolved_model = _auto_detect_embedding_model(settings)
    if not resolved_model:
        return EmbeddingBackend(
            available=False,
            model=DEFAULT_EMBEDDING_MODEL,
            base_url=settings["base_url"],
            reason="no embedding model exposed by current provider",
        )
    return EmbeddingBackend(
        available=True,
        model=resolved_model,
        base_url=settings["base_url"],
        reason="",
    )


def _embedding_namespace(backend: EmbeddingBackend) -> str:
    base_url = backend.base_url or "default"
    return f"{base_url}|{backend.model}"


def _text_hash(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _load_embedding_cache() -> dict[str, Any]:
    cache_file = _embedding_cache_file()
    if not cache_file.exists():
        return {"version": EMBEDDING_CACHE_VERSION, "namespaces": {}}
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        return {"version": EMBEDDING_CACHE_VERSION, "namespaces": {}}
    if not isinstance(data, dict) or data.get("version") != EMBEDDING_CACHE_VERSION:
        return {"version": EMBEDDING_CACHE_VERSION, "namespaces": {}}
    data.setdefault("namespaces", {})
    return data


def _save_embedding_cache(cache: dict[str, Any]) -> None:
    cache_file = _embedding_cache_file()
    cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_cached_vector(cache: dict[str, Any], namespace: str, text: str) -> list[float] | None:
    hashed = _text_hash(text)
    namespace_cache = cache.setdefault("namespaces", {}).setdefault(namespace, {})
    item = namespace_cache.get(hashed)
    if not isinstance(item, dict):
        return None
    vector = item.get("vector")
    return vector if isinstance(vector, list) else None


def _set_cached_vector(cache: dict[str, Any], namespace: str, text: str, vector: list[float]) -> None:
    hashed = _text_hash(text)
    namespace_cache = cache.setdefault("namespaces", {}).setdefault(namespace, {})
    namespace_cache[hashed] = {
        "text_preview": _excerpt(text, limit=80),
        "vector": [float(value) for value in vector],
    }


def _create_openai_client(backend: EmbeddingBackend) -> Any:
    if not backend.available or OpenAI is None:
        return None
    settings = _load_embedding_settings()
    kwargs: dict[str, Any] = {"api_key": settings["api_key"]}
    if backend.base_url:
        kwargs["base_url"] = backend.base_url
    return OpenAI(**kwargs)


def _list_provider_models(settings: dict[str, str]) -> list[str]:
    if OpenAI is None or not settings.get("api_key"):
        return []
    cache_key = (str(settings.get("base_url", "")).strip(), str(settings.get("api_key", "")).strip()[:24])
    if cache_key in MODEL_LIST_CACHE:
        return MODEL_LIST_CACHE[cache_key]
    kwargs: dict[str, Any] = {"api_key": settings["api_key"]}
    if settings.get("base_url"):
        kwargs["base_url"] = settings["base_url"]
    try:
        client = OpenAI(**kwargs)
        models = client.models.list()
    except Exception:
        return []
    ids: list[str] = []
    for item in getattr(models, "data", []):
        model_id = str(getattr(item, "id", "")).strip()
        if model_id:
            ids.append(model_id)
    MODEL_LIST_CACHE[cache_key] = ids
    return ids


def _auto_detect_embedding_model(settings: dict[str, str]) -> str:
    available_models = _list_provider_models(settings)
    for model_id in available_models:
        lowered = model_id.lower()
        if any(hint in lowered for hint in EMBEDDING_MODEL_HINTS):
            return model_id
    return ""


def _embed_texts(texts: list[str], backend: EmbeddingBackend) -> tuple[dict[str, list[float]], str]:
    if not backend.available:
        return {}, backend.reason or "embedding backend unavailable"

    unique_texts = _unique_in_order(texts)
    if not unique_texts:
        return {}, ""

    namespace = _embedding_namespace(backend)
    cache = _load_embedding_cache()
    vectors: dict[str, list[float]] = {}
    pending: list[str] = []
    for text in unique_texts:
        cached = _get_cached_vector(cache, namespace, text)
        if cached is not None:
            vectors[text] = cached
        else:
            pending.append(text)

    if not pending:
        return vectors, ""

    try:
        client = _create_openai_client(backend)
        if client is None:
            return vectors, "failed to initialize embedding client"
        for start in range(0, len(pending), EMBEDDING_BATCH_SIZE):
            batch = pending[start : start + EMBEDDING_BATCH_SIZE]
            response = client.embeddings.create(model=backend.model, input=batch)
            for source_text, item in zip(batch, response.data):
                vector = [float(value) for value in item.embedding]
                vectors[source_text] = vector
                _set_cached_vector(cache, namespace, source_text, vector)
        _save_embedding_cache(cache)
        return vectors, ""
    except Exception as error:
        return vectors, f"{type(error).__name__}: {error}"


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def _candidate_wiki_paths(adapter_dir: str = "", preferred_paths: Iterable[str] | None = None) -> list[Path]:
    candidates: list[Path] = []
    for raw_path in preferred_paths or ():
        if not raw_path:
            continue
        candidates.append(Path(raw_path))

    base_dir = Path(adapter_dir).resolve() if adapter_dir else Path(__file__).resolve().parent.parent
    current_dir = Path(__file__).resolve().parent
    candidates.extend(
        [
            base_dir / "data" / WIKI_FILE_NAME,
            base_dir / WIKI_FILE_NAME,
            base_dir / "skills" / WIKI_FILE_NAME,
            current_dir / WIKI_FILE_NAME,
        ]
    )

    unique_paths: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique_paths.append(resolved)
    return unique_paths


def load_local_wiki(adapter_dir: str = "", preferred_paths: Iterable[str] | None = None) -> tuple[dict[str, Any], str]:
    for path in _candidate_wiki_paths(adapter_dir=adapter_dir, preferred_paths=preferred_paths):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            return data, str(path)
    return {}, ""


def build_wiki_entries(wiki_data: dict[str, Any]) -> list[WikiEntry]:
    entries: list[WikiEntry] = []
    for key, value in wiki_data.items():
        key_text = str(key).strip()
        if not key_text or (key_text.startswith("_") and key_text.endswith("_")):
            continue
        display_content = _display_content(value)
        raw_haystack = f"{key_text} {display_content}".lower()
        normalized_key = _normalize_text(key_text)
        normalized_text = _normalize_text(f"{key_text} {display_content}")
        key_tokens = _tokenize(key_text)
        tokens = _tokenize(f"{key_text} {display_content}")
        entries.append(
            WikiEntry(
                key=key_text,
                content_text=str(display_content),
                display_content=display_content,
                raw_haystack=raw_haystack,
                normalized_key=normalized_key,
                normalized_text=normalized_text,
                key_tokens=key_tokens,
                tokens=tokens,
            )
        )
    return entries


def _build_idf(entries: list[WikiEntry]) -> dict[str, float]:
    doc_count = max(len(entries), 1)
    frequencies: dict[str, int] = {}
    for entry in entries:
        for token in entry.tokens:
            frequencies[token] = frequencies.get(token, 0) + 1
    return {
        token: 1.0 + math.log((doc_count + 1.0) / (count + 1.0))
        for token, count in frequencies.items()
    }


def _format_hit_block(hit: dict[str, Any], *, include_content: bool) -> str:
    lines = [
        f"== {hit['key']} ==",
        f"score: {hit['score']:.2f}",
    ]
    matched_terms = hit.get("matched_terms", [])
    if matched_terms:
        lines.append("matched_terms: " + ", ".join(matched_terms))
    excerpt = str(hit.get("excerpt", "")).strip()
    if excerpt:
        lines.append("excerpt: " + excerpt)
    if include_content:
        lines.append("content:")
        lines.append(str(hit.get("display_content", "")))
    return "\n".join(lines)


def keyword_search_entries(entries: list[WikiEntry], query: str, *, top_k: int) -> list[dict[str, Any]]:
    query_terms = [part for part in str(query or "").lower().split() if part]
    hits: list[dict[str, Any]] = []
    if not query_terms:
        return hits

    for entry in entries:
        matched_terms = [term for term in query_terms if term in entry.raw_haystack]
        if not matched_terms:
            continue
        hits.append(
            {
                "key": entry.key,
                "score": float(len(matched_terms)),
                "matched_terms": matched_terms[:6],
                "excerpt": _excerpt(entry.content_text),
                "display_content": entry.display_content,
            }
        )

    hits.sort(key=lambda item: (-item["score"], item["key"]))
    return hits[:top_k]


def rag_search_entries(entries: list[WikiEntry], query: str, *, top_k: int) -> list[dict[str, Any]]:
    decision = plan_wiki_retrieval(query)
    query_text = decision.query or str(query or "").strip()
    original_query = str(query or "").strip()
    if not query_text:
        return []

    normalized_query = _normalize_text(query_text)
    original_normalized_query = _normalize_text(original_query)
    expanded_query_text = _expand_query_text(query_text)
    query_tokens = _tokenize(expanded_query_text)
    if not query_tokens:
        return []

    idf = _build_idf(entries)
    candidate_hits: list[dict[str, Any]] = []
    for entry in entries:
        overlap = entry.tokens & query_tokens
        if not overlap:
            continue

        recall_score = 0.0
        weighted_terms: list[tuple[float, str]] = []
        for token in overlap:
            weight = idf.get(token, 1.0)
            if token in entry.key_tokens:
                weight *= 1.7
            recall_score += weight
            weighted_terms.append((weight, token))

        if normalized_query and normalized_query in entry.normalized_key:
            recall_score += 4.0
        elif normalized_query and normalized_query in entry.normalized_text:
            recall_score += 2.0

        for token in query_tokens:
            if len(token.replace(" ", "")) < 3:
                continue
            if token in entry.normalized_key:
                recall_score += 1.5
            elif token in entry.normalized_text:
                recall_score += 0.5

        weighted_terms.sort(key=lambda item: (-item[0], -len(item[1]), item[1]))
        candidate_hits.append(
            {
                "key": entry.key,
                "score": recall_score,
                "matched_terms": [token for _, token in weighted_terms[:6]],
                "excerpt": _excerpt(entry.content_text),
                "display_content": entry.display_content,
                "_entry": entry,
                "_recall_score": recall_score,
            }
        )

    candidate_hits.sort(key=lambda item: (-item["score"], item["key"]))
    candidate_pool = max(top_k, decision.candidate_pool)
    rerank_candidates = candidate_hits[:candidate_pool]

    reranked_hits: list[dict[str, Any]] = []
    original_tokens = _tokenize(original_query or query_text)
    anchor_phrases = _build_query_anchor_phrases(original_query or query_text)
    for hit in rerank_candidates:
        entry = hit["_entry"]
        overlap = entry.tokens & original_tokens
        phrase_score = 0.0
        direct_key_score = 0.0
        intent_bonus = 0.0
        specificity_penalty = 0.0

        if original_normalized_query and original_normalized_query in entry.normalized_key:
            direct_key_score += 5.0
        elif original_normalized_query and original_normalized_query in entry.normalized_text:
            direct_key_score += 2.5

        for token in original_tokens:
            token_text = token.replace(" ", "")
            if len(token_text) < 2:
                continue
            if token in entry.key_tokens:
                direct_key_score += 1.8
            elif token in entry.tokens:
                direct_key_score += 0.8

        for index, phrase in enumerate(anchor_phrases):
            rank_weight = max(1.0, 3.5 - index * 0.5)
            if phrase in entry.normalized_key:
                direct_key_score += rank_weight * 3.0
            elif phrase in entry.normalized_text:
                direct_key_score += rank_weight * 1.2

        if any(marker in original_normalized_query for marker in ("是谁", "什么人", "who is")):
            if any(marker in entry.normalized_key for marker in ("人物", "角色", "identity")):
                intent_bonus += 1.2
        if any(marker in original_normalized_query for marker in ("怎么", "如何", "what do i do", "how")):
            if any(marker in entry.normalized_text for marker in ("机制", "路线", "进入", "用法", "路", "怎么")):
                intent_bonus += 1.0
        if any(marker in original_normalized_query for marker in ("是什么", "什么意思", "what is")):
            if any(marker in entry.normalized_text for marker in ("核心", "解释", "设定", "meaning", "是什么")):
                intent_bonus += 1.0
        if any(marker in original_normalized_query for marker in ("怎么去", "如何去", "where to go", "how to get")):
            if any(marker in entry.normalized_key for marker in ("第六位置", "第六个位置", "六号地点", "北极祭坛")):
                if not any(marker in original_normalized_query for marker in ("第六位置", "第六个位置", "六号地点", "北极祭坛")):
                    specificity_penalty += 2.5

        if overlap:
            phrase_score += min(len(overlap), 6) * 0.4

        final_score = float(hit["_recall_score"]) * 0.45 + direct_key_score + phrase_score + intent_bonus - specificity_penalty
        reranked_hits.append(
            {
                "key": hit["key"],
                "score": final_score,
                "matched_terms": hit["matched_terms"],
                "excerpt": hit["excerpt"],
                "display_content": hit["display_content"],
            }
        )

    reranked_hits.sort(key=lambda item: (-item["score"], item["key"]))
    return reranked_hits[:top_k]


def _normalize_hit_scores(hits: list[dict[str, Any]]) -> dict[str, float]:
    if not hits:
        return {}
    scores = [float(hit.get("score", 0.0) or 0.0) for hit in hits]
    min_score = min(scores)
    max_score = max(scores)
    if math.isclose(max_score, min_score):
        return {str(hit.get("key", "")).strip(): 1.0 for hit in hits}
    return {
        str(hit.get("key", "")).strip(): (float(hit.get("score", 0.0) or 0.0) - min_score) / (max_score - min_score)
        for hit in hits
    }


def embedding_search_entries(
    entries: list[WikiEntry],
    query: str,
    *,
    top_k: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    backend = _get_embedding_backend()
    meta = {
        "available": backend.available,
        "model": backend.model,
        "base_url": backend.base_url,
        "error": "",
    }
    if not backend.available:
        meta["error"] = backend.reason
        return [], meta

    query_text = str(query or "").strip()
    if not query_text:
        meta["error"] = "empty query"
        return [], meta

    expanded_query_text = _expand_query_text(query_text)
    entry_texts = [f"{entry.key}\n{entry.content_text}" for entry in entries]
    vectors, error = _embed_texts(entry_texts + [expanded_query_text], backend)
    if error:
        meta["error"] = error
    query_vector = vectors.get(expanded_query_text)
    if query_vector is None:
        meta["available"] = False
        if not meta["error"]:
            meta["error"] = "query embedding missing"
        return [], meta

    hits: list[dict[str, Any]] = []
    for entry, entry_text in zip(entries, entry_texts):
        entry_vector = vectors.get(entry_text)
        if entry_vector is None:
            continue
        score = _cosine_similarity(query_vector, entry_vector)
        if score <= 0.0:
            continue
        hits.append(
            {
                "key": entry.key,
                "score": score,
                "matched_terms": [f"embedding:{backend.model}"],
                "excerpt": _excerpt(entry.content_text),
                "display_content": entry.display_content,
            }
        )

    hits.sort(key=lambda item: (-item["score"], item["key"]))
    if meta.get("error") and not hits:
        meta["available"] = False
    return hits[:top_k], meta


def hybrid_search_entries(
    entries: list[WikiEntry],
    query: str,
    *,
    top_k: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rag_hits = rag_search_entries(entries, query, top_k=max(len(entries), top_k))
    embedding_hits, embedding_meta = embedding_search_entries(entries, query, top_k=max(len(entries), top_k))
    if not embedding_meta.get("available"):
        return [], {
            "available": False,
            "model": embedding_meta.get("model", ""),
            "base_url": embedding_meta.get("base_url", ""),
            "error": embedding_meta.get("error", "embedding backend unavailable"),
        }

    rag_scores = _normalize_hit_scores(rag_hits)
    embedding_scores = _normalize_hit_scores(embedding_hits)
    all_keys = set(rag_scores) | set(embedding_scores)
    entry_by_key = {entry.key: entry for entry in entries}
    ranked: list[dict[str, Any]] = []
    for key in all_keys:
        entry = entry_by_key.get(key)
        if entry is None:
            continue
        lexical_score = rag_scores.get(key, 0.0)
        dense_score = embedding_scores.get(key, 0.0)
        hybrid_score = lexical_score * 0.55 + dense_score * 0.45
        if hybrid_score <= 0.0:
            continue
        ranked.append(
            {
                "key": key,
                "score": hybrid_score,
                "matched_terms": [
                    f"lexical={lexical_score:.3f}",
                    f"embedding={dense_score:.3f}",
                ],
                "excerpt": _excerpt(entry.content_text),
                "display_content": entry.display_content,
            }
        )

    ranked.sort(key=lambda item: (-item["score"], item["key"]))
    return ranked[:top_k], {
        "available": True,
        "model": embedding_meta.get("model", ""),
        "base_url": embedding_meta.get("base_url", ""),
        "error": embedding_meta.get("error", ""),
    }


def search_local_wiki(
    query: str,
    *,
    mode: str = "rag",
    top_k: int = DEFAULT_TOP_K,
    adapter_dir: str = "",
    preferred_paths: Iterable[str] | None = None,
) -> dict[str, Any]:
    safe_mode = str(mode or "rag").strip().lower()
    if safe_mode not in {"rag", "keyword", "embedding", "hybrid", "compare"}:
        safe_mode = "rag"

    safe_top_k = max(1, min(int(top_k or DEFAULT_TOP_K), MAX_TOP_K))
    wiki_data, wiki_path = load_local_wiki(adapter_dir=adapter_dir, preferred_paths=preferred_paths)
    report: dict[str, Any] = {
        "query": str(query or "").strip(),
        "mode": safe_mode,
        "top_k": safe_top_k,
        "wiki_path": _display_path(wiki_path),
        "entry_count": 0,
        "retriever": "entry_hybrid_lexical_rag_v3",
        "decision": {
            "strategy": "direct_answer",
            "reason": "",
            "query": str(query or "").strip(),
            "risk": "low",
            "candidate_pool": 0,
        },
        "keyword_hits": [],
        "rag_hits": [],
        "embedding_hits": [],
        "hybrid_hits": [],
        "embedding_meta": {
            "available": False,
            "model": DEFAULT_EMBEDDING_MODEL,
            "base_url": "",
            "error": "",
        },
        "hybrid_meta": {
            "available": False,
            "model": DEFAULT_EMBEDDING_MODEL,
            "base_url": "",
            "error": "",
        },
    }
    if not wiki_data:
        return report

    entries = build_wiki_entries(wiki_data)
    report["entry_count"] = len(entries)
    decision = plan_wiki_retrieval(query)
    report["decision"] = {
        "strategy": decision.strategy,
        "reason": decision.reason,
        "query": decision.query,
        "risk": decision.risk,
        "candidate_pool": decision.candidate_pool,
    }
    if safe_mode in {"keyword", "compare"}:
        report["keyword_hits"] = keyword_search_entries(entries, query, top_k=safe_top_k)
    if safe_mode in {"rag", "compare"}:
        report["rag_hits"] = rag_search_entries(entries, query, top_k=safe_top_k)
    if safe_mode in {"embedding", "compare"}:
        embedding_hits, embedding_meta = embedding_search_entries(entries, query, top_k=safe_top_k)
        report["embedding_hits"] = embedding_hits
        report["embedding_meta"] = embedding_meta
    if safe_mode in {"hybrid", "compare"}:
        hybrid_hits, hybrid_meta = hybrid_search_entries(entries, query, top_k=safe_top_k)
        report["hybrid_hits"] = hybrid_hits
        report["hybrid_meta"] = hybrid_meta
    return report


def format_search_report(report: dict[str, Any]) -> str:
    query = str(report.get("query", "")).strip()
    mode = str(report.get("mode", "rag")).strip() or "rag"
    wiki_path = str(report.get("wiki_path", "")).strip()
    entry_count = int(report.get("entry_count", 0) or 0)
    top_k = int(report.get("top_k", DEFAULT_TOP_K) or DEFAULT_TOP_K)
    retriever = str(report.get("retriever", "entry_hybrid_lexical_rag_v2")).strip()

    if not wiki_path:
        return "No local Outer Wilds wiki file was found."
    if not query:
        return "Keyword is empty."

    lines = [
        "Local wiki retrieval:",
        f"- mode={mode} | query={query} | top_k={top_k} | entries={entry_count}",
        f"- retriever={retriever} | wiki_path={wiki_path}",
    ]
    decision = report.get("decision", {})
    if isinstance(decision, dict) and decision:
        lines.append(
            "- decision="
            f"strategy:{decision.get('strategy', '')} | "
            f"risk:{decision.get('risk', '')} | "
            f"query:{decision.get('query', '')}"
        )

    if mode == "compare":
        keyword_hits = report.get("keyword_hits", [])
        rag_hits = report.get("rag_hits", [])
        embedding_hits = report.get("embedding_hits", [])
        embedding_meta = report.get("embedding_meta", {})
        hybrid_hits = report.get("hybrid_hits", [])
        hybrid_meta = report.get("hybrid_meta", {})
        lines.append("[keyword baseline]")
        if keyword_hits:
            for hit in keyword_hits:
                lines.append(_format_hit_block(hit, include_content=False))
        else:
            lines.append("No keyword baseline match.")

        lines.append("[rag retrieval]")
        if rag_hits:
            for hit in rag_hits:
                lines.append(_format_hit_block(hit, include_content=True))
        else:
            lines.append("No RAG retrieval match.")

        lines.append("[embedding retrieval]")
        lines.append(
            "embedding_status: "
            + ("available" if embedding_meta.get("available") else "unavailable")
            + (f" | model={embedding_meta.get('model', '')}" if embedding_meta.get("model") else "")
            + (f" | error={embedding_meta.get('error', '')}" if embedding_meta.get("error") else "")
        )
        if embedding_hits:
            for hit in embedding_hits:
                lines.append(_format_hit_block(hit, include_content=True))
        else:
            lines.append("No embedding retrieval match.")

        lines.append("[hybrid retrieval]")
        lines.append(
            "hybrid_status: "
            + ("available" if hybrid_meta.get("available") else "unavailable")
            + (f" | model={hybrid_meta.get('model', '')}" if hybrid_meta.get("model") else "")
            + (f" | error={hybrid_meta.get('error', '')}" if hybrid_meta.get("error") else "")
        )
        if hybrid_hits:
            for hit in hybrid_hits:
                lines.append(_format_hit_block(hit, include_content=True))
        else:
            lines.append("No hybrid retrieval match.")
        return "\n\n".join(lines)

    if mode == "embedding":
        embedding_meta = report.get("embedding_meta", {})
        hits = report.get("embedding_hits", [])
        if not embedding_meta.get("available"):
            error = str(embedding_meta.get("error", "")).strip()
            return "Embedding retrieval unavailable." + (f" {error}" if error else "")
    elif mode == "hybrid":
        hybrid_meta = report.get("hybrid_meta", {})
        hits = report.get("hybrid_hits", [])
        if not hybrid_meta.get("available"):
            error = str(hybrid_meta.get("error", "")).strip()
            return "Hybrid retrieval unavailable." + (f" {error}" if error else "")
    else:
        hits = report.get("rag_hits" if mode == "rag" else "keyword_hits", [])
    if not hits:
        return f"No wiki entry matched: {query}"

    for hit in hits:
        lines.append(_format_hit_block(hit, include_content=True))
    return "\n\n".join(lines)
