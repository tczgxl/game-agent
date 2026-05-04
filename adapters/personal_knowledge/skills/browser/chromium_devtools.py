from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import urlparse

import requests
import websockets

import project_config


IGNORED_URL_PREFIXES = (
    "devtools://",
    "chrome://",
    "edge://",
    "about:",
    "chrome-extension://",
    "edge-extension://",
)
DEFAULT_DEVTOOLS_HOST = "127.0.0.1"
DEFAULT_DEVTOOLS_PORTS = (9222, 9223)
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,12}|[A-Za-z0-9._-]{3,32}")
VIDEO_HINT_RE = re.compile(r"(video|watch|shorts|bilibili|youtube|youtu\.be|douyin|v\.qq)", re.IGNORECASE)
SNAPSHOT_SCRIPT = r"""
(() => {
  const html = document.documentElement ? (document.documentElement.outerHTML || "") : "";
  const text = document.body ? (document.body.innerText || "") : "";
  const descriptionNode = document.querySelector('meta[name="description"], meta[property="og:description"]');
  const canonicalNode = document.querySelector('link[rel="canonical"]');
  const headings = Array.from(document.querySelectorAll("h1,h2,h3"))
    .map((node) => (node.innerText || "").trim())
    .filter(Boolean)
    .slice(0, 8);
  return {
    url: location.href || "",
    title: document.title || "",
    description: descriptionNode ? (descriptionNode.content || "") : "",
    content_type: document.contentType || "text/html",
    canonical_url: canonicalNode ? (canonicalNode.href || "") : "",
    headings,
    html: html.length > 1500000 ? html.slice(0, 1500000) : html,
    html_truncated: html.length > 1500000,
    text: text.length > 300000 ? text.slice(0, 300000) : text,
    text_truncated: text.length > 300000,
    is_video_like: !!(
      document.querySelector("video") ||
      document.querySelector('meta[property="og:video"], meta[name="twitter:player"], script[type="application/ld+json"]') ||
      /video|watch|shorts/i.test(location.href || "")
    ),
  };
})()
""".strip()


def read_current_browser_page(
    *,
    url: str = "",
    user_text: str = "",
    require_video: bool = False,
) -> dict[str, object]:
    settings = _load_devtools_settings()
    if not settings["enabled"]:
        return _unavailable_result("devtools_disabled")

    targets = _list_targets(
        host=str(settings["host"]),
        ports=list(settings["ports"]),
        timeout=float(settings["timeout_seconds"]),
    )
    if not targets:
        return _unavailable_result("no_debug_targets")

    chosen = _choose_target(targets, explicit_url=url, user_text=user_text, require_video=require_video)
    if not isinstance(chosen, dict):
        return _unavailable_result("no_matching_target")

    websocket_url = str(chosen.get("websocket_url", "")).strip()
    if not websocket_url:
        return _unavailable_result("missing_websocket_url")

    try:
        snapshot = _run_async(_capture_snapshot(websocket_url, timeout=float(settings["timeout_seconds"])))
    except Exception as error:
        return _unavailable_result(f"devtools_capture_failed: {error}")

    if not isinstance(snapshot, dict):
        return _unavailable_result("empty_snapshot")

    final_url = str(snapshot.get("canonical_url", "") or snapshot.get("url", "") or chosen.get("url", "")).strip()
    if not final_url:
        final_url = str(chosen.get("url", "") or "").strip()

    return {
        "status": "ok",
        "source": "browser_devtools",
        "debug_host": str(chosen.get("host", "")),
        "debug_port": int(chosen.get("port", 0) or 0),
        "browser_name": str(chosen.get("browser_name", "") or "").strip(),
        "target_title": str(chosen.get("title", "") or "").strip(),
        "status_code": 200,
        "final_url": final_url,
        "content_type": str(snapshot.get("content_type", "") or "text/html"),
        "html": str(snapshot.get("html", "") or ""),
        "text": str(snapshot.get("text", "") or ""),
        "title": str(snapshot.get("title", "") or str(chosen.get("title", "") or "")).strip(),
        "description": str(snapshot.get("description", "") or "").strip(),
        "headings": snapshot.get("headings", []) if isinstance(snapshot.get("headings"), list) else [],
        "is_video_like": bool(snapshot.get("is_video_like", False)),
        "html_truncated": bool(snapshot.get("html_truncated", False)),
        "text_truncated": bool(snapshot.get("text_truncated", False)),
    }


