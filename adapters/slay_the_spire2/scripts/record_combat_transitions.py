from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
ACTIONABLE_COMBAT_ACTIONS = {"play_card", "end_turn"}
STATE_TRUE_RL_HINT_KEY = "_ow_true_rl_capture"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import api_layer  # noqa: E402
import skills  # noqa: E402
from runtime_layout import TRANSITION_SESSION_DIR
from capture_live_fixture import build_true_rl_capture_snapshot, write_json  # noqa: E402
from live_combat_coach import (  # noqa: E402
    build_enemy_map,
    build_hand_counter,
    build_scene_key,
    get_pending_choice,
    infer_transition_action,
    needs_user_input,
    screen_name,
    should_record_terminal_scene,
)

DEFAULT_OUTPUT_DIR = TRANSITION_SESSION_DIR


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def load_state_file(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, list):
        if not payload:
            raise ValueError(f"State file list is empty: {path}")
        payload = payload[0]
    if not isinstance(payload, dict):
        raise ValueError(f"Unsupported state payload in {path}")
    if isinstance(payload.get("state"), dict):
        return payload["state"]
    if "screen" in payload:
        return payload
    suggested_smoke_case = payload.get("suggested_smoke_case")
    if isinstance(suggested_smoke_case, dict) and isinstance(suggested_smoke_case.get("state"), dict):
        return suggested_smoke_case["state"]
    raise ValueError(f"Could not locate state object in {path}")


def build_state_identity(state: dict[str, Any]) -> dict[str, Any]:
    state_screen = screen_name(state)
    state_scene_key = build_scene_key(state)
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemy_map = build_enemy_map(state)
    encounter_signature = "__".join(
        sorted(
            str(enemy.get("name", "") or "").strip()
            for enemy in enemy_map.values()
            if str(enemy.get("name", "") or "").strip()
        )
    )
    identity = {
        "screen": state_screen,
        "scene_key": state_scene_key,
        "state_id": hashlib.sha1(state_scene_key.encode("utf-8")).hexdigest(),
        "floor": run.get("floor", state.get("floor")),
        "turn": state.get("turn"),
        "run_id": run.get("run_id"),
        "character_id": run.get("character_id"),
        "player_hp": player.get("current_hp", player.get("hp")),
        "player_block": player.get("block"),
        "player_energy": player.get("energy"),
        "enemy_count": len(enemy_map),
        "encounter_signature": encounter_signature,
    }
    return {key: value for key, value in identity.items() if value not in (None, "")}


def load_live_state() -> tuple[dict[str, Any], dict[str, Any]]:
    state = api_layer.get_game_state()
    if not isinstance(state, dict):
        raise RuntimeError("Live API returned a non-dict state payload.")

    try:
        action_details = api_layer.get_available_actions_details()
    except Exception:
        action_details = []

    return state, {
        "available_action_details": action_details if isinstance(action_details, list) else [],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Record action-boundary combat transition sessions from live STS2 gameplay "
            "or from an ordered list of captured state files."
        )
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for saved combat transition session JSON files.",
    )
    parser.add_argument(
        "--input-state",
        action="append",
        default=[],
        help="Ordered state JSON file to replay instead of using the live API. Can be repeated.",
    )
    parser.add_argument(
        "--state-dir",
        action="append",
        default=[],
        help="Directory of captured state JSON files to replay in mtime order. Can be repeated.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Fallback state directory when replay mode is used without --input-state/--state-dir.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=0.35,
        help="Live polling interval in seconds. Default: 0.35.",
    )
    parser.add_argument(
        "--idle-stop-seconds",
        type=float,
        default=0.0,
        help="Optional auto-stop after this many idle seconds in live mode. 0 disables it.",
    )
    parser.add_argument(
        "--max-transitions",
        type=int,
        default=0,
        help="Optional cap on recorded transitions. 0 means no cap.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="In replay mode, use only the latest state file after warming previous context.",
    )
    parser.add_argument(
        "--history-context",
        type=int,
        default=20,
        help="In replay mode with --latest-only, keep this many recent files as warmup context.",
    )
    parser.add_argument(
        "--replay-persist-every",
        type=int,
        default=25,
        help=(
            "Replay mode flush interval (number of files between session writes). "
            "Lower means safer crash recovery, higher means faster runs. Default: 25."
        ),
    )
    return parser.parse_args()


