from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any


_INLINE_WS_RE = re.compile(r"\s+")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)
_CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+")


def clean_inline_text(text: Any) -> str:
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\u3000", " ").replace("\u00a0", " ")
    normalized = normalized.replace("\n", " ")
    return _INLINE_WS_RE.sub(" ", normalized).strip()


def clip_text(text: Any, width: int = 200) -> str:
    clean = clean_inline_text(text)
    if width <= 0 or len(clean) <= width:
        return clean
    return clean[: max(width - 3, 0)].rstrip() + "..."


def _tokenize(text: str) -> list[str]:
    clean = clean_inline_text(text).lower()
    if not clean:
        return []

    tokens: list[str] = []
    tokens.extend(match.group(0) for match in _ASCII_TOKEN_RE.finditer(clean))
    for match in _CJK_TOKEN_RE.finditer(clean):
        chunk = match.group(0)
        tokens.append(chunk)
        tokens.extend(list(chunk))
    return [token for token in tokens if token]


def _weighted_overlap(query_tokens: list[str], field_tokens: list[str]) -> float:
    if not query_tokens or not field_tokens:
        return 0.0

    query_counter = Counter(query_tokens)
    field_counter = Counter(field_tokens)
    shared = 0.0
    total = 0.0
    for token, count in query_counter.items():
        weight = 1.6 if len(token) >= 4 else 1.0
        total += count * weight
        shared += min(count, field_counter.get(token, 0)) * weight
    return shared / total if total > 0 else 0.0


def _score_record(query: str, title: str, body: str) -> tuple[float, float]:
    clean_query = clean_inline_text(query).lower()
    clean_title = clean_inline_text(title).lower()
    clean_body = clean_inline_text(body).lower()

    phrase_bonus = 0.0
    if clean_query and clean_query in clean_title:
        phrase_bonus += 3.0
    if clean_query and clean_query in clean_body:
        phrase_bonus += 1.5

    query_tokens = _tokenize(clean_query)
    title_tokens = _tokenize(clean_title)
    body_tokens = _tokenize(clean_body)
    title_overlap = _weighted_overlap(query_tokens, title_tokens)
    body_overlap = _weighted_overlap(query_tokens, body_tokens)

    recall_score = phrase_bonus + (title_overlap * 5.0) + (body_overlap * 3.0)
    rerank_score = phrase_bonus + (title_overlap * 6.5) + (body_overlap * 4.0)
    rerank_score += min(math.log(max(len(clean_body), 1) + 1, 10), 0.6)
    return recall_score, rerank_score


def run_rag_pipeline(
    records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    query: str,
    *,
    top_k: int = 3,
    recall_k: int = 8,
    title_key: str = "title",
    body_key: str = "body",
) -> dict[str, Any]:
    clean_query = clean_inline_text(query)
    safe_top_k = max(int(top_k or 0), 1)
    safe_recall_k = max(int(recall_k or 0), safe_top_k)
    ranked_candidates: list[dict[str, Any]] = []

    for record in list(records or []):
        if not isinstance(record, dict):
            continue
        title = clean_inline_text(record.get(title_key, ""))
        body = clean_inline_text(record.get(body_key, ""))
        if not title and not body:
            continue
        recall_score, rerank_score = _score_record(clean_query, title, body)
        if recall_score <= 0 and rerank_score <= 0:
            continue
        ranked_candidates.append(
            {
                "record": record,
                "title": title,
                "body": body,
                "recall_score": round(recall_score, 4),
                "rerank_score": round(rerank_score, 4),
            }
        )

    ranked_candidates.sort(key=lambda item: (item["recall_score"], item["rerank_score"]), reverse=True)
    recall_pool = ranked_candidates[:safe_recall_k]
    final_ranked = sorted(recall_pool, key=lambda item: (item["rerank_score"], item["recall_score"]), reverse=True)[:safe_top_k]
    return {
        "query": clean_query,
        "recall_candidates": len(ranked_candidates),
        "recall_pool_size": len(recall_pool),
        "ranked": final_ranked,
        "recall_pool": recall_pool,
    }