def _load_devtools_settings() -> dict[str, object]:
    settings = project_config.load_settings()
    browser_settings = settings.get("browser", {}) if isinstance(settings.get("browser"), dict) else {}
    enabled = bool(browser_settings.get("devtools_enabled", True))
    host = str(browser_settings.get("devtools_host", DEFAULT_DEVTOOLS_HOST)).strip() or DEFAULT_DEVTOOLS_HOST
    raw_ports = browser_settings.get("devtools_ports", list(DEFAULT_DEVTOOLS_PORTS))
    timeout_seconds = max(float(browser_settings.get("devtools_timeout_seconds", 2.0) or 2.0), 0.5)
    ports: list[int] = []
    if isinstance(raw_ports, list):
        for item in raw_ports:
            try:
                value = int(item)
            except Exception:
                continue
            if value > 0 and value not in ports:
                ports.append(value)
    if not ports:
        ports = list(DEFAULT_DEVTOOLS_PORTS)
    return {
        "enabled": enabled,
        "host": host,
        "ports": ports,
        "timeout_seconds": timeout_seconds,
    }


def _list_targets(*, host: str, ports: list[int], timeout: float) -> list[dict[str, object]]:
    targets: list[dict[str, object]] = []
    for port in ports:
        browser_name = ""
        try:
            version_response = requests.get(f"http://{host}:{port}/json/version", timeout=timeout)
            if version_response.ok:
                payload = version_response.json()
                if isinstance(payload, dict):
                    browser_name = str(payload.get("Browser", "") or "").strip()
        except Exception:
            browser_name = ""

        try:
            response = requests.get(f"http://{host}:{port}/json/list", timeout=timeout)
            response.raise_for_status()
            payload = response.json()
        except Exception:
            continue

        if not isinstance(payload, list):
            continue
        for index, item in enumerate(payload):
            if not isinstance(item, dict):
                continue
            target_type = str(item.get("type", "") or "").strip().lower()
            target_url = str(item.get("url", "") or "").strip()
            websocket_url = str(item.get("webSocketDebuggerUrl", "") or "").strip()
            if target_type != "page":
                continue
            if not target_url or target_url.startswith(IGNORED_URL_PREFIXES):
                continue
            if not websocket_url:
                continue
            targets.append(
                {
                    "host": host,
                    "port": port,
                    "browser_name": browser_name,
                    "index": index,
                    "type": target_type,
                    "url": target_url,
                    "title": str(item.get("title", "") or "").strip(),
                    "websocket_url": websocket_url,
                }
            )
    return targets


def _choose_target(
    targets: list[dict[str, object]],
    *,
    explicit_url: str = "",
    user_text: str = "",
    require_video: bool = False,
) -> dict[str, object] | None:
    if not targets:
        return None

    clean_url = str(explicit_url or "").strip()
    url_host = urlparse(clean_url).netloc.lower() if clean_url else ""
    tokens = _tokenize(user_text)

    scored: list[tuple[float, dict[str, object]]] = []
    for target in targets:
        target_url = str(target.get("url", "") or "").strip()
        target_title = str(target.get("title", "") or "").strip()
        target_host = urlparse(target_url).netloc.lower()
        score = 0.0
        if clean_url:
            if target_url == clean_url:
                score += 80.0
            if target_host and target_host == url_host:
                score += 20.0
            if clean_url and clean_url in target_url:
                score += 10.0
        for token in tokens:
            token_lower = token.lower()
            if token_lower in target_url.lower():
                score += 3.0
            if token_lower in target_title.lower():
                score += 4.0
        if require_video:
            if VIDEO_HINT_RE.search(target_url) or VIDEO_HINT_RE.search(target_title):
                score += 12.0
            else:
                score -= 4.0
        score -= float(int(target.get("index", 0) or 0)) * 0.05
        scored.append((score, target))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored else None