def create_session_payload(args: argparse.Namespace, *, mode: str) -> tuple[Path, dict[str, Any]]:
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    session_id = f"combat_transitions_{timestamp_slug()}"
    path = output_dir / f"{session_id}.json"
    payload = {
        "version": 1,
        "session_id": session_id,
        "started_at": iso_timestamp(),
        "updated_at": iso_timestamp(),
        "mode": mode,
        "settings": {
            "poll_seconds": args.poll_seconds,
            "idle_stop_seconds": args.idle_stop_seconds,
            "max_transitions": args.max_transitions,
            "latest_only": bool(args.latest_only),
            "history_context": args.history_context,
        },
        "summary": {
            "states_seen": 0,
            "actionable_states_seen": 0,
            "terminal_states_seen": 0,
            "transitions_recorded": 0,
            "combat_transitions": 0,
            "screen_transitions": {},
            "inference_sources": {},
            "detected_actions": {},
        },
        "latest_actionable_state": None,
        "latest_terminal_state": None,
        "transitions": [],
    }
    write_json(path, payload)
    return path, payload


def persist_session(path: Path, payload: dict[str, Any]) -> None:
    payload["updated_at"] = iso_timestamp()
    write_json(path, payload)


def collect_replay_files(args: argparse.Namespace) -> list[Path]:
    requested: list[Path] = []
    for raw in list(args.input_state or []):
        text = str(raw or "").strip()
        if text:
            requested.append(Path(text).resolve())
    for raw in list(args.state_dir or []):
        text = str(raw or "").strip()
        if text:
            requested.append(Path(text).resolve())
    if not requested:
        requested.append(Path(args.capture_dir).resolve())

    files: list[Path] = []
    for path in requested:
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(item.resolve() for item in path.rglob("*.json") if item.is_file()))

    deduped = sorted({str(path): path for path in files}.values(), key=lambda item: item.stat().st_mtime)
    if args.latest_only and deduped:
        context_size = max(1, int(args.history_context or 1))
        return deduped[-context_size:]
    return deduped


