from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class RequestPoint:
    index: int
    label: str
    timestamp: str
    request_id: str
    response_path: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    token_source: str
    total_ms: float
    first_model_ms: float
    tool_total_ms: float
    second_model_ms: float
    output_tokens_per_sec: float


def _safe_int(value: Any, default: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0x20000 <= code <= 0x2A6DF
        or 0x2A700 <= code <= 0x2B73F
        or 0x2B740 <= code <= 0x2B81F
        or 0x2B820 <= code <= 0x2CEAF
        or 0xF900 <= code <= 0xFAFF
    )


def _estimate_tokens_from_text(text: str) -> int:
    clean = str(text or "")
    if not clean:
        return 0

    cjk_chars = 0
    latin_chars = 0
    digit_chars = 0
    whitespace_chars = 0
    other_chars = 0
    for char in clean:
        if char.isspace():
            whitespace_chars += 1
        elif _is_cjk(char):
            cjk_chars += 1
        elif char.isascii() and char.isalpha():
            latin_chars += 1
        elif char.isdigit():
            digit_chars += 1
        else:
            other_chars += 1

    estimate = (
        cjk_chars * 1.12
        + latin_chars / 3.7
        + digit_chars / 2.8
        + other_chars * 0.35
        + whitespace_chars * 0.08
    )
    return max(1, int(round(estimate)))


def _estimate_tokens_from_chars(char_count: int) -> int:
    clean = max(0, int(char_count or 0))
    if clean <= 0:
        return 0
    return max(1, int(round(clean / 3.0)))


def _scaled_token_estimate(preview_text: str, full_char_count: int = 0) -> int:
    preview = str(preview_text or "")
    preview_chars = len(preview)
    if preview_chars <= 0:
        return _estimate_tokens_from_chars(full_char_count)

    preview_tokens = _estimate_tokens_from_text(preview)
    if full_char_count > preview_chars > 0:
        scaled = preview_tokens * (full_char_count / preview_chars)
        return max(preview_tokens, int(round(scaled)))
    return preview_tokens


def _legacy_token_estimate(entry: dict[str, Any]) -> tuple[int, int, int, str]:
    payload_meta = entry.get("payload_meta") if isinstance(entry.get("payload_meta"), dict) else {}
    payload_preview = (
        entry.get("exact_payload_sent_to_ai")
        if isinstance(entry.get("exact_payload_sent_to_ai"), dict)
        else {}
    )
    preview_messages = payload_preview.get("messages") if isinstance(payload_preview.get("messages"), list) else []

    prompt_preview_parts: list[str] = []
    user_preview_chars = 0
    user_full_chars = _safe_int(payload_meta.get("user_chars"), 0)
    for message in preview_messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "") or "").strip()
        content = str(message.get("content", "") or "")
        if not content:
            continue
        prompt_preview_parts.append(content)
        if role == "user":
            user_preview_chars += len(content)

    prompt_preview_text = "\n".join(prompt_preview_parts)
    prompt_tokens = _estimate_tokens_from_text(prompt_preview_text)
    if user_full_chars > user_preview_chars:
        prompt_tokens += _estimate_tokens_from_chars(user_full_chars - user_preview_chars)

    assistant_reply = str(entry.get("assistant_reply", "") or "")
    assistant_reply_chars = _safe_int(entry.get("assistant_reply_chars"), 0)
    completion_tokens = _scaled_token_estimate(assistant_reply, assistant_reply_chars)

    source = "estimated"
    if bool(payload_meta.get("image_attached")):
        source = "estimated_text_only"
    total_tokens = max(0, prompt_tokens + completion_tokens)
    return prompt_tokens, completion_tokens, total_tokens, source


