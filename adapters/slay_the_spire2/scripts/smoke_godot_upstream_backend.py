from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SCRIPT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = SCRIPT_DIR.parent
SKILLS_DIR = ADAPTER_DIR / "skills"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Smoke-check the STS2 adapter against the upstream Godot backend. "
            "By default this uses direct full-run mode and performs read-only checks."
        )
    )
    parser.add_argument("--backend", default="godot_upstream", help="Backend name. Default: godot_upstream")
    parser.add_argument(
        "--mode",
        default="native_full_run",
        help="Godot upstream mode. Default: native_full_run",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Optional base URL override. Example: http://127.0.0.1:15526",
    )
    parser.add_argument(
        "--expect-screen",
        default="",
        help="Optional expected adapter screen. Exit nonzero if the current screen differs.",
    )
    parser.add_argument(
        "--listen-seconds",
        type=float,
        default=0.0,
        help="Optionally watch backend events/state-change polling for this many seconds.",
    )
    parser.add_argument(
        "--dump-state",
        action="store_true",
        help="Print the full mapped adapter state payload.",
    )
    parser.add_argument(
        "--preflight-timeout",
        type=float,
        default=1.0,
        help="Connectivity precheck timeout in seconds. Default: 1.0",
    )
    parser.add_argument(
        "--skip-connectivity-precheck",
        action="store_true",
        help="Skip the TCP connectivity precheck and go straight to HTTP.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional JSON output path for the smoke report.",
    )
    return parser.parse_args()


def configure_backend_env(args: argparse.Namespace) -> None:
    os.environ["STS2_GAME_BACKEND"] = str(args.backend or "godot_upstream").strip()
    if str(args.mode or "").strip():
        os.environ["STS2_GODOT_UPSTREAM_MODE"] = str(args.mode).strip()
    if str(args.base_url or "").strip():
        os.environ["STS2_GODOT_UPSTREAM_BASE_URL"] = str(args.base_url).strip().rstrip("/")


def summarize_state(state: dict[str, Any]) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
    event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
    rest = state.get("rest", {}) if isinstance(state.get("rest"), dict) else {}
    chest = state.get("chest", {}) if isinstance(state.get("chest"), dict) else {}

    summary: dict[str, Any] = {
        "screen": str(state.get("screen", "UNKNOWN")),
        "state_type": str(state.get("state_type", "")),
        "floor": run.get("floor"),
        "act": run.get("act"),
        "available_actions": list(state.get("available_actions", []) or []),
        "available_action_details": list(state.get("available_action_details", []) or []),
        "terminal": bool(state.get("terminal", False)),
        "run_outcome": state.get("run_outcome"),
    }

    if summary["screen"] == "COMBAT":
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        summary["combat"] = {
            "round": combat.get("round"),
            "energy": player.get("energy"),
            "block": player.get("block"),
            "hand_count": len(list(combat.get("hand", []) or [])),
            "enemy_count": len(list(combat.get("enemies", []) or [])),
        }
    elif summary["screen"] == "REWARD":
        summary["reward"] = {
            "pending_card_choice": bool(reward.get("pending_card_choice", False)),
            "card_options": len(list(reward.get("card_options", []) or [])),
            "rewards": len(list(reward.get("rewards", []) or [])),
        }
    elif summary["screen"] == "CARD_SELECTION":
        summary["selection"] = {
            "prompt": selection.get("prompt"),
            "cards": len(list(selection.get("cards", []) or [])),
            "selected_count": selection.get("selected_count"),
            "can_confirm": selection.get("can_confirm"),
        }
    elif summary["screen"] == "SHOP":
        summary["shop"] = {
            "cards": len(list(shop.get("cards", []) or [])),
            "relics": len(list(shop.get("relics", []) or [])),
            "potions": len(list(shop.get("potions", []) or [])),
            "has_removal": bool(shop.get("card_removal")),
        }
    elif summary["screen"] == "EVENT":
        summary["event"] = {
            "title": event.get("title"),
            "option_count": len(list(event.get("options", []) or [])),
            "in_dialogue": event.get("in_dialogue"),
        }
    elif summary["screen"] == "REST":
        summary["rest"] = {
            "option_count": len(list(rest.get("options", []) or [])),
        }
    elif summary["screen"] == "CHEST":
        summary["chest"] = {
            "relic_options": len(list(chest.get("relic_options", []) or [])),
            "can_proceed": chest.get("can_proceed"),
        }
    return summary


