from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import api_layer  # noqa: E402
import layer0_api  # noqa: E402


PILE_FIELD_CANDIDATES = (
    "run.draw_pile",
    "run.discard_pile",
    "run.exhaust_pile",
    "combat.draw_pile",
    "combat.discard_pile",
    "combat.exhaust_pile",
    "player.draw_pile",
    "player.discard_pile",
    "player.exhaust_pile",
)

PILE_COUNT_FIELD_CANDIDATES = (
    "run.draw_pile_count",
    "run.discard_pile_count",
    "run.exhaust_pile_count",
    "combat.draw_pile_count",
    "combat.discard_pile_count",
    "combat.exhaust_pile_count",
    "player.draw_pile_count",
    "player.discard_pile_count",
    "player.exhaust_pile_count",
)

RNG_KEYWORDS = ("rng", "seed", "random")
PILE_KEYWORDS = ("draw_pile", "discard_pile", "exhaust_pile")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Audit whether the current STS2 API / capture payload exposes native combat "
            "pile identities, RNG context, and action-level event boundaries."
        )
    )
    parser.add_argument(
        "--state-file",
        default="",
        help="Optional local JSON state or captured fixture. If omitted, read from the live API.",
    )
    parser.add_argument(
        "--index",
        type=int,
        default=0,
        help="When --state-file points to a JSON list, choose which item to inspect. Default is 0.",
    )
    parser.add_argument(
        "--listen-seconds",
        type=float,
        default=0.0,
        help="Optionally listen to /events/stream for this many seconds and summarize the event surface.",
    )
    parser.add_argument(
        "--event-limit",
        type=int,
        default=50,
        help="Max number of events to record when listening. Default is 50.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional output JSON path for the audit report.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def unwrap_state(payload: Any, index: int = 0) -> dict[str, Any]:
    if isinstance(payload, list):
        if not payload:
            return {}
        if index < 0 or index >= len(payload):
            return {}
        payload = payload[index]

    if not isinstance(payload, dict):
        return {}
    if isinstance(payload.get("state"), dict):
        return payload["state"]
    return payload


def _get_by_path(payload: dict[str, Any], dotted_path: str) -> Any:
    current: Any = payload
    for token in dotted_path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(token)
    return current


def _collect_matching_paths(payload: Any, keywords: tuple[str, ...], prefix: str = "") -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    lowered_keywords = tuple(str(keyword).lower() for keyword in keywords)

    if isinstance(payload, dict):
        for key, value in payload.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            normalized = str(key).lower()
            if any(keyword in normalized for keyword in lowered_keywords):
                matches.append(
                    {
                        "path": path,
                        "value_type": type(value).__name__,
                        "nonempty": value not in (None, "", [], {}),
                    }
                )
            matches.extend(_collect_matching_paths(value, keywords, path))
        return matches

    if isinstance(payload, list):
        for index, value in enumerate(payload):
            path = f"{prefix}[{index}]"
            matches.extend(_collect_matching_paths(value, keywords, path))
    return matches


def _looks_like_card_list(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    first = value[0]
    if not isinstance(first, dict):
        return False
    return any(key in first for key in ("card_id", "id", "name"))


def _summarize_pile_fields(state: dict[str, Any]) -> dict[str, Any]:
    pile_fields: list[dict[str, Any]] = []
    native_identity_present = False
    for path in PILE_FIELD_CANDIDATES:
        value = _get_by_path(state, path)
        field_summary = {
            "path": path,
            "present": value is not None,
            "value_type": type(value).__name__ if value is not None else "NoneType",
            "nonempty": value not in (None, "", [], {}),
            "card_like_list": _looks_like_card_list(value),
        }
        if field_summary["card_like_list"]:
            native_identity_present = True
        pile_fields.append(field_summary)

    pile_count_fields: list[dict[str, Any]] = []
    native_counts_present = False
    for path in PILE_COUNT_FIELD_CANDIDATES:
        value = _get_by_path(state, path)
        present = isinstance(value, int)
        if present:
            native_counts_present = True
        pile_count_fields.append(
            {
                "path": path,
                "present": value is not None,
                "is_int": present,
                "value": value,
            }
        )

    return {
        "native_pile_identity_available": native_identity_present,
        "native_pile_count_available": native_counts_present,
        "pile_fields": pile_fields,
        "pile_count_fields": pile_count_fields,
    }


def _summarize_rng_fields(state: dict[str, Any]) -> dict[str, Any]:
    matches = _collect_matching_paths(state, RNG_KEYWORDS)
    return {
        "rng_context_available": any(bool(item.get("nonempty")) for item in matches),
        "matching_paths": matches[:80],
    }


def _summarize_state_surface(state: dict[str, Any]) -> dict[str, Any]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    return {
        "screen": str(state.get("screen", "UNKNOWN") or "UNKNOWN").upper(),
        "floor": run.get("floor", state.get("floor")),
        "turn": state.get("turn"),
        "run_id": state.get("run_id"),
        "available_actions": list(state.get("available_actions", []) or []),
        "enemy_count_raw": len(enemies),
        "hand_count_raw": len(hand),
        "top_level_keys": sorted(str(key) for key in state.keys()),
    }


def _summarize_events(listen_seconds: float, event_limit: int) -> dict[str, Any]:
    if listen_seconds <= 0:
        return {
            "enabled": False,
            "events_captured": 0,
            "distinct_event_names": [],
            "action_boundary_signal_present": False,
            "rng_signal_present": False,
            "pile_signal_present": False,
            "events": [],
        }

    deadline = time.monotonic() + max(0.1, float(listen_seconds))
    events: list[dict[str, Any]] = []
    distinct_names: list[str] = []
    action_boundary_signal_present = False
    rng_signal_present = False
    pile_signal_present = False

    try:
        client = layer0_api.get_client()
        for event in client.iter_events(deadline=deadline):
            if len(events) >= max(1, int(event_limit)):
                break

            event_name = str(event.get("event", "") or "").strip()
            if event_name and event_name not in distinct_names:
                distinct_names.append(event_name)

            data = event.get("data")
            payload_keys = sorted(str(key) for key in data.keys()) if isinstance(data, dict) else []
            keyword_matches = _collect_matching_paths(data, RNG_KEYWORDS + PILE_KEYWORDS) if isinstance(data, (dict, list)) else []

            normalized_event_name = event_name.lower()
            if any(token in normalized_event_name for token in ("action", "state", "turn", "combat", "choice")):
                action_boundary_signal_present = True
            if any("rng" in str(item.get("path", "")).lower() or "seed" in str(item.get("path", "")).lower() for item in keyword_matches):
                rng_signal_present = True
            if any(any(token in str(item.get("path", "")).lower() for token in PILE_KEYWORDS) for item in keyword_matches):
                pile_signal_present = True

            events.append(
                {
                    "event": event_name or "message",
                    "data_type": type(data).__name__,
                    "payload_keys": payload_keys[:30],
                    "keyword_matches": keyword_matches[:20],
                }
            )

            if time.monotonic() >= deadline:
                break
    except Exception as error:
        return {
            "enabled": True,
            "events_captured": 0,
            "distinct_event_names": [],
            "action_boundary_signal_present": False,
            "rng_signal_present": False,
            "pile_signal_present": False,
            "events": [],
            "error": f"{error.__class__.__name__}: {error}",
        }

    return {
        "enabled": True,
        "events_captured": len(events),
        "distinct_event_names": distinct_names,
        "action_boundary_signal_present": action_boundary_signal_present,
        "rng_signal_present": rng_signal_present,
        "pile_signal_present": pile_signal_present,
        "events": events,
    }


def build_report(state: dict[str, Any], *, source: str, listen_seconds: float, event_limit: int) -> dict[str, Any]:
    state_surface = _summarize_state_surface(state)
    pile_report = _summarize_pile_fields(state)
    rng_report = _summarize_rng_fields(state)
    pile_keyword_matches = _collect_matching_paths(state, PILE_KEYWORDS)
    events_report = _summarize_events(listen_seconds, event_limit)

    decisions = {
        "native_pile_identity_available": bool(pile_report.get("native_pile_identity_available")),
        "native_pile_count_available": bool(pile_report.get("native_pile_count_available")),
        "rng_context_available": bool(rng_report.get("rng_context_available")),
        "event_stream_has_action_boundary_signal": bool(events_report.get("action_boundary_signal_present")),
        "event_stream_has_rng_signal": bool(events_report.get("rng_signal_present")),
        "event_stream_has_pile_signal": bool(events_report.get("pile_signal_present")),
    }

    decisions["native_state_ready_for_search"] = all(
        (
            decisions["native_pile_identity_available"],
            decisions["rng_context_available"],
        )
    )

    required_backend_fields = {
        "state_required": [
            "combat.draw_pile[] with native card identity",
            "combat.discard_pile[] with native card identity",
            "combat.exhaust_pile[] with native card identity",
            "combat.rng.seed or equivalent deterministic RNG context",
            "combat.rng.step / counter or equivalent replay pointer",
        ],
        "event_stream_required": [
            "post_action or state_committed event",
            "turn_start / turn_end event or equivalent phase boundary",
            "payload field that lets capture align action->state transitions",
        ],
    }

    gaps: list[str] = []
    if not decisions["native_pile_identity_available"]:
        gaps.append("missing_native_pile_identities")
    if not decisions["rng_context_available"]:
        gaps.append("missing_rng_context")
    if events_report.get("enabled") and not decisions["event_stream_has_action_boundary_signal"]:
        gaps.append("missing_event_boundary_signal")

    return {
        "source": source,
        "state_surface": state_surface,
        "pile_report": pile_report,
        "rng_report": rng_report,
        "pile_keyword_matches": pile_keyword_matches[:80],
        "events_report": events_report,
        "decisions": decisions,
        "gaps": gaps,
        "required_backend_fields": required_backend_fields,
    }


def print_summary(report: dict[str, Any]) -> None:
    surface = report.get("state_surface", {}) if isinstance(report.get("state_surface"), dict) else {}
    decisions = report.get("decisions", {}) if isinstance(report.get("decisions"), dict) else {}
    gaps = list(report.get("gaps", []) or [])
    print(f"Source: {report.get('source', 'unknown')}")
    print(
        "Scene: "
        f"screen={surface.get('screen', '?')} "
        f"floor={surface.get('floor', '?')} "
        f"turn={surface.get('turn', '?')} "
        f"hand={surface.get('hand_count_raw', '?')} "
        f"enemies={surface.get('enemy_count_raw', '?')}"
    )
    print(
        "Native fields: "
        f"pile_identities={bool(decisions.get('native_pile_identity_available'))} "
        f"pile_counts={bool(decisions.get('native_pile_count_available'))} "
        f"rng={bool(decisions.get('rng_context_available'))}"
    )
    print(
        "Event stream: "
        f"action_boundary={bool(decisions.get('event_stream_has_action_boundary_signal'))} "
        f"rng_signal={bool(decisions.get('event_stream_has_rng_signal'))} "
        f"pile_signal={bool(decisions.get('event_stream_has_pile_signal'))}"
    )
    print(f"Search-ready native state: {bool(decisions.get('native_state_ready_for_search'))}")
    if gaps:
        print("Gaps:")
        for gap in gaps:
            print(f"  - {gap}")


def main() -> int:
    args = parse_args()

    if args.state_file:
        source_path = Path(args.state_file).resolve()
        payload = load_json(source_path)
        state = unwrap_state(payload, index=int(args.index))
        source = f"state_file:{source_path}"
    else:
        state = api_layer.get_game_state()
        source = "live_api:/state"

    if not isinstance(state, dict) or not state:
        raise RuntimeError("Could not load a valid state payload for audit.")

    report = build_report(
        state,
        source=source,
        listen_seconds=float(args.listen_seconds or 0.0),
        event_limit=int(args.event_limit or 50),
    )

    if args.output:
        output_path = Path(args.output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")
        print(f"JSON: {output_path}")

    print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
