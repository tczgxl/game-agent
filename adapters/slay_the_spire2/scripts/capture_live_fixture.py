from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_OUTPUT_DIR = ADAPTER_DIR / "fixtures" / "captured"
DEFAULT_SMOKE_FILE = ADAPTER_DIR / "fixtures" / "fast_decision_smoke.json"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import api_layer  # noqa: E402
import skills  # noqa: E402


FAST_PATH_SUPPORTED_SCREENS = {"EVENT", "MAP", "COMBAT"}
STATE_TRUE_RL_HINT_KEY = "_ow_true_rl_capture"
BUILDER_BY_SCREEN = {
    "EVENT": "_build_event_fast_decision",
    "MAP": "_build_map_fast_decision",
    "COMBAT": "_build_combat_fast_decision",
    "REWARD": "_build_reward_fast_decision",
    "CARD_SELECTION": "_build_selection_fast_decision",
}
DEFAULT_USER_TEXT_BY_SCREEN = {
    "EVENT": "which option",
    "MAP": "which path",
    "COMBAT": "what should i play",
    "REWARD": "which reward",
    "CARD_SELECTION": "which card",
}
BUILDER_EXPECT_KEYS = ("type", "action_name", "option_index", "card_index", "target_index")
FAST_META_EXPECT_KEYS = ("screen", "decision_type", "action_name", "option_index", "card_index", "target_index")


def slugify(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value or "").strip())
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "captured_state"


def normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "_", "-", "/", "\\", ":", ",", ".", "!", "?", "+", "(", ")", "[", "]"):
        text = text.replace(token, "")
    return text


def timestamp_now() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def build_default_name(screen: str) -> str:
    return f"{screen.lower()}_{timestamp_now()}"


def build_default_output_path(name: str) -> Path:
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return DEFAULT_OUTPUT_DIR / f"{slugify(name)}.json"


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8-sig") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temp_path.replace(path)


