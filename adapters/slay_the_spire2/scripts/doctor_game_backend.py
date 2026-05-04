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
            "Diagnose the active STS2 backend configuration and connectivity. "
            "Works with the current HTTP backend, Godot compatibility proxy, "
            "and direct upstream full-run mode."
        )
    )
    parser.add_argument(
        "--backend",
        default="",
        help="Optional backend override. Example: http_api or godot_upstream.",
    )
    parser.add_argument(
        "--mode",
        default="",
        help="Optional Godot upstream mode override. Example: compat_proxy or native_full_run.",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="Optional backend base URL override.",
    )
    parser.add_argument(
        "--expect-screen",
        default="",
        help="Optional expected adapter screen. Exit nonzero if it does not match.",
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
        help="Skip the TCP connectivity precheck and go straight to backend requests.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional JSON output path for the diagnostic report.",
    )
    return parser.parse_args()


def configure_backend_env(args: argparse.Namespace) -> None:
    if str(args.backend or "").strip():
        os.environ["STS2_GAME_BACKEND"] = str(args.backend).strip()
    if str(args.mode or "").strip():
        os.environ["STS2_GODOT_UPSTREAM_MODE"] = str(args.mode).strip()
    if str(args.base_url or "").strip():
        normalized = str(args.base_url).strip().rstrip("/")
        os.environ["STS2_API_BASE_URL"] = normalized
        os.environ["STS2_GODOT_UPSTREAM_BASE_URL"] = normalized
        os.environ["STS2_GODOT_UPSTREAM_COMPAT_BASE_URL"] = normalized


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
        "gold": run.get("gold"),
        "hp": run.get("current_hp"),
        "max_hp": run.get("max_hp"),
        "deck_size": len(list(run.get("deck", []) or [])),
        "relic_count": len(list(run.get("relics", []) or [])),
        "potion_count": len(list(run.get("potions", []) or [])),
        "available_actions": list(state.get("available_actions", []) or []),
        "terminal": bool(state.get("terminal", False)),
        "run_outcome": state.get("run_outcome"),
    }

    screen = summary["screen"]
    if screen == "COMBAT":
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        summary["combat"] = {
            "round": combat.get("round"),
            "energy": player.get("energy"),
            "block": player.get("block"),
            "hand_count": len(list(combat.get("hand", []) or [])),
            "enemy_count": len(list(combat.get("enemies", []) or [])),
        }
    elif screen == "REWARD":
        summary["reward"] = {
            "pending_card_choice": bool(reward.get("pending_card_choice", False)),
            "card_options": len(list(reward.get("card_options", []) or [])),
            "rewards": len(list(reward.get("rewards", []) or [])),
        }
    elif screen == "CARD_SELECTION":
        summary["selection"] = {
            "prompt": selection.get("prompt"),
            "cards": len(list(selection.get("cards", []) or [])),
            "selected_count": selection.get("selected_count"),
            "can_confirm": selection.get("can_confirm"),
        }
    elif screen == "SHOP":
        summary["shop"] = {
            "cards": len(list(shop.get("cards", []) or [])),
            "relics": len(list(shop.get("relics", []) or [])),
            "potions": len(list(shop.get("potions", []) or [])),
            "has_removal": bool(shop.get("card_removal")),
        }
    elif screen == "EVENT":
        summary["event"] = {
            "title": event.get("title"),
            "option_count": len(list(event.get("options", []) or [])),
            "in_dialogue": event.get("in_dialogue"),
        }
    elif screen == "REST":
        summary["rest"] = {
            "option_count": len(list(rest.get("options", []) or [])),
        }
    elif screen == "CHEST":
        summary["chest"] = {
            "relic_options": len(list(chest.get("relic_options", []) or [])),
            "can_proceed": chest.get("can_proceed"),
        }
    return summary


