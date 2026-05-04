from __future__ import annotations

import argparse
import json
import os
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SCRIPT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = SCRIPT_DIR.parent
SKILLS_DIR = ADAPTER_DIR / "skills"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Smoke-check whether the existing STS2 strategy layer can directly "
            "reuse the current live backend state."
        )
    )
    parser.add_argument("--backend", default="godot_upstream", help="Backend name. Default: godot_upstream")
    parser.add_argument("--mode", default="native_full_run", help="Backend mode. Default: native_full_run")
    parser.add_argument("--base-url", default="", help="Optional backend base URL override.")
    parser.add_argument(
        "--expect-screen",
        default="",
        help="Optional expected adapter screen. Exit nonzero if the current screen differs.",
    )
    parser.add_argument("--dump-state", action="store_true", help="Include the full mapped adapter state.")
    parser.add_argument(
        "--preflight-timeout",
        type=float,
        default=1.0,
        help="Connectivity precheck timeout in seconds. Default: 1.0",
    )
    parser.add_argument(
        "--skip-connectivity-precheck",
        action="store_true",
        help="Skip the TCP connectivity precheck and go straight to backend requests.",
    )
    parser.add_argument("--output", default="", help="Optional JSON report output path.")
    return parser.parse_args()


def configure_backend_env(args: argparse.Namespace) -> None:
    os.environ["STS2_GAME_BACKEND"] = str(args.backend or "godot_upstream").strip()
    if str(args.mode or "").strip():
        os.environ["STS2_GODOT_UPSTREAM_MODE"] = str(args.mode).strip()
    if str(args.base_url or "").strip():
        normalized = str(args.base_url).strip().rstrip("/")
        os.environ["STS2_GODOT_UPSTREAM_BASE_URL"] = normalized
        os.environ["STS2_GODOT_UPSTREAM_COMPAT_BASE_URL"] = normalized
        os.environ["STS2_API_BASE_URL"] = normalized


def inspect_connectivity(base_url: str, *, timeout_seconds: float) -> dict[str, Any]:
    text = str(base_url or "").strip()
    report: dict[str, Any] = {
        "base_url": text,
        "scheme": "",
        "host": "",
        "port": None,
        "reachable": None,
    }
    if not text:
        report["error"] = "No base URL was resolved for the selected backend."
        return report

    parsed = urlparse(text)
    scheme = str(parsed.scheme or "http").strip().lower()
    host = str(parsed.hostname or "").strip()
    if parsed.port is not None:
        port = int(parsed.port)
    elif scheme == "https":
        port = 443
    else:
        port = 80

    report["scheme"] = scheme
    report["host"] = host
    report["port"] = port

    if not host:
        report["error"] = f"Could not parse a host from base URL: {text}"
        return report

    try:
        with socket.create_connection((host, port), timeout=max(0.1, float(timeout_seconds))):
            pass
        report["reachable"] = True
    except OSError as exc:
        report["reachable"] = False
        report["error"] = str(exc)
    return report


