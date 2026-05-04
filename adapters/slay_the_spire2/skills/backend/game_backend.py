from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable, Iterator

from godot_upstream_compat import (
    map_adapter_action_payload_to_upstream,
    map_upstream_legal_actions_to_action_details,
    map_upstream_state_to_adapter_state,
)
from sts2_client import Sts2Client as HttpTransportClient


BACKEND_ENV_VAR = "STS2_GAME_BACKEND"

HTTP_API_BACKEND = "http_api"
GODOT_UPSTREAM_BACKEND = "godot_upstream"

MOD_HTTP_MODE = "mod_http"
COMPAT_PROXY_MODE = "compat_proxy"
NATIVE_FULL_RUN_MODE = "native_full_run"

_DEFAULT_HTTP_BASE_URL = "http://127.0.0.1:8080"
_DEFAULT_GODOT_UPSTREAM_COMPAT_BASE_URL = "http://127.0.0.1:18080"
_DEFAULT_GODOT_UPSTREAM_NATIVE_BASE_URL = "http://127.0.0.1:15526"

_DEFAULT_READ_TIMEOUT = 10.0
_DEFAULT_ACTION_TIMEOUT = 30.0
_DEFAULT_MAX_RETRIES = 2
_DEFAULT_RETRY_DELAY_SECONDS = 0.2
_DEFAULT_POLL_INTERVAL_SECONDS = 0.25

_BACKEND_ALIASES = {
    "http": HTTP_API_BACKEND,
    "http_api": HTTP_API_BACKEND,
    "local_http": HTTP_API_BACKEND,
    "current_http": HTTP_API_BACKEND,
    "mod_http": HTTP_API_BACKEND,
    "godot": GODOT_UPSTREAM_BACKEND,
    "godot_upstream": GODOT_UPSTREAM_BACKEND,
    "upstream": GODOT_UPSTREAM_BACKEND,
    "upstream_godot": GODOT_UPSTREAM_BACKEND,
}

_GODOT_UPSTREAM_MODE_ALIASES = {
    "compat": COMPAT_PROXY_MODE,
    "compat_proxy": COMPAT_PROXY_MODE,
    "proxy": COMPAT_PROXY_MODE,
    "native": NATIVE_FULL_RUN_MODE,
    "native_full_run": NATIVE_FULL_RUN_MODE,
    "direct": NATIVE_FULL_RUN_MODE,
    "direct_http": NATIVE_FULL_RUN_MODE,
    "upstream_http": NATIVE_FULL_RUN_MODE,
    "full_run": NATIVE_FULL_RUN_MODE,
    "full_run_env": NATIVE_FULL_RUN_MODE,
    "full_run_http": NATIVE_FULL_RUN_MODE,
}