def _int_value(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _combat_player(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    return combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}


def build_public_transition_summary(previous_state: dict[str, Any], next_state: dict[str, Any]) -> dict[str, Any]:
    previous_screen = screen_name(previous_state)
    next_screen = screen_name(next_state)
    previous_player = _combat_player(previous_state)
    next_player = _combat_player(next_state)

    previous_turn = _int_value(previous_state.get("turn"))
    next_turn = _int_value(next_state.get("turn"))
    previous_energy = _int_value(previous_player.get("energy"))
    next_energy = _int_value(next_player.get("energy"))
    previous_block = _int_value(previous_player.get("block"))
    next_block = _int_value(next_player.get("block"))
    previous_hp = _int_value(previous_player.get("current_hp"))
    next_hp = _int_value(next_player.get("current_hp"))

    previous_hand = build_hand_counter(previous_state)
    next_hand = build_hand_counter(next_state)
    previous_enemies = build_enemy_map(previous_state)
    next_enemies = build_enemy_map(next_state)

    cards_removed = []
    cards_added = []
    for key in sorted(set(previous_hand) | set(next_hand)):
        delta = int(next_hand.get(key, 0)) - int(previous_hand.get(key, 0))
        if delta < 0:
            cards_removed.append({"card_id": key, "count": abs(delta)})
        elif delta > 0:
            cards_added.append({"card_id": key, "count": delta})

    enemy_deltas: list[dict[str, Any]] = []
    for index in sorted(set(previous_enemies) | set(next_enemies)):
        before = previous_enemies.get(index, {})
        after = next_enemies.get(index, {})
        before_hp = _int_value(before.get("current_hp"))
        after_hp = _int_value(after.get("current_hp"))
        before_block = _int_value(before.get("block"))
        after_block = _int_value(after.get("block"))
        before_alive = bool(before.get("alive", False))
        after_alive = bool(after.get("alive", False))
        if (
            before_hp == after_hp
            and before_block == after_block
            and before_alive == after_alive
            and before.get("name") == after.get("name")
        ):
            continue
        enemy_deltas.append(
            {
                "index": index,
                "name": after.get("name") or before.get("name"),
                "hp_before": before_hp,
                "hp_after": after_hp,
                "block_before": before_block,
                "block_after": after_block,
                "alive_before": before_alive,
                "alive_after": after_alive,
            }
        )

    screen_transition = f"{previous_screen}->{next_screen}"
    turn_advanced = bool(
        previous_screen == "COMBAT"
        and next_screen == "COMBAT"
        and isinstance(previous_turn, int)
        and isinstance(next_turn, int)
        and next_turn > previous_turn
    )
    same_turn = bool(
        previous_screen == "COMBAT"
        and next_screen == "COMBAT"
        and isinstance(previous_turn, int)
        and isinstance(next_turn, int)
        and next_turn == previous_turn
    )

    return {
        "screen_transition": screen_transition,
        "previous_turn": previous_turn,
        "next_turn": next_turn,
        "turn_advanced": turn_advanced,
        "same_turn": same_turn,
        "player_delta": {
            "hp_before": previous_hp,
            "hp_after": next_hp,
            "block_before": previous_block,
            "block_after": next_block,
            "energy_before": previous_energy,
            "energy_after": next_energy,
            "hp_delta": (None if previous_hp is None or next_hp is None else next_hp - previous_hp),
            "block_delta": (None if previous_block is None or next_block is None else next_block - previous_block),
            "energy_delta": (None if previous_energy is None or next_energy is None else next_energy - previous_energy),
        },
        "hand_delta": {
            "cards_removed": cards_removed,
            "cards_added": cards_added,
        },
        "enemy_deltas": enemy_deltas,
        "state_changed": bool(
            screen_transition != f"{previous_screen}->{previous_screen}"
            or cards_removed
            or cards_added
            or enemy_deltas
            or previous_turn != next_turn
            or previous_energy != next_energy
            or previous_block != next_block
            or previous_hp != next_hp
        ),
    }


def build_transition_metadata(previous_state: dict[str, Any], next_state: dict[str, Any]) -> dict[str, Any]:
    previous_snapshot = build_true_rl_capture_snapshot(previous_state)
    next_snapshot = build_true_rl_capture_snapshot(next_state)
    previous_bundle = skills.query_combat_rl_state(request_state=copy.deepcopy(previous_state))
    next_bundle = skills.query_combat_rl_state(request_state=copy.deepcopy(next_state))
    previous_candidates = list(previous_bundle.get("candidates", []) or []) if isinstance(previous_bundle, dict) else []
    next_candidates = list(next_bundle.get("candidates", []) or []) if isinstance(next_bundle, dict) else []

    previous_scene_key = build_scene_key(previous_state)
    next_scene_key = build_scene_key(next_state)
    previous_identity = build_state_identity(previous_state)
    next_identity = build_state_identity(next_state)

    metadata = {
        "previous_scene_key": previous_scene_key,
        "next_scene_key": next_scene_key,
        "previous_state_hash": hashlib.sha1(previous_scene_key.encode("utf-8")).hexdigest(),
        "next_state_hash": hashlib.sha1(next_scene_key.encode("utf-8")).hexdigest(),
        "previous_state_identity": previous_identity,
        "next_state_identity": next_identity,
        "previous_candidate_count": len(previous_candidates),
        "next_candidate_count": len(next_candidates),
        "previous_candidate_ids": [
            str(candidate.get("candidate_id", "") or "")
            for candidate in previous_candidates
            if isinstance(candidate, dict) and str(candidate.get("candidate_id", "") or "")
        ],
        "next_candidate_ids": [
            str(candidate.get("candidate_id", "") or "")
            for candidate in next_candidates
            if isinstance(candidate, dict) and str(candidate.get("candidate_id", "") or "")
        ],
        "previous_true_rl_bundle": previous_snapshot,
        "next_true_rl_bundle": next_snapshot,
        "previous_state_hint_present": isinstance(previous_state.get(STATE_TRUE_RL_HINT_KEY), dict),
        "next_state_hint_present": isinstance(next_state.get(STATE_TRUE_RL_HINT_KEY), dict),
    }
    return metadata


def update_counter(mapping: dict[str, Any], key: str) -> None:
    normalized = str(key or "unknown").strip() or "unknown"
    mapping[normalized] = int(mapping.get(normalized, 0) or 0) + 1


def append_transition(
    session_payload: dict[str, Any],
    *,
    previous_state: dict[str, Any],
    next_state: dict[str, Any],
    previous_pending_choice: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    transition_summary = build_public_transition_summary(previous_state, next_state)
    if not transition_summary.get("state_changed"):
        return None

    inference = infer_transition_action(
        previous_state,
        next_state,
        previous_pending_choice=previous_pending_choice,
    )
    metadata = build_transition_metadata(previous_state, next_state)
    transition_index = int(session_payload.get("summary", {}).get("transitions_recorded", 0) or 0) + 1
    transition_seed = {
        "session_id": session_payload.get("session_id"),
        "transition_index": transition_index,
        "previous_state_hash": metadata.get("previous_state_hash"),
        "next_state_hash": metadata.get("next_state_hash"),
        "action_name": inference.get("action_name"),
        "candidate_id": inference.get("candidate_id"),
    }
    transition_id = hashlib.sha1(
        json.dumps(transition_seed, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    record = {
        "transition_index": transition_index,
        "transition_id": transition_id,
        "detected_at": iso_timestamp(),
        "previous_screen": screen_name(previous_state),
        "next_screen": screen_name(next_state),
        "transition_summary": transition_summary,
        "inferred_action": inference,
        "metadata": metadata,
        "before_state": previous_state,
        "after_state": next_state,
    }
    session_payload["transitions"].append(record)

    summary = session_payload.get("summary", {})
    summary["transitions_recorded"] = transition_index
    update_counter(summary["screen_transitions"], transition_summary.get("screen_transition", "unknown"))
    update_counter(summary["inference_sources"], str(inference.get("source", "unknown")))
    if str(record.get("previous_screen", "")) == "COMBAT":
        summary["combat_transitions"] = int(summary.get("combat_transitions", 0) or 0) + 1
    action_name = str(inference.get("action_name", "") or "unknown")
    update_counter(summary["detected_actions"], action_name)
    return record


def process_state(
    session_payload: dict[str, Any],
    *,
    state: dict[str, Any],
    live_meta: dict[str, Any] | None,
    last_actionable_state: dict[str, Any] | None,
    last_actionable_pending_choice: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    summary = session_payload.get("summary", {})
    summary["states_seen"] = int(summary.get("states_seen", 0) or 0) + 1

    pending_choice = get_pending_choice(state)
    actionable = needs_user_input(
        state,
        live_meta=live_meta,
        pending_choice=pending_choice,
        only_combat=False,
    )
    terminal_scene = should_record_terminal_scene(state)
    if not actionable and not terminal_scene:
        return last_actionable_state, last_actionable_pending_choice, None

    if actionable:
        summary["actionable_states_seen"] = int(summary.get("actionable_states_seen", 0) or 0) + 1
    if terminal_scene:
        summary["terminal_states_seen"] = int(summary.get("terminal_states_seen", 0) or 0) + 1
    if isinstance(last_actionable_state, dict):
        record = append_transition(
            session_payload,
            previous_state=last_actionable_state,
            next_state=state,
            previous_pending_choice=last_actionable_pending_choice,
        )
    else:
        record = None

    state_snapshot = {
        "captured_at": iso_timestamp(),
        "screen": screen_name(state),
        "state_identity": build_state_identity(state),
        "scene_key": build_scene_key(state, live_meta=live_meta, pending_choice=pending_choice),
        "true_rl_bundle": build_true_rl_capture_snapshot(state),
    }
    if actionable:
        session_payload["latest_actionable_state"] = state_snapshot
    if terminal_scene:
        session_payload["latest_terminal_state"] = state_snapshot
        return None, None, record
    return copy.deepcopy(state), copy.deepcopy(pending_choice) if isinstance(pending_choice, dict) else None, record


def run_replay(args: argparse.Namespace, session_path: Path, session_payload: dict[str, Any]) -> int:
    files = collect_replay_files(args)
    if not files:
        raise FileNotFoundError("No replay state files found.")

    last_actionable_state: dict[str, Any] | None = None
    last_actionable_pending_choice: dict[str, Any] | None = None
    total_files = len(files)
    persist_every = max(1, int(args.replay_persist_every or 1))
    progress_every = max(50, persist_every)
    started_at = time.time()

    for index, file_path in enumerate(files, start=1):
        state = load_state_file(file_path)
        last_actionable_state, last_actionable_pending_choice, _ = process_state(
            session_payload,
            state=state,
            live_meta=None,
            last_actionable_state=last_actionable_state,
            last_actionable_pending_choice=last_actionable_pending_choice,
        )
        if index % persist_every == 0:
            persist_session(session_path, session_payload)
        if index % progress_every == 0:
            elapsed_seconds = max(0.001, time.time() - started_at)
            throughput = float(index) / elapsed_seconds
            print(
                f"[replay] progress {index}/{total_files} files "
                f"transitions={session_payload['summary']['transitions_recorded']} "
                f"speed={throughput:.2f} files/s",
                flush=True,
            )
        max_transitions = int(args.max_transitions or 0)
        if max_transitions > 0 and int(session_payload["summary"].get("transitions_recorded", 0) or 0) >= max_transitions:
            break

    persist_session(session_path, session_payload)
    print(f"Replay states seen: {session_payload['summary']['states_seen']}")
    print(f"Transitions recorded: {session_payload['summary']['transitions_recorded']}")
    print(f"Session: {session_path}")
    return 0


def run_live(args: argparse.Namespace, session_path: Path, session_payload: dict[str, Any]) -> int:
    last_actionable_state: dict[str, Any] | None = None
    last_actionable_pending_choice: dict[str, Any] | None = None
    idle_started_at = time.time()

    print("Recording live combat transitions. Stop with Ctrl+C.")
    print(f"Session: {session_path}")

    try:
        while True:
            state, live_meta = load_live_state()
            previous_count = int(session_payload["summary"].get("transitions_recorded", 0) or 0)
            last_actionable_state, last_actionable_pending_choice, record = process_state(
                session_payload,
                state=state,
                live_meta=live_meta,
                last_actionable_state=last_actionable_state,
                last_actionable_pending_choice=last_actionable_pending_choice,
            )
            current_count = int(session_payload["summary"].get("transitions_recorded", 0) or 0)
            if current_count > previous_count and isinstance(record, dict):
                inferred = record.get("inferred_action", {}) if isinstance(record.get("inferred_action"), dict) else {}
                print(
                    f"[{record['detected_at']}] transition #{record['transition_index']} "
                    f"{record['previous_screen']} -> {record['next_screen']} "
                    f"action={inferred.get('action_name', 'unknown')}"
                )
                idle_started_at = time.time()
            persist_session(session_path, session_payload)

            max_transitions = int(args.max_transitions or 0)
            if max_transitions > 0 and current_count >= max_transitions:
                break

            idle_stop_seconds = float(args.idle_stop_seconds or 0.0)
            if idle_stop_seconds > 0 and (time.time() - idle_started_at) >= idle_stop_seconds:
                break

            time.sleep(max(0.2, float(args.poll_seconds)))
    except KeyboardInterrupt:
        pass

    print(f"Live states seen: {session_payload['summary']['states_seen']}")
    print(f"Transitions recorded: {session_payload['summary']['transitions_recorded']}")
    print(f"Session: {session_path}")
    return 0


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    explicit_replay = bool(args.input_state or args.state_dir)
    api_ready = False
    if not explicit_replay:
        try:
            api_ready = bool(api_layer.check_api_available())
        except Exception:
            api_ready = False
    mode = "replay" if explicit_replay or not api_ready else "live"
    session_path, session_payload = create_session_payload(args, mode=mode)
    persist_session(session_path, session_payload)
    if mode == "replay":
        return run_replay(args, session_path, session_payload)
    return run_live(args, session_path, session_payload)


if __name__ == "__main__":
    raise SystemExit(main())