def maybe_write_output(path_text: str, payload: dict[str, Any]) -> None:
    if not str(path_text or "").strip():
        return
    path = Path(path_text).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def summarize_result(result: Any) -> dict[str, Any]:
    if isinstance(result, str):
        return {
            "type": "text",
            "preview": result[:300],
        }

    if not isinstance(result, dict):
        return {
            "type": type(result).__name__,
            "preview": str(result)[:300],
        }

    summary: dict[str, Any] = {
        "type": "dict",
        "keys": sorted(str(key) for key in result.keys())[:20],
    }
    sys_msg = str(result.get("sys_msg", "") or "").strip()
    if sys_msg:
        summary["sys_msg_preview"] = sys_msg[:300]
    if isinstance(result.get("local_result"), dict):
        local_result = result["local_result"]
        summary["local_result"] = {
            "recommended": local_result.get("recommended"),
            "confidence": local_result.get("confidence"),
            "top_gap": local_result.get("top_gap"),
            "reason": str(local_result.get("reason", "") or "")[:200],
        }
    if isinstance(result.get("selected_step"), dict):
        summary["selected_step"] = result["selected_step"]
    if isinstance(result.get("debug_summary"), dict):
        summary["debug_summary"] = result["debug_summary"]
    if isinstance(result.get("scene_state"), dict):
        summary["scene_state_keys"] = sorted(str(key) for key in result["scene_state"].keys())[:20]
    return summary


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", ":", ",", ".", "!", "?", "(", ")", "[", "]", "`", "*", "-", "_", "/", "\\"):
        text = text.replace(token, "")
    return text


def assess_probe_result(probe_name: str, probe_result: Any) -> tuple[str, str]:
    if isinstance(probe_result, str):
        text = str(probe_result).strip()
        if not text:
            return "weak", "Probe returned empty text."

        normalized = _normalize_text(text)
        low_info_markers = (
            _normalize_text("未知选项"),
            _normalize_text("unknown option"),
            _normalize_text("暂无数据"),
            _normalize_text("根据截图"),
            _normalize_text("unverified"),
        )
        if any(marker and marker in normalized for marker in low_info_markers):
            return "weak", "Probe returned a low-information recommendation."

        if probe_name == "query_event_decision":
            if "best event option:" not in text.lower() and "推荐：" not in text:
                return "weak", "Event probe did not produce a concrete recommendation."

        return "ok", ""

    if isinstance(probe_result, dict):
        if probe_name == "query_combat_turn_plan":
            steps = list(probe_result.get("steps", []) or [])
            if steps:
                return "ok", ""
            return "weak", "Combat probe did not produce any concrete steps."

        sys_msg = str(probe_result.get("sys_msg", "") or "").strip()
        if sys_msg:
            return assess_probe_result(probe_name, sys_msg)
        if probe_result:
            return "ok", ""
        return "weak", "Probe returned an empty dict."

    if probe_result is None:
        return "weak", "Probe returned no result."

    return "ok", ""


def choose_probe(skills_module: Any, state: dict[str, Any]) -> tuple[str, dict[str, Any], Any]:
    screen = str(state.get("screen", "UNKNOWN")).strip().upper()

    if screen == "EVENT":
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        event_name = str(event.get("title") or event.get("event_id") or "DEFAULT").strip() or "DEFAULT"
        return "query_event_decision", {"event_name": event_name}, skills_module.query_event_decision(event_name=event_name)

    if screen in {"REWARD", "CARD_SELECTION"}:
        return "query_card_pick", {}, skills_module.query_card_pick()

    if screen == "MAP":
        return "query_route_planning", {}, skills_module.query_route_planning()

    if screen == "SHOP":
        return "query_shop_analysis", {}, skills_module.query_shop_analysis()

    if screen == "COMBAT":
        return "query_combat_turn_plan", {"max_steps": 2}, skills_module.query_combat_turn_plan(max_steps=2)

    if screen in {"GAME_OVER", "VICTORY", "DEFEAT"}:
        return "query_run_postmortem", {}, skills_module.query_run_postmortem()

    return "collect_adapter_diagnostics", {}, skills_module.collect_adapter_diagnostics()


def print_failure_guidance(
    *,
    backend_info: dict[str, Any],
    connectivity: dict[str, Any] | None,
    error_text: str,
    probe_name: str = "",
) -> None:
    backend_label = str(backend_info.get("backend_label", "unknown") or "unknown")
    base_url = str(backend_info.get("base_url", "") or "")

    print("")
    print("== Failure ==")
    print(error_text)
    print("")
    print("== Guidance ==")
    print(f"- backend: {backend_label}")
    print(f"- base_url: {base_url}")
    if probe_name:
        print(f"- probe: {probe_name}")
    if isinstance(connectivity, dict) and connectivity.get("reachable") is False:
        print(f"- TCP precheck failed for {connectivity.get('host')}:{connectivity.get('port')}")
    print("- Confirm the live backend is up and already reachable.")
    print("- If backend health is fine but this step is weak, the strategy layer likely still has a scene-knowledge gap.")
    print("- Example: python adapters/slay_the_spire2/scripts/smoke_live_adapter_reuse.py --base-url http://127.0.0.1:15526 --dump-state")


def main() -> int:
    args = parse_args()
    configure_backend_env(args)

    for path in (SKILLS_DIR, ADAPTER_DIR):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)

    import api_layer  # noqa: E402
    import layer0_api  # noqa: E402
    import skills  # noqa: E402

    layer0_api.reset_client()

    backend_info = api_layer.get_backend_info()
    connectivity = inspect_connectivity(
        str(backend_info.get("base_url", "")),
        timeout_seconds=float(args.preflight_timeout),
    )
    report: dict[str, Any] = {
        "backend_info": backend_info,
        "connectivity": connectivity,
        "status": "starting",
    }

    print("== Backend Info ==")
    print(json.dumps(backend_info, ensure_ascii=False, indent=2))
    print("")
    print("== Connectivity ==")
    print(json.dumps(connectivity, ensure_ascii=False, indent=2))

    if not args.skip_connectivity_precheck and connectivity.get("reachable") is False:
        report["status"] = "unreachable"
        report["error"] = "Resolved backend host is not reachable yet."
        maybe_write_output(args.output, report)
        print_failure_guidance(
            backend_info=backend_info,
            connectivity=connectivity,
            error_text=str(report["error"]),
        )
        return 2

    try:
        state = api_layer.get_game_state()
        action_details = api_layer.get_available_actions_details()
        scene_state = skills.get_structured_scene_state(request_state=state)
        diagnostics = skills.collect_adapter_diagnostics()
        probe_name, probe_args, probe_result = choose_probe(skills, state)
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        maybe_write_output(args.output, report)
        print_failure_guidance(
            backend_info=backend_info,
            connectivity=connectivity,
            error_text=str(report["error"]),
        )
        return 1

    probe_quality, probe_error = assess_probe_result(probe_name, probe_result)
    report.update(
        {
            "screen": str(state.get("screen", "UNKNOWN")),
            "available_actions": list(state.get("available_actions", []) or []),
            "available_action_details": action_details,
            "diagnostics": diagnostics,
            "scene_state": scene_state,
            "probe": {
                "name": probe_name,
                "args": probe_args,
                "quality": probe_quality,
                "result_summary": summarize_result(probe_result),
            },
        }
    )

    if args.dump_state:
        report["state"] = state
        report["probe"]["result"] = probe_result

    expected_screen = str(args.expect_screen or "").strip().upper()
    actual_screen = str(report.get("screen", "") or "").strip().upper()
    if expected_screen and actual_screen != expected_screen:
        report["status"] = "failed"
        report["error"] = f"Expected screen {expected_screen}, got {report.get('screen', 'UNKNOWN')}."
    elif probe_quality != "ok":
        report["status"] = "weak"
        report["error"] = probe_error or "Probe did not produce a strong reusable recommendation."
    else:
        report["status"] = "ok"

    print("")
    print("== Scene ==")
    print(json.dumps({"screen": report["screen"], "available_actions": report["available_actions"]}, ensure_ascii=False, indent=2))
    print("")
    print("== Diagnostics ==")
    print(json.dumps(diagnostics, ensure_ascii=False, indent=2))
    print("")
    print("== Probe ==")
    print(json.dumps(report["probe"], ensure_ascii=False, indent=2))

    maybe_write_output(args.output, report)

    if report["status"] == "ok":
        return 0

    print_failure_guidance(
        backend_info=backend_info,
        connectivity=connectivity,
        error_text=str(report.get("error", "Unknown reuse smoke failure.")),
        probe_name=probe_name,
    )
    return 3 if report["status"] == "weak" else 1


if __name__ == "__main__":
    raise SystemExit(main())