def maybe_write_output(path_text: str, payload: dict[str, Any]) -> None:
    if not str(path_text or "").strip():
        return
    path = Path(path_text).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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


def print_failure_guidance(
    *,
    backend_info: dict[str, Any],
    connectivity: dict[str, Any] | None,
    error_text: str,
) -> None:
    backend_label = str(backend_info.get("backend_label", "unknown"))
    base_url = str(backend_info.get("base_url", ""))
    print("")
    print("== Failure ==")
    print(error_text)
    print("")
    print("== Guidance ==")
    print(f"- backend: {backend_label}")
    print(f"- base_url: {base_url}")
    if isinstance(connectivity, dict) and connectivity.get("reachable") is False:
        host = connectivity.get("host")
        port = connectivity.get("port")
        print(f"- TCP precheck failed for {host}:{port}")
    print("- Start the upstream Godot full-run service before retrying.")
    print("- Or pass --base-url to point at the correct backend host.")
    print("- Example: python adapters/slay_the_spire2/scripts/smoke_godot_upstream_backend.py --base-url http://127.0.0.1:15526 --dump-state")


def main() -> int:
    args = parse_args()
    configure_backend_env(args)

    for path in (SKILLS_DIR, ADAPTER_DIR):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)

    import api_layer  # noqa: E402
    import layer0_api  # noqa: E402

    layer0_api.reset_client()
    backend_info = api_layer.get_backend_info()
    report: dict[str, Any] = {
        "backend_info": backend_info,
        "status": "starting",
    }
    connectivity = inspect_connectivity(
        str(backend_info.get("base_url", "")),
        timeout_seconds=float(args.preflight_timeout),
    )
    report["connectivity"] = connectivity

    print("== Backend Info ==")
    print(json.dumps(backend_info, ensure_ascii=False, indent=2))
    print("")
    print("== Connectivity ==")
    print(json.dumps(connectivity, ensure_ascii=False, indent=2))
    print("")

    if not args.skip_connectivity_precheck and connectivity.get("reachable") is False:
        error_text = (
            "Resolved backend host is not reachable yet, so the smoke check stopped "
            "before sending HTTP requests."
        )
        report["status"] = "unreachable"
        report["error"] = error_text
        maybe_write_output(args.output, report)
        print_failure_guidance(
            backend_info=backend_info,
            connectivity=connectivity,
            error_text=error_text,
        )
        return 2

    try:
        health = api_layer.get_client().get_health()
        state = api_layer.get_game_state()
        summary = summarize_state(state)
    except Exception as exc:
        error_text = str(exc)
        report["status"] = "failed"
        report["error"] = error_text
        maybe_write_output(args.output, report)
        print_failure_guidance(
            backend_info=backend_info,
            connectivity=connectivity,
            error_text=error_text,
        )
        return 1

    report["status"] = "ok"
    report["health"] = health
    report["summary"] = summary

    print("== Health ==")
    print(json.dumps(health, ensure_ascii=False, indent=2))
    print("")
    print("== Summary ==")
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.listen_seconds > 0:
        deadline = time.monotonic() + max(0.1, float(args.listen_seconds))
        events: list[dict[str, Any]] = []
        for event in api_layer.get_client().iter_events(deadline=deadline):
            events.append(event)
        report["events"] = events
        print("")
        print("== Events ==")
        print(json.dumps(events, ensure_ascii=False, indent=2))

    if args.dump_state:
        report["state"] = state
        print("")
        print("== State ==")
        print(json.dumps(state, ensure_ascii=False, indent=2))

    maybe_write_output(args.output, report)

    expected_screen = str(args.expect_screen or "").strip().upper()
    if expected_screen and str(summary.get("screen", "")).upper() != expected_screen:
        raise SystemExit(
            f"Expected screen {expected_screen}, got {summary.get('screen', 'UNKNOWN')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