def summarize_action_details(details: list[dict[str, Any]]) -> list[str]:
    preview: list[str] = []
    for item in details[:8]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        args: list[str] = []
        if item.get("requires_index"):
            args.append("index")
        if item.get("requires_target"):
            args.append("target")
        if args:
            preview.append(f"{name}({', '.join(args)})")
        else:
            preview.append(name)
    return preview


def maybe_write_output(path_text: str, payload: dict[str, Any]) -> None:
    if not str(path_text or "").strip():
        return
    path = Path(path_text).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def backend_guidance(backend_info: dict[str, Any]) -> list[str]:
    backend_name = str(backend_info.get("backend_name", "")).strip().lower()
    backend_mode = str(backend_info.get("backend_mode", "")).strip().lower()
    base_url = str(backend_info.get("base_url", "")).strip()

    lines = [
        f"- backend: {backend_name or 'unknown'}:{backend_mode or 'unknown'}",
        f"- base_url: {base_url or 'unknown'}",
    ]

    if backend_name == "godot_upstream" and backend_mode == "native_full_run":
        lines.extend(
            [
                "- Start the upstream Godot full-run service before retrying.",
                "- Expected direct endpoints: GET /api/v2/full_run_env/state and POST /api/v2/full_run_env/step",
                "- Example: python adapters/slay_the_spire2/scripts/doctor_game_backend.py --backend godot_upstream --mode native_full_run --base-url http://127.0.0.1:15526 --dump-state",
            ]
        )
    elif backend_name == "godot_upstream":
        lines.extend(
            [
                "- Start the compatibility proxy service before retrying.",
                "- Expected proxy endpoints: /health, /state, /actions/available, /action",
                "- Example: python adapters/slay_the_spire2/scripts/doctor_game_backend.py --backend godot_upstream --mode compat_proxy --base-url http://127.0.0.1:18080",
            ]
        )
    else:
        lines.extend(
            [
                "- Start the current STS2 HTTP backend before retrying.",
                "- Expected endpoints: /health, /state, /actions/available, /action",
                "- Example: python adapters/slay_the_spire2/scripts/doctor_game_backend.py --backend http_api --base-url http://127.0.0.1:8080",
            ]
        )
    return lines


def print_failure(error_text: str, backend_info: dict[str, Any], connectivity: dict[str, Any]) -> None:
    print("")
    print("== Failure ==")
    print(error_text)
    print("")
    print("== Guidance ==")
    for line in backend_guidance(backend_info):
        print(line)
    if connectivity.get("reachable") is False:
        print(f"- TCP precheck failed for {connectivity.get('host')}:{connectivity.get('port')}")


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
        print_failure(report["error"], backend_info, connectivity)
        return 2

    try:
        client = api_layer.get_client()
        health = client.get_health()
        state = api_layer.get_game_state()
        action_details = api_layer.get_available_actions_details()
        summary = summarize_state(state)
        action_preview = summarize_action_details(action_details)
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        maybe_write_output(args.output, report)
        print_failure(report["error"], backend_info, connectivity)
        return 1

    report["status"] = "ok"
    report["health"] = health
    report["summary"] = summary
    report["action_details_count"] = len(action_details)
    report["action_preview"] = action_preview
    if args.dump_state:
        report["state"] = state

    print("")
    print("== Health ==")
    print(json.dumps(health, ensure_ascii=False, indent=2))
    print("")
    print("== Summary ==")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("")
    print("== Action Preview ==")
    print(json.dumps(action_preview, ensure_ascii=False, indent=2))

    if args.dump_state:
        print("")
        print("== State ==")
        print(json.dumps(state, ensure_ascii=False, indent=2))

    maybe_write_output(args.output, report)

    expected_screen = str(args.expect_screen or "").strip().upper()
    actual_screen = str(summary.get("screen", "")).strip().upper()
    if expected_screen and actual_screen != expected_screen:
        raise SystemExit(f"Expected screen {expected_screen}, got {summary.get('screen', 'UNKNOWN')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