async def _capture_snapshot(websocket_url: str, timeout: float) -> dict[str, object]:
    async with websockets.connect(
        websocket_url,
        open_timeout=timeout,
        close_timeout=timeout,
        ping_timeout=timeout,
        max_size=None,
    ) as websocket:
        await _cdp_call(websocket, "Runtime.enable")
        response = await _cdp_call(
            websocket,
            "Runtime.evaluate",
            {
                "expression": SNAPSHOT_SCRIPT,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
    result = response.get("result", {}) if isinstance(response, dict) else {}
    value = result.get("value", {}) if isinstance(result, dict) else {}
    return value if isinstance(value, dict) else {}


async def _cdp_call(websocket, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    request_id = _next_request_id()
    payload = {"id": request_id, "method": method, "params": params or {}}
    await websocket.send(json.dumps(payload, ensure_ascii=False))
    while True:
        raw = await websocket.recv()
        message = json.loads(raw)
        if not isinstance(message, dict):
            continue
        if int(message.get("id", -1) or -1) == request_id:
            return message


def _run_async(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()


def _tokenize(text: str) -> list[str]:
    clean = str(text or "").strip()
    if not clean:
        return []
    tokens: list[str] = []
    for token in TOKEN_RE.findall(clean):
        item = token.strip()
        if item and item not in tokens:
            tokens.append(item)
    return tokens[:16]


def _unavailable_result(reason: str) -> dict[str, object]:
    clean_reason = str(reason or "").strip()
    return {
        "status": "unavailable",
        "error": clean_reason,
        "hint_lines": _build_unavailable_hint_lines(clean_reason),
    }


def _build_unavailable_hint_lines(reason: str) -> list[str]:
    clean_reason = str(reason or "").strip()
    if not clean_reason:
        return []

    if clean_reason == "devtools_disabled":
        return ["当前配置里已经关闭了 Chromium DevTools 直读。"]

    if clean_reason == "no_debug_targets":
        return [
            "没有检测到 Chrome 或 Edge 的远程调试页面。",
            "请先用远程调试端口启动浏览器，再打开要读取的网页或视频标签页。",
            r'Chrome: chrome.exe --remote-debugging-port=9222 --user-data-dir="%TEMP%\ow-chrome-devtools"',
            r'Edge: msedge.exe --remote-debugging-port=9223 --user-data-dir="%TEMP%\ow-edge-devtools"',
        ]

    if clean_reason == "no_matching_target":
        return [
            "已经连上调试浏览器，但没有匹配到当前请求对应的标签页。",
            "建议把目标页面放到前台，或者单独开一个只保留目标标签页的调试窗口。",
        ]

    if clean_reason == "missing_websocket_url":
        return ["浏览器调试目标缺少 WebSocket 调试地址，无法读取当前页面。"]

    if clean_reason == "empty_snapshot":
        return ["已经连接到浏览器，但没有读到有效的页面快照。可以刷新页面后重试。"]

    if clean_reason.startswith("devtools_capture_failed"):
        return [
            "连接到了浏览器调试端口，但抓取当前页面快照失败。",
            "可以先刷新页面，确认标签页没有被浏览器扩展或登录态拦截，然后再试一次。",
        ]

    return ["本地浏览器直读暂时不可用。"]


def _next_request_id() -> int:
    _next_request_id.value += 1
    return _next_request_id.value


_next_request_id.value = 1000