def normalize_backend_name(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return HTTP_API_BACKEND
    return _BACKEND_ALIASES.get(text, text)


def normalize_godot_upstream_mode(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return COMPAT_PROXY_MODE
    return _GODOT_UPSTREAM_MODE_ALIASES.get(text, text)


@dataclass(frozen=True, slots=True)
class BackendConfig:
    backend_name: str
    base_url: str
    mode: str

    @property
    def cache_key(self) -> tuple[str, str, str]:
        return (self.backend_name, self.base_url, self.mode)


def resolve_backend_config(backend_name: str | None = None) -> BackendConfig:
    selected = normalize_backend_name(backend_name or os.getenv(BACKEND_ENV_VAR))

    if selected == GODOT_UPSTREAM_BACKEND:
        mode = normalize_godot_upstream_mode(os.getenv("STS2_GODOT_UPSTREAM_MODE", COMPAT_PROXY_MODE))
        if mode == NATIVE_FULL_RUN_MODE:
            base_url = (
                os.getenv("STS2_GODOT_UPSTREAM_BASE_URL")
                or os.getenv("STS2_GODOT_UPSTREAM_COMPAT_BASE_URL")
                or _DEFAULT_GODOT_UPSTREAM_NATIVE_BASE_URL
            ).rstrip("/")
        else:
            base_url = (
                os.getenv("STS2_GODOT_UPSTREAM_COMPAT_BASE_URL")
                or os.getenv("STS2_GODOT_UPSTREAM_BASE_URL")
                or _DEFAULT_GODOT_UPSTREAM_COMPAT_BASE_URL
            ).rstrip("/")
        return BackendConfig(backend_name=selected, base_url=base_url, mode=mode)

    base_url = (os.getenv("STS2_API_BASE_URL") or _DEFAULT_HTTP_BASE_URL).rstrip("/")
    return BackendConfig(backend_name=HTTP_API_BACKEND, base_url=base_url, mode=MOD_HTTP_MODE)


class GodotUpstreamDirectClient:
    """Direct HTTP client for upstream Godot full-run state.

    This talks to the upstream full-run endpoints directly and uses the local
    compatibility mapper to expose the same adapter contract expected by the OW
    runtime.
    """

    def __init__(
        self,
        *,
        base_url: str,
        read_timeout: float | None = None,
        action_timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self._base_url = str(base_url or _DEFAULT_GODOT_UPSTREAM_NATIVE_BASE_URL).rstrip("/")
        self._read_timeout = float(read_timeout or os.getenv("STS2_GODOT_UPSTREAM_READ_TIMEOUT", str(_DEFAULT_READ_TIMEOUT)))
        self._action_timeout = float(action_timeout or os.getenv("STS2_GODOT_UPSTREAM_ACTION_TIMEOUT", str(_DEFAULT_ACTION_TIMEOUT)))
        self._max_retries = max_retries if max_retries is not None else int(
            os.getenv("STS2_GODOT_UPSTREAM_MAX_RETRIES", str(_DEFAULT_MAX_RETRIES))
        )
        self._retry_delay_seconds = float(
            os.getenv("STS2_GODOT_UPSTREAM_RETRY_DELAY_SECONDS", str(_DEFAULT_RETRY_DELAY_SECONDS))
        )
        self._poll_interval_seconds = float(
            os.getenv("STS2_GODOT_UPSTREAM_POLL_INTERVAL_SECONDS", str(_DEFAULT_POLL_INTERVAL_SECONDS))
        )
        self._state_path = str(
            os.getenv("STS2_GODOT_UPSTREAM_STATE_PATH", "/api/v2/full_run_env/state")
        ).strip() or "/api/v2/full_run_env/state"
        self._step_path = str(
            os.getenv("STS2_GODOT_UPSTREAM_STEP_PATH", "/api/v2/full_run_env/step")
        ).strip() or "/api/v2/full_run_env/step"
        self._health_path = str(os.getenv("STS2_GODOT_UPSTREAM_HEALTH_PATH", "")).strip()

    @property
    def base_url(self) -> str:
        return self._base_url

    def describe_transport(self) -> dict[str, Any]:
        return {
            "transport_kind": "godot_upstream_direct_http",
            "state_path": self._state_path,
            "step_path": self._step_path,
        }

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        is_action: bool = False,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = urllib.request.Request(url, data=body, method=method, headers=headers)
        timeout = self._action_timeout if is_action else self._read_timeout
        retry_budget = max(0, int(self._max_retries)) if method.upper() == "GET" else 0
        response_text = ""

        for attempt in range(retry_budget + 1):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    response_text = response.read().decode("utf-8")
                break
            except urllib.error.HTTPError as exc:
                response_text = exc.read().decode("utf-8", errors="replace")
                if exc.code >= 500 and attempt < retry_budget:
                    time.sleep(max(0.0, self._retry_delay_seconds))
                    continue
                raise RuntimeError(f"Godot upstream HTTP {exc.code}: {response_text}") from exc
            except urllib.error.URLError as exc:
                if attempt < retry_budget:
                    time.sleep(max(0.0, self._retry_delay_seconds))
                    continue
                raise RuntimeError(
                    f"Cannot reach upstream Godot backend at {url}. "
                    "Ensure the upstream server is running."
                ) from exc
            except (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected, TimeoutError, OSError) as exc:
                if attempt < retry_budget:
                    time.sleep(max(0.0, self._retry_delay_seconds))
                    continue
                raise RuntimeError(f"Godot upstream request to {url} was interrupted.") from exc

        try:
            parsed = json.loads(response_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSON from upstream Godot at {url}: {response_text}") from exc

        if not isinstance(parsed, dict):
            raise RuntimeError(f"Expected JSON object from upstream Godot at {url}.")
        if parsed.get("status") == "error":
            raise RuntimeError(str(parsed.get("error", "Unknown upstream Godot error")))
        return parsed

    def get_upstream_state(self) -> dict[str, Any]:
        payload = self._request_json("GET", self._state_path)
        if not isinstance(payload, dict) or "state_type" not in payload:
            raise RuntimeError("Upstream Godot state payload did not include `state_type`.")
        return payload

    def get_health(self) -> dict[str, Any]:
        if self._health_path:
            payload = self._request_json("GET", self._health_path)
            if isinstance(payload, dict):
                payload.setdefault("status", "ready")
                return payload

        upstream_state = self.get_upstream_state()
        return {
            "status": "ready",
            "backend_kind": upstream_state.get("backend_kind"),
            "coverage_tier": upstream_state.get("coverage_tier"),
            "upstream_state_type": upstream_state.get("state_type"),
        }

    def get_state(self) -> dict[str, Any]:
        return map_upstream_state_to_adapter_state(self.get_upstream_state())

    def get_available_actions(self) -> list[dict[str, Any]]:
        upstream_state = self.get_upstream_state()
        legal_actions = [item for item in list(upstream_state.get("legal_actions", []) or []) if isinstance(item, dict)]
        return map_upstream_legal_actions_to_action_details(legal_actions, upstream_state)

    def iter_events(
        self,
        *,
        read_timeout: float | None = None,
        include_comments: bool = False,
        deadline: float | None = None,
    ) -> Iterator[dict[str, Any]]:
        del include_comments
        if deadline is None:
            timeout_seconds = float(read_timeout or self._read_timeout)
            deadline = time.monotonic() + max(0.1, timeout_seconds)

        previous_signature = ""
        while time.monotonic() < deadline:
            upstream_state = self.get_upstream_state()
            current_signature = json.dumps(upstream_state, ensure_ascii=True, sort_keys=True)
            if previous_signature and current_signature != previous_signature:
                yield {
                    "event": "state_changed",
                    "data": map_upstream_state_to_adapter_state(upstream_state),
                    "raw_data": current_signature,
                }
            previous_signature = current_signature
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(max(0.05, min(self._poll_interval_seconds, remaining)))

    def wait_for_event(
        self,
        *,
        event_names: Iterable[str] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any] | None:
        names = {str(name).strip() for name in (event_names or []) if str(name).strip()}
        deadline = time.monotonic() + max(0.1, float(timeout))
        for event in self.iter_events(deadline=deadline):
            event_name = str(event.get("event", "")).strip()
            if not names or event_name in names:
                return event
        return None

    def submit_action_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        upstream_before = self.get_upstream_state()
        upstream_action = map_adapter_action_payload_to_upstream(payload, upstream_before)
        raw_response = self._request_json("POST", self._step_path, upstream_action, is_action=True)

        accepted = bool(raw_response.get("accepted", True))
        error_message = str(raw_response.get("error", "") or "").strip()
        upstream_info = raw_response.get("info", {}) if isinstance(raw_response.get("info"), dict) else {}

        if isinstance(raw_response.get("state"), dict):
            upstream_after = dict(raw_response["state"])
        elif isinstance(raw_response, dict) and "state_type" in raw_response:
            upstream_after = dict(raw_response)
        else:
            upstream_after = upstream_before if not accepted else self.get_upstream_state()

        return {
            "status": "accepted" if accepted else "rejected",
            "accepted": accepted,
            "error": error_message,
            "state": map_upstream_state_to_adapter_state(upstream_after),
            "upstream_action": upstream_action,
            "upstream_info": upstream_info,
        }


class AdapterBackendClient:
    """Backend-aware game client used by the adapter.

    Supported backend paths:

    - `http_api:mod_http`
      current STS2 mod compatibility API
    - `godot_upstream:compat_proxy`
      upstream Godot behind a compatibility proxy that already speaks adapter HTTP
    - `godot_upstream:native_full_run`
      direct upstream Godot full-run HTTP, mapped locally into adapter state/action
    """

    def __init__(
        self,
        *,
        backend_name: str | None = None,
        base_url: str | None = None,
        read_timeout: float | None = None,
        action_timeout: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        config = resolve_backend_config(backend_name)
        if base_url:
            config = BackendConfig(
                backend_name=config.backend_name,
                base_url=str(base_url).rstrip("/"),
                mode=config.mode,
            )
        self._config = config

        if config.backend_name == GODOT_UPSTREAM_BACKEND and config.mode == NATIVE_FULL_RUN_MODE:
            self._client = GodotUpstreamDirectClient(
                base_url=config.base_url,
                read_timeout=read_timeout,
                action_timeout=action_timeout,
                max_retries=max_retries,
            )
        else:
            self._client = HttpTransportClient(
                base_url=config.base_url,
                read_timeout=read_timeout,
                action_timeout=action_timeout,
                max_retries=max_retries,
            )

    @property
    def backend_name(self) -> str:
        return self._config.backend_name

    @property
    def backend_mode(self) -> str:
        return self._config.mode

    @property
    def base_url(self) -> str:
        return str(getattr(self._client, "base_url", self._config.base_url))

    @property
    def backend_label(self) -> str:
        return f"{self.backend_name}:{self.backend_mode}"

    @property
    def cache_key(self) -> tuple[str, str, str]:
        return self._config.cache_key

    def describe_backend(self) -> dict[str, Any]:
        payload = {
            "backend_name": self.backend_name,
            "backend_mode": self.backend_mode,
            "base_url": self.base_url,
            "backend_label": self.backend_label,
        }
        describe_transport = getattr(self._client, "describe_transport", None)
        if callable(describe_transport):
            payload.update(describe_transport())
        return payload

    def get_health(self) -> dict[str, Any]:
        payload = self._client.get_health()
        if isinstance(payload, dict):
            payload.setdefault("backend_name", self.backend_name)
            payload.setdefault("backend_mode", self.backend_mode)
            payload.setdefault("base_url", self.base_url)
        return payload

    def get_state(self) -> dict[str, Any]:
        return self._client.get_state()

    def get_available_actions(self) -> list[dict[str, Any]]:
        return self._client.get_available_actions()

    def iter_events(
        self,
        *,
        read_timeout: float | None = None,
        include_comments: bool = False,
        deadline: float | None = None,
    ) -> Iterator[dict[str, Any]]:
        yield from self._client.iter_events(
            read_timeout=read_timeout,
            include_comments=include_comments,
            deadline=deadline,
        )

    def wait_for_event(
        self,
        *,
        event_names: Iterable[str] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any] | None:
        return self._client.wait_for_event(event_names=event_names, timeout=timeout)

    def submit_action_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        submit = getattr(self._client, "submit_action_payload", None)
        if callable(submit):
            return submit(payload)
        return self._client._request("POST", "/action", payload=payload, is_action=True)


def create_backend_client(
    *,
    backend_name: str | None = None,
    base_url: str | None = None,
    read_timeout: float | None = None,
    action_timeout: float | None = None,
    max_retries: int | None = None,
) -> AdapterBackendClient:
    return AdapterBackendClient(
        backend_name=backend_name,
        base_url=base_url,
        read_timeout=read_timeout,
        action_timeout=action_timeout,
        max_retries=max_retries,
    )