def _extract_token_metrics(entry: dict[str, Any]) -> tuple[int, int, int, str]:
    metrics = entry.get("runtime_metrics") if isinstance(entry.get("runtime_metrics"), dict) else {}

    prompt_tokens = _safe_int(metrics.get("prompt_tokens"), -1)
    completion_tokens = _safe_int(metrics.get("completion_tokens"), -1)
    total_tokens = _safe_int(metrics.get("total_tokens"), -1)
    token_source = str(metrics.get("usage_source", "") or "").strip()

    if prompt_tokens >= 0 or completion_tokens >= 0 or total_tokens >= 0:
        prompt_tokens = max(0, prompt_tokens)
        completion_tokens = max(0, completion_tokens)
        if total_tokens < 0:
            total_tokens = prompt_tokens + completion_tokens
        return prompt_tokens, completion_tokens, total_tokens, token_source or "api"

    first_prompt = _safe_int(metrics.get("first_prompt_tokens"), -1)
    second_prompt = _safe_int(metrics.get("second_prompt_tokens"), -1)
    first_completion = _safe_int(metrics.get("first_completion_tokens"), -1)
    second_completion = _safe_int(metrics.get("second_completion_tokens"), -1)
    first_total = _safe_int(metrics.get("first_total_tokens"), -1)
    second_total = _safe_int(metrics.get("second_total_tokens"), -1)
    if any(value >= 0 for value in (first_prompt, second_prompt, first_completion, second_completion, first_total, second_total)):
        prompt_tokens = max(0, first_prompt) + max(0, second_prompt)
        completion_tokens = max(0, first_completion) + max(0, second_completion)
        total_tokens = max(0, first_total) + max(0, second_total)
        if total_tokens <= 0:
            total_tokens = prompt_tokens + completion_tokens
        source_parts = []
        for key in ("first_usage_source", "second_usage_source"):
            source = str(metrics.get(key, "") or "").strip()
            if source and source not in source_parts:
                source_parts.append(source)
        return prompt_tokens, completion_tokens, total_tokens, " + ".join(source_parts) or "api"

    return _legacy_token_estimate(entry)


def load_request_log_entries(path: str | Path) -> list[dict[str, Any]]:
    log_path = Path(path).resolve()
    if not log_path.exists() or log_path.stat().st_size <= 5:
        return []
    payload = json.loads(log_path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, list) else []


def build_request_points(entries: list[dict[str, Any]], tail: int = 12) -> list[RequestPoint]:
    rows = list(entries or [])[-max(1, int(tail or 1)) :]
    points: list[RequestPoint] = []
    for index, entry in enumerate(rows, 1):
        metrics = entry.get("runtime_metrics") if isinstance(entry.get("runtime_metrics"), dict) else {}
        timestamp = str(entry.get("timestamp", "") or "")
        time_label = timestamp[11:16] if len(timestamp) >= 16 else f"#{index:02d}"
        prompt_tokens, completion_tokens, total_tokens, token_source = _extract_token_metrics(entry)
        total_ms = _safe_float(metrics.get("total_ms"), 0.0)
        first_model_ms = _safe_float(metrics.get("first_model_ms"), 0.0)
        tool_total_ms = _safe_float(metrics.get("tool_total_ms"), 0.0)
        second_model_ms = _safe_float(metrics.get("second_model_ms"), 0.0)
        model_ms = first_model_ms + second_model_ms
        output_tps = round(completion_tokens / max(model_ms / 1000.0, 0.001), 2) if completion_tokens else 0.0
        points.append(
            RequestPoint(
                index=index,
                label=time_label,
                timestamp=timestamp,
                request_id=str(entry.get("request_id", "") or ""),
                response_path=str(metrics.get("response_path", entry.get("request_path", "")) or ""),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                token_source=token_source or "unknown",
                total_ms=round(total_ms, 1),
                first_model_ms=round(first_model_ms, 1),
                tool_total_ms=round(tool_total_ms, 1),
                second_model_ms=round(second_model_ms, 1),
                output_tokens_per_sec=output_tps,
            )
        )
    return points


def build_request_metrics_summary(points: list[RequestPoint]) -> dict[str, Any]:
    response_breakdown = Counter(point.response_path or "unknown" for point in points)
    token_source_breakdown = Counter(point.token_source for point in points)
    latest = points[-1] if points else None
    avg_total_ms = round(sum(point.total_ms for point in points) / len(points), 1) if points else 0.0
    avg_total_tokens = round(sum(point.total_tokens for point in points) / len(points), 1) if points else 0.0
    return {
        "tail_count": len(points),
        "avg_total_ms": avg_total_ms,
        "avg_total_tokens": avg_total_tokens,
        "token_source_breakdown": dict(token_source_breakdown),
        "response_path_breakdown": dict(response_breakdown),
        "latest": (
            {
                "request_id": latest.request_id,
                "timestamp": latest.timestamp,
                "response_path": latest.response_path,
                "total_tokens": latest.total_tokens,
                "total_ms": latest.total_ms,
                "token_source": latest.token_source,
            }
            if latest
            else {}
        ),
    }


__all__ = [
    "RequestPoint",
    "build_request_metrics_summary",
    "build_request_points",
    "load_request_log_entries",
]