def parse_tag_values(values: list[str] | None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for raw_value in list(values or []):
        for part in re.split(r"[,;|]+", str(raw_value or "")):
            tag = slugify(part).lower()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            tags.append(tag)
    return tags


def summarize_generic_scene(state: dict[str, Any]) -> dict[str, Any]:
    screen = str(state.get("screen", "UNKNOWN")).upper()
    available_actions = [
        str(item).strip()
        for item in list(state.get("available_actions", []) or [])
        if str(item).strip()
    ]
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    summary = {
        "screen": screen,
        "floor": run.get("floor", state.get("floor")),
        "turn": state.get("turn"),
        "available_action_count": len(available_actions),
        "available_actions": available_actions,
    }
    return {key: value for key, value in summary.items() if value not in (None, [], "")}


def _pressure_bucket(incoming_damage: int) -> str:
    if incoming_damage <= 0:
        return "none"
    if incoming_damage <= 6:
        return "low"
    if incoming_damage <= 14:
        return "medium"
    return "high"


def build_combat_capture_summary(state: dict[str, Any]) -> dict[str, Any]:
    rl_state = skills.query_combat_rl_state(request_state=copy.deepcopy(state))
    if not isinstance(rl_state, dict):
        return {}

    observation = dict(rl_state.get("observation", {}) or {})
    scalars = dict(observation.get("scalars", {}) or {})
    player = dict(observation.get("player", {}) or {})
    enemies = [enemy for enemy in list(observation.get("enemies", []) or []) if isinstance(enemy, dict)]
    piles = dict(observation.get("piles", {}) or {})
    relics = dict(observation.get("relics", {}) or {})
    enemy_names = [str(enemy.get("name", "") or "").strip() for enemy in enemies if str(enemy.get("name", "")).strip()]
    encounter_signature = "__".join(slugify(name).lower() for name in sorted(enemy_names)) or "unknown_encounter"

    summary = {
        "screen": "COMBAT",
        "floor": scalars.get("floor"),
        "turn": scalars.get("turn"),
        "player_current_hp": scalars.get("player_current_hp"),
        "player_max_hp": scalars.get("player_max_hp"),
        "player_block": scalars.get("player_block"),
        "player_energy": scalars.get("player_energy"),
        "player_max_energy": scalars.get("player_max_energy", player.get("max_energy")),
        "incoming_damage": scalars.get("incoming_damage"),
        "visible_unblocked_gap": scalars.get("visible_unblocked_gap"),
        "attacker_count": scalars.get("attacker_count"),
        "enemy_count": scalars.get("enemy_count"),
        "enemy_names": enemy_names,
        "encounter_signature": encounter_signature,
        "hand_count": scalars.get("hand_count"),
        "playable_count": scalars.get("playable_count"),
        "candidate_count": len(list(rl_state.get("candidates", []) or [])),
        "relic_count": scalars.get("relic_count", relics.get("count")),
        "draw_pile_count": scalars.get("draw_pile_count", piles.get("draw_count")),
        "discard_pile_count": scalars.get("discard_pile_count", piles.get("discard_count")),
        "exhaust_pile_count": scalars.get("exhaust_pile_count", piles.get("exhaust_count")),
        "player_power_count": scalars.get("player_power_count"),
        "enemy_power_count_total": scalars.get("enemy_power_count_total"),
        "player_buff_count": scalars.get("player_buff_count"),
        "player_debuff_count": scalars.get("player_debuff_count"),
        "enemy_buff_count_total": scalars.get("enemy_buff_count_total"),
        "enemy_debuff_count_total": scalars.get("enemy_debuff_count_total"),
        "pressure_bucket": _pressure_bucket(int(scalars.get("incoming_damage", 0) or 0)),
    }
    return {key: value for key, value in summary.items() if value not in (None, [], "")}


def _compact_true_rl_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(bundle, dict):
        return {}

    identity = dict(bundle.get("identity", {}) or {})
    readiness = dict(bundle.get("readiness", {}) or {})
    piles = dict(bundle.get("piles", {}) or {})
    compact = {
        "schema_version": str(bundle.get("schema_version", "") or ""),
        "identity": {
            key: identity.get(key)
            for key in ("run_id", "floor", "turn", "character_id", "screen", "encounter_signature")
            if identity.get(key) not in (None, "", [])
        },
        "readiness": readiness,
        "piles": {
            "draw_count": piles.get("draw_count"),
            "discard_count": piles.get("discard_count"),
            "exhaust_count": piles.get("exhaust_count"),
            "draw_cards": list(piles.get("draw_cards", []) or []),
            "discard_cards": list(piles.get("discard_cards", []) or []),
            "exhaust_cards": list(piles.get("exhaust_cards", []) or []),
            "source": str(piles.get("source", "") or ""),
            "exact": bool(piles.get("exact", False)),
            "cold_start": bool(piles.get("cold_start", False)),
            "history_depth": piles.get("history_depth"),
            "notes": list(piles.get("notes", []) or []),
        },
        "candidate_count": len(list(bundle.get("action_candidates", []) or [])),
    }
    return {
        key: value
        for key, value in compact.items()
        if value not in (None, "", []) and not (key == "identity" and not value)
    }


def build_true_rl_capture_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
        return {}

    bundle = skills.query_true_rl_combat_bundle(request_state=copy.deepcopy(state))
    if not isinstance(bundle, dict) or not bundle or bundle.get("available") is False:
        return {}
    return _compact_true_rl_bundle(bundle)


def infer_capture_tags(state: dict[str, Any], scene_summary: dict[str, Any], combat_summary: dict[str, Any]) -> list[str]:
    screen = str(state.get("screen", "UNKNOWN")).upper()
    tags: list[str] = [slugify(screen).lower(), f"screen_{slugify(screen).lower()}"]

    if screen == "COMBAT":
        tags.append("combat")
        encounter_signature = str(combat_summary.get("encounter_signature", "") or "").strip()
        if encounter_signature:
            tags.append(f"encounter_{encounter_signature}")

        enemy_names = [slugify(name).lower() for name in list(combat_summary.get("enemy_names", []) or []) if slugify(name)]
        for enemy_name in enemy_names[:4]:
            tags.append(f"enemy_{enemy_name}")

        enemy_count = int(combat_summary.get("enemy_count", 0) or 0)
        incoming_damage = int(combat_summary.get("incoming_damage", 0) or 0)
        player_power_count = int(combat_summary.get("player_power_count", 0) or 0)
        enemy_power_count_total = int(combat_summary.get("enemy_power_count_total", 0) or 0)
        pile_total = (
            int(combat_summary.get("draw_pile_count", 0) or 0)
            + int(combat_summary.get("discard_pile_count", 0) or 0)
            + int(combat_summary.get("exhaust_pile_count", 0) or 0)
        )

        tags.append("multi_enemy" if enemy_count > 1 else "single_enemy")
        tags.append(f"pressure_{combat_summary.get('pressure_bucket', _pressure_bucket(incoming_damage))}")
        if player_power_count > 0 or enemy_power_count_total > 0:
            tags.append("powers_present")
        if pile_total > 0:
            tags.append("piles_present")
        if int(combat_summary.get("relic_count", 0) or 0) > 0:
            tags.append("relics_present")

    deduped: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        normalized = slugify(tag).lower()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped


def load_state_from_file(path: Path, index: int = 0) -> dict[str, Any]:
    payload = load_json(path)

    if isinstance(payload, list):
        if not payload:
            raise ValueError("State file list is empty.")
        if index < 0 or index >= len(payload):
            raise IndexError(f"Index {index} is out of range for {path}.")
        payload = payload[index]

    if not isinstance(payload, dict):
        raise ValueError("State file must contain a dict or a list of dicts.")

    if isinstance(payload.get("state"), dict):
        return payload["state"]

    if "screen" in payload:
        return payload

    raise ValueError("Could not find a state object in the given file.")


def collect_live_state() -> tuple[dict[str, Any], dict[str, Any]]:
    metadata: dict[str, Any] = {
        "api_health_ready": None,
        "api_health_check_error": None,
        "action_details_error": None,
    }

    try:
        metadata["api_health_ready"] = api_layer.check_api_available()
    except Exception as error:  # pragma: no cover - defensive
        metadata["api_health_check_error"] = str(error)

    state = api_layer.get_game_state()
    if not isinstance(state, dict):
        raise RuntimeError("Live API returned a non-dict state payload.")

    try:
        action_details = api_layer.get_available_actions_details()
    except Exception as error:
        action_details = []
        metadata["action_details_error"] = str(error)

    metadata["available_action_details"] = action_details if isinstance(action_details, list) else []
    return state, metadata


def build_smoke_case_template(name: str, screen: str, state: dict[str, Any]) -> dict[str, Any]:
    smoke_case: dict[str, Any] = {
        "name": slugify(name),
        "builder": BUILDER_BY_SCREEN.get(screen, ""),
        "builder_expect": {},
        "user_text": DEFAULT_USER_TEXT_BY_SCREEN.get(screen, "what now"),
        "state": state,
    }

    if screen in FAST_PATH_SUPPORTED_SCREENS:
        smoke_case["fast_path_expect"] = {
            "meta": {
                "screen": screen,
            },
            "reply_nonempty": True,
        }
    else:
        smoke_case["fast_path_expect"] = None

    return smoke_case


def filter_expected_fields(payload: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in keys:
        value = payload.get(key)
        if value is not None:
            result[key] = value
    return result


def patch_skills_state(state: dict[str, Any], action_details: list[dict[str, Any]] | None) -> tuple[Any, Any]:
    state_copy = copy.deepcopy(state)
    details_copy = copy.deepcopy(action_details or [])
    original_get_game_state = skills.api_layer.get_game_state
    original_get_available_actions_details = skills.api_layer.get_available_actions_details
    skills.api_layer.get_game_state = lambda: copy.deepcopy(state_copy)
    skills.api_layer.get_available_actions_details = lambda: copy.deepcopy(details_copy)
    return original_get_game_state, original_get_available_actions_details


def restore_skills_state(original_get_game_state: Any, original_get_available_actions_details: Any) -> None:
    skills.api_layer.get_game_state = original_get_game_state
    skills.api_layer.get_available_actions_details = original_get_available_actions_details


def freeze_smoke_case_outputs(
    smoke_case: dict[str, Any],
    *,
    action_details: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    issues: list[str] = []
    case = copy.deepcopy(smoke_case)
    state = case["state"]
    original_get_game_state, original_get_available_actions_details = patch_skills_state(state, action_details)

    try:
        builder_name = str(case.get("builder", "")).strip()
        if builder_name:
            builder = getattr(skills, builder_name, None)
            if not callable(builder):
                issues.append(f"Missing builder: {builder_name}")
            else:
                builder_result = builder(copy.deepcopy(state))
                if isinstance(builder_result, dict):
                    case["builder_expect"] = filter_expected_fields(builder_result, BUILDER_EXPECT_KEYS)
                else:
                    issues.append(f"Builder returned {type(builder_result).__name__} instead of dict.")

        fast_expect = case.get("fast_path_expect")
        if isinstance(fast_expect, dict):
            response = skills.try_fast_response(
                user_text=str(case.get("user_text", "")),
                interaction_mode=str(case.get("interaction_mode", "advisor")),
                action_permission=str(case.get("action_permission", "analysis_only")),
            )
            if isinstance(response, dict):
                meta = response.get("meta", {}) if isinstance(response.get("meta"), dict) else {}
                case["fast_path_expect"] = {
                    "meta": filter_expected_fields(meta, FAST_META_EXPECT_KEYS),
                    "reply_nonempty": bool(str(response.get("reply", "")).strip()),
                }
            else:
                issues.append("try_fast_response returned no result for this captured scene.")
    finally:
        restore_skills_state(original_get_game_state, original_get_available_actions_details)

    return case, issues


def append_smoke_case(
    smoke_case: dict[str, Any],
    *,
    smoke_file: Path,
    replace_existing: bool,
) -> str:
    payload = []
    if smoke_file.exists():
        payload = load_json(smoke_file)
        if not isinstance(payload, list):
            raise ValueError(f"Smoke file {smoke_file} must contain a JSON list.")

    case_name = str(smoke_case.get("name", "")).strip()
    existing_indexes = [
        index
        for index, item in enumerate(payload)
        if isinstance(item, dict) and str(item.get("name", "")).strip() == case_name
    ]

    if existing_indexes and not replace_existing:
        raise ValueError(
            f"Smoke file already contains a case named '{case_name}'. "
            "Use --replace-existing to overwrite it."
        )

    if existing_indexes:
        payload = [
            item
            for item in payload
            if not (isinstance(item, dict) and str(item.get("name", "")).strip() == case_name)
        ]
        action = "replaced"
    else:
        action = "appended"

    payload.append(smoke_case)
    write_json(smoke_file, payload)
    return action


def build_capture_payload(
    *,
    name: str,
    state: dict[str, Any],
    source: str,
    source_file: str = "",
    live_meta: dict[str, Any] | None = None,
    suggested_smoke_case: dict[str, Any] | None = None,
    tags: list[str] | None = None,
    capture_notes: list[str] | None = None,
) -> dict[str, Any]:
    screen = str(state.get("screen", "UNKNOWN")).upper()
    state_payload = copy.deepcopy(state)
    scene_summary = summarize_generic_scene(state)
    combat_summary = build_combat_capture_summary(state) if screen == "COMBAT" else {}
    true_rl_snapshot = build_true_rl_capture_snapshot(state) if screen == "COMBAT" else {}
    if true_rl_snapshot:
        state_payload[STATE_TRUE_RL_HINT_KEY] = copy.deepcopy(true_rl_snapshot)
    inferred_tags = infer_capture_tags(state, scene_summary, combat_summary)
    combined_tags = parse_tag_values(list(tags or []) + inferred_tags)
    smoke_case_payload = copy.deepcopy(suggested_smoke_case or build_smoke_case_template(name=name, screen=screen, state=state_payload))
    smoke_case_payload["state"] = copy.deepcopy(state_payload)
    payload = {
        "name": slugify(name),
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "screen": screen,
        "source": source,
        "source_file": source_file,
        "tags": combined_tags,
        "notes": [
            "Use template mode if you only want a frozen bug scene.",
            "Use freeze mode only after confirming the current output is the behavior you want to lock in.",
        ],
        "state": state_payload,
        "scene_summary": scene_summary,
        "suggested_smoke_case": smoke_case_payload,
    }

    if capture_notes:
        payload["capture_notes"] = [str(item).strip() for item in capture_notes if str(item).strip()]

    if combat_summary:
        payload["combat_summary"] = combat_summary
    if true_rl_snapshot:
        payload["true_rl_bundle"] = true_rl_snapshot

    if isinstance(live_meta, dict):
        payload["live_meta"] = live_meta

    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture the current STS2 state as a reusable fixture or append it to smoke regression cases."
    )
    parser.add_argument(
        "--name",
        default="",
        help="Fixture name. Default is derived from the current screen and timestamp.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Exact output file path. Default writes to adapters/slay_the_spire2/fixtures/captured/.",
    )
    parser.add_argument(
        "--state-file",
        default="",
        help="Load state from a local JSON file instead of the live API. Useful for offline testing.",
    )
    parser.add_argument(
        "--tag",
        action="append",
        default=[],
        help="Attach one or more capture tags. Can be repeated or comma-separated.",
    )
    parser.add_argument(
        "--note",
        action="append",
        default=[],
        help="Attach a short free-text note to the captured fixture. Can be repeated.",
    )
    parser.add_argument(
        "--index",
        type=int,
        default=0,
        help="When --state-file points to a JSON list, choose which item to read. Default is 0.",
    )
    parser.add_argument(
        "--append-smoke",
        action="store_true",
        help="Append the generated smoke case to a smoke fixture file.",
    )
    parser.add_argument(
        "--freeze-current-output",
        action="store_true",
        help="Fill builder_expect and fast_path_expect from the current runtime output before appending.",
    )
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help="Replace an existing smoke case with the same name instead of failing.",
    )
    parser.add_argument(
        "--smoke-file",
        default=str(DEFAULT_SMOKE_FILE),
        help="Target smoke fixture JSON path when using --append-smoke.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.state_file:
        source_path = Path(args.state_file).resolve()
        state = load_state_from_file(source_path, index=args.index)
        live_meta = None
        source = "state_file"
        source_file = str(source_path)
        action_details = []
    else:
        state, live_meta = collect_live_state()
        source = "live_api"
        source_file = ""
        action_details = list((live_meta or {}).get("available_action_details", []))

    screen = str(state.get("screen", "UNKNOWN")).upper()
    name = args.name or build_default_name(screen)
    output_path = Path(args.output).resolve() if args.output else build_default_output_path(name)
    smoke_case = build_smoke_case_template(name=name, screen=screen, state=state)

    freeze_issues: list[str] = []
    if args.freeze_current_output:
        smoke_case, freeze_issues = freeze_smoke_case_outputs(smoke_case, action_details=action_details)

    payload = build_capture_payload(
        name=name,
        state=state,
        source=source,
        source_file=source_file,
        live_meta=live_meta,
        suggested_smoke_case=smoke_case,
        tags=parse_tag_values(args.tag),
        capture_notes=[str(item).strip() for item in list(args.note or []) if str(item).strip()],
    )
    write_json(output_path, payload)

    scene_summary = dict(payload.get("scene_summary", {}) or {})
    combat_summary = dict(payload.get("combat_summary", {}) or {})
    capture_tags = list(payload.get("tags", []) or [])
    true_rl_snapshot = dict(payload.get("true_rl_bundle", {}) or {})

    print(f"Captured fixture written to: {output_path}")
    print(f"Screen: {screen}")
    print(f"Suggested builder: {smoke_case.get('builder') or 'n/a'}")
    if scene_summary:
        print(
            "Scene summary: "
            f"floor={scene_summary.get('floor', '?')} "
            f"turn={scene_summary.get('turn', '?')} "
            f"actions={scene_summary.get('available_action_count', '?')}"
        )
    if combat_summary:
        print(
            "Combat summary: "
            f"encounter={combat_summary.get('encounter_signature', 'unknown')} "
            f"enemies={combat_summary.get('enemy_count', '?')} "
            f"hand={combat_summary.get('hand_count', '?')} "
            f"incoming={combat_summary.get('incoming_damage', '?')} "
            f"powers(player/enemy)={combat_summary.get('player_power_count', 0)}/"
            f"{combat_summary.get('enemy_power_count_total', 0)}"
        )
    if capture_tags:
        print(f"Tags: {', '.join(capture_tags)}")
    if true_rl_snapshot:
        readiness = dict(true_rl_snapshot.get("readiness", {}) or {})
        piles = dict(true_rl_snapshot.get("piles", {}) or {})
        print(
            "True RL: "
            f"step_ready={bool(readiness.get('step_policy_ready'))} "
            f"lookahead_ready={bool(readiness.get('lookahead_ready'))} "
            f"pile_exact={bool(piles.get('exact', False))} "
            f"pile_source={piles.get('source', 'unknown') or 'unknown'}"
        )
    if smoke_case.get("fast_path_expect") is None:
        print("Fast path: not supported for this screen in current runtime design.")
    else:
        print("Fast path: supported.")

    if args.freeze_current_output:
        if freeze_issues:
            print("Freeze mode finished with warnings:")
            for issue in freeze_issues:
                print(f"  - {issue}")
        else:
            print("Freeze mode: current builder/meta outputs were written into suggested_smoke_case.")
    else:
        print("Template mode: suggested_smoke_case keeps empty expectations until you verify the scene.")

    if args.append_smoke:
        smoke_file = Path(args.smoke_file).resolve()
        action = append_smoke_case(
            smoke_case,
            smoke_file=smoke_file,
            replace_existing=args.replace_existing,
        )
        print(f"Smoke case {action} in: {smoke_file}")
        if not args.freeze_current_output:
            print("Warning: you appended template mode, so builder_expect may still be empty.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
