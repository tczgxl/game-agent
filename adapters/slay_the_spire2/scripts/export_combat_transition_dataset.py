from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_TRANSITION_DATASET, TRANSITION_SESSION_DIR

DEFAULT_SESSION_DIR = TRANSITION_SESSION_DIR
DEFAULT_OUTPUT = COMBAT_TRANSITION_DATASET


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export recorded combat transition sessions into a reusable transition dataset JSONL."
    )
    parser.add_argument(
        "--session",
        action="append",
        default=[],
        help="Session JSON file or directory to scan. Can be repeated.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Output JSONL path. Defaults to the adapter runtime combat_transition_dataset.jsonl file.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="Only export the latest session after sorting by mtime.",
    )
    parser.add_argument(
        "--combat-only",
        action="store_true",
        help="Only export transitions whose previous screen is COMBAT.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def collect_session_files(args: argparse.Namespace) -> list[Path]:
    requested = [Path(item).resolve() for item in list(args.session or []) if str(item).strip()]
    if not requested:
        requested = [DEFAULT_SESSION_DIR.resolve()]

    files: list[Path] = []
    for path in requested:
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(item.resolve() for item in path.rglob("*.json") if item.is_file()))

    deduped = sorted({str(path): path for path in files}.values(), key=lambda item: item.stat().st_mtime)
    if args.latest_only and deduped:
        return [deduped[-1]]
    return deduped


def transition_label_quality(inferred_action: dict[str, Any]) -> str:
    confidence = inferred_action.get("confidence")
    if isinstance(confidence, (int, float)):
        if float(confidence) >= 0.9:
            return "high"
        if float(confidence) >= 0.6:
            return "medium"
        if float(confidence) > 0.0:
            return "low"
    return "unknown"


def _combat_player(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    return combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}


def _player_hp(state: dict[str, Any]) -> int | None:
    player = _combat_player(state)
    value = player.get("current_hp", player.get("hp"))
    if isinstance(value, int):
        return value
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    return value if isinstance(value, int) else (run.get("current_hp") if isinstance(run.get("current_hp"), int) else None)


def _player_max_hp(state: dict[str, Any]) -> int | None:
    player = _combat_player(state)
    value = player.get("max_hp")
    if isinstance(value, int):
        return value
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    return run.get("max_hp") if isinstance(run.get("max_hp"), int) else None


def _player_block(state: dict[str, Any]) -> int | None:
    player = _combat_player(state)
    block_value = player.get("block")
    if isinstance(block_value, int):
        return max(0, int(block_value))
    if isinstance(block_value, float):
        return max(0, int(round(float(block_value))))
    return None


def _incoming_damage(state: dict[str, Any]) -> float:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    for key in ("incoming_damage", "incoming"):
        value = combat.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return max(0.0, float(value))
    summary = state.get("combat_summary", {}) if isinstance(state.get("combat_summary"), dict) else {}
    summary_incoming = summary.get("incoming_damage")
    if isinstance(summary_incoming, (int, float)) and not isinstance(summary_incoming, bool):
        return max(0.0, float(summary_incoming))
    return 0.0


def _total_enemy_hp(state: dict[str, Any]) -> float:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    total = 0.0
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("is_alive") is False:
            continue
        hp_value = enemy.get("current_hp", enemy.get("hp"))
        if isinstance(hp_value, (int, float)) and not isinstance(hp_value, bool):
            total += max(0.0, float(hp_value))
    return total


def _alive_enemy_count(state: dict[str, Any]) -> int:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    total = 0
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("is_alive") is False:
            continue
        if isinstance(enemy.get("current_hp"), int) and int(enemy.get("current_hp")) <= 0:
            continue
        total += 1
    return total


def _encounter_signature(row: dict[str, Any]) -> str:
    state_identity = row.get("state_identity", {}) if isinstance(row.get("state_identity"), dict) else {}
    previous_identity = state_identity.get("previous", {}) if isinstance(state_identity.get("previous"), dict) else {}
    signature = str(previous_identity.get("encounter_signature", "") or "").strip()
    if signature:
        return signature
    before_state = row.get("before_state", {}) if isinstance(row.get("before_state"), dict) else {}
    combat = before_state.get("combat", {}) if isinstance(before_state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    names = [str(enemy.get("name", "") or "").strip() for enemy in enemies if isinstance(enemy, dict) and str(enemy.get("name", "") or "").strip()]
    return "__".join(sorted(names))


def _encounter_profile_id(row: dict[str, Any]) -> str:
    before_state = row.get("before_state", {}) if isinstance(row.get("before_state"), dict) else {}
    combat = before_state.get("combat", {}) if isinstance(before_state.get("combat"), dict) else {}
    tags = combat.get("matchup_tags", []) if isinstance(combat.get("matchup_tags"), list) else []
    for tag in tags:
        text = str(tag or "").strip()
        if text.endswith("_window") or text in {"slime_boss", "time_eater"}:
            return text
    return ""


def _encounter_result_label(next_screen: str, final_hp: int | None) -> str:
    screen = str(next_screen or "").strip().upper()
    if screen in {"DEFEAT", "GAME_OVER"}:
        return "defeat"
    if screen in {"REWARD", "COMBAT_REWARD", "VICTORY"}:
        return "victory"
    if isinstance(final_hp, int) and final_hp > 0 and screen and screen != "COMBAT":
        return "survived_exit"
    if screen == "COMBAT":
        return "partial"
    return "unknown"


def _crosses_into_new_combat(row: dict[str, Any]) -> bool:
    transition_summary = row.get("transition_summary", {}) if isinstance(row.get("transition_summary"), dict) else {}
    previous_turn = transition_summary.get("previous_turn")
    next_turn = transition_summary.get("next_turn")
    next_screen = str(row.get("next_screen", "") or "").strip().upper()
    if next_screen != "COMBAT":
        return False
    if not isinstance(previous_turn, int) or not isinstance(next_turn, int):
        return False
    return next_turn == 1 and previous_turn >= next_turn


def _normalize_decision_tags(row: dict[str, Any]) -> set[str]:
    action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
    tags: set[str] = set()
    for item in list(action.get("decision_tags", []) or []):
        text = str(item or "").strip().lower()
        if text:
            tags.add(text)
    return tags


def _is_boss_encounter(encounter_profile_id: str, encounter_signature: str) -> bool:
    text = f"{encounter_profile_id} {encounter_signature}".lower()
    boss_tokens = {
        "slime_boss",
        "time_eater",
        "the_guardian",
        "guardian",
        "champ",
        "collector",
        "awakened_one",
        "donu",
        "deca",
        "automaton",
        "boss",
    }
    return any(token in text for token in boss_tokens)


def _classify_turn_intent(
    *,
    action_name: str,
    decision_tags: set[str],
    hp_loss_norm: float,
    enemy_damage_ratio: float,
    kill_ratio: float,
    incoming_pressure: float,
    is_boss_encounter: bool,
) -> str:
    transition_tags = {"exhaust_setup", "power_setup", "resource_setup", "setup"}
    cycle_tags = {"loop_setup", "draw_cycle", "cycle_setup"}
    has_transition_tag = any(tag in decision_tags for tag in transition_tags)
    has_cycle_tag = any(tag in decision_tags for tag in cycle_tags)
    has_engine_setup = "engine_setup" in decision_tags

    setup_like_window = (
        has_engine_setup
        and enemy_damage_ratio <= 0.08
        and hp_loss_norm <= 0.08
        and incoming_pressure <= 0.35
    )

    if is_boss_encounter and (kill_ratio >= 0.5 or enemy_damage_ratio >= 0.45):
        return "boss_finisher"
    if has_cycle_tag:
        return "cycle_setup"
    if has_transition_tag or setup_like_window:
        return "transition_setup"

    if action_name == "play_card":
        if enemy_damage_ratio >= 0.45 and (hp_loss_norm >= 0.12 or incoming_pressure >= 0.25):
            return "output_all_in"
        if enemy_damage_ratio >= 0.12 and hp_loss_norm <= 0.01:
            return "output_zero_loss"
        if enemy_damage_ratio >= 0.12 and hp_loss_norm <= 0.08:
            return "output_low_loss"
        return "output_mid_loss"

    if action_name == "end_turn":
        if hp_loss_norm <= 0.01:
            return "output_zero_loss"
        if hp_loss_norm <= 0.08:
            return "output_low_loss"
        return "output_mid_loss"

    return "output_mid_loss"


def _build_turn_signal(
    *,
    row: dict[str, Any],
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    max_hp: int | None,
    encounter_profile_id: str,
    encounter_signature: str,
) -> dict[str, Any]:
    action = row.get("action", {}) if isinstance(row.get("action"), dict) else {}
    action_name = str(action.get("action_name", "") or "").strip()
    decision_tags = _normalize_decision_tags(row)

    before_hp = _player_hp(before_state)
    after_hp = _player_hp(after_state)
    hp_loss_step = 0.0
    if isinstance(before_hp, int) and isinstance(after_hp, int):
        hp_loss_step = float(max(0, int(before_hp) - int(after_hp)))
    hp_loss_norm = (
        (hp_loss_step / float(max_hp))
        if isinstance(max_hp, int) and int(max_hp) > 0
        else 0.0
    )

    enemy_hp_before = _total_enemy_hp(before_state)
    enemy_hp_after = _total_enemy_hp(after_state)
    enemy_hp_delta = max(0.0, enemy_hp_before - enemy_hp_after)
    enemy_damage_ratio = (enemy_hp_delta / max(enemy_hp_before, 1.0))

    enemy_before_count = _alive_enemy_count(before_state)
    enemy_after_count = _alive_enemy_count(after_state)
    kills_delta = max(0, int(enemy_before_count) - int(enemy_after_count))
    kill_ratio = (float(kills_delta) / float(max(1, enemy_before_count)))

    block_before = _player_block(before_state)
    block_after = _player_block(after_state)
    block_delta = 0.0
    if isinstance(block_before, int) and isinstance(block_after, int):
        block_delta = float(max(0, int(block_after) - int(block_before)))

    incoming_before = _incoming_damage(before_state)
    incoming_after = _incoming_damage(after_state)
    incoming_pressure = (
        (float(incoming_before) / float(max_hp))
        if isinstance(max_hp, int) and int(max_hp) > 0
        else 0.0
    )
    block_coverage = (
        min(1.0, float(max(0.0, block_after or 0.0)) / max(1.0, float(incoming_before)))
        if float(incoming_before) > 0.0
        else 0.0
    )

    is_boss_encounter = _is_boss_encounter(encounter_profile_id, encounter_signature)
    intent_class = _classify_turn_intent(
        action_name=action_name,
        decision_tags=decision_tags,
        hp_loss_norm=float(hp_loss_norm),
        enemy_damage_ratio=float(enemy_damage_ratio),
        kill_ratio=float(kill_ratio),
        incoming_pressure=float(incoming_pressure),
        is_boss_encounter=bool(is_boss_encounter),
    )

    setup_bonus = 0.0
    if any(tag in decision_tags for tag in {"power_setup", "exhaust_setup", "resource_setup"}):
        setup_bonus += 0.2
    if any(tag in decision_tags for tag in {"draw_cycle", "loop_setup", "cycle_setup"}):
        setup_bonus += 0.2
    if "engine_setup" in decision_tags and enemy_damage_ratio <= 0.08:
        setup_bonus += 0.1
    if intent_class == "boss_finisher":
        setup_bonus += 0.2

    end_turn_stall_penalty = 0.0
    if action_name == "end_turn" and enemy_damage_ratio <= 0.01 and block_coverage < 0.5 and incoming_before > 0:
        end_turn_stall_penalty = 0.15

    turn_reward = (
        (1.3 * float(enemy_damage_ratio))
        + (0.9 * float(kill_ratio))
        + (0.45 * float(block_coverage))
        + float(setup_bonus)
        - (1.5 * float(hp_loss_norm))
        - float(end_turn_stall_penalty)
    )
    turn_reward = max(-1.5, min(1.5, float(turn_reward)))

    quality_band = "mid"
    if turn_reward >= 0.55:
        quality_band = "high"
    elif turn_reward <= -0.25:
        quality_band = "low"

    return {
        "schema_version": "combat_turn_signal_v1",
        "turn_intent_class": intent_class,
        "turn_reward": round(float(turn_reward), 6),
        "quality_band": quality_band,
        "components": {
            "hp_loss_step": round(float(hp_loss_step), 6),
            "hp_loss_norm": round(float(hp_loss_norm), 6),
            "enemy_hp_delta": round(float(enemy_hp_delta), 6),
            "enemy_damage_ratio": round(float(enemy_damage_ratio), 6),
            "kills_delta": int(kills_delta),
            "kill_ratio": round(float(kill_ratio), 6),
            "block_delta": round(float(block_delta), 6),
            "block_coverage_vs_incoming": round(float(block_coverage), 6),
            "incoming_before": round(float(incoming_before), 6),
            "incoming_after": round(float(incoming_after), 6),
            "incoming_pressure": round(float(incoming_pressure), 6),
            "setup_bonus": round(float(setup_bonus), 6),
            "end_turn_stall_penalty": round(float(end_turn_stall_penalty), 6),
        },
        "decision_tags": sorted(decision_tags),
        "is_boss_encounter": bool(is_boss_encounter),
    }


def annotate_encounter_outcomes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []

    annotated_rows: list[dict[str, Any]] = []
    active_rows: list[dict[str, Any]] = []
    active_meta: dict[str, Any] | None = None
    encounter_index = 0

    def finalize_active(*, complete: bool) -> None:
        nonlocal active_rows, active_meta, encounter_index
        if not active_rows or not isinstance(active_meta, dict):
            active_rows = []
            active_meta = None
            return

        last_row = active_rows[-1]
        final_state = last_row.get("after_state", {}) if isinstance(last_row.get("after_state"), dict) else {}
        final_hp = _player_hp(final_state)
        start_hp = active_meta.get("start_hp")
        total_hp_loss = None
        if isinstance(start_hp, int) and isinstance(final_hp, int):
            total_hp_loss = max(0, start_hp - final_hp)

        max_hp = active_meta.get("start_max_hp")
        normalized_hp_loss = None
        if isinstance(total_hp_loss, int) and isinstance(max_hp, int) and max_hp > 0:
            normalized_hp_loss = round(float(total_hp_loss) / float(max_hp), 6)

        result = _encounter_result_label(last_row.get("next_screen"), final_hp)
        player_survived = None
        if result in {"victory", "survived_exit"}:
            player_survived = True
        elif result == "defeat":
            player_survived = False

        outcome = {
            "encounter_id": active_meta.get("encounter_id"),
            "encounter_index": active_meta.get("encounter_index"),
            "encounter_signature": active_meta.get("encounter_signature"),
            "encounter_profile_id": active_meta.get("encounter_profile_id"),
            "run_id": active_meta.get("run_id"),
            "floor": active_meta.get("floor"),
            "complete": bool(complete),
            "result": result,
            "player_survived": player_survived,
            "start_hp": start_hp,
            "final_hp": final_hp,
            "max_hp": max_hp,
            "total_hp_loss": total_hp_loss,
            "normalized_hp_loss": normalized_hp_loss,
            "steps": len(active_rows),
            "kills_observed": int(active_meta.get("kills_observed", 0) or 0),
            "start_enemy_count": active_meta.get("start_enemy_count"),
            "final_enemy_count": _alive_enemy_count(final_state),
        }

        for step_index, row in enumerate(active_rows, start=1):
            enriched = dict(row)
            before_state = enriched.get("before_state", {}) if isinstance(enriched.get("before_state"), dict) else {}
            after_state = enriched.get("after_state", {}) if isinstance(enriched.get("after_state"), dict) else {}
            current_hp = _player_hp(after_state)
            hp_loss_so_far = None
            if isinstance(start_hp, int) and isinstance(current_hp, int):
                hp_loss_so_far = max(0, start_hp - current_hp)
            encounter_progress = {
                "encounter_id": active_meta.get("encounter_id"),
                "encounter_index": active_meta.get("encounter_index"),
                "step_index": step_index,
                "start_hp": start_hp,
                "current_hp": current_hp,
                "hp_loss_so_far": hp_loss_so_far,
                "enemy_count_before": _alive_enemy_count(before_state),
                "enemy_count_after": _alive_enemy_count(after_state),
            }
            enriched["encounter_progress"] = encounter_progress
            enriched["encounter_outcome"] = dict(outcome)
            turn_signal = _build_turn_signal(
                row=enriched,
                before_state=before_state,
                after_state=after_state,
                max_hp=max_hp if isinstance(max_hp, int) else None,
                encounter_profile_id=str(active_meta.get("encounter_profile_id", "") or ""),
                encounter_signature=str(active_meta.get("encounter_signature", "") or ""),
            )
            enriched["turn_signal"] = turn_signal
            action_payload = dict(enriched.get("action", {}) or {})
            action_payload["turn_intent_class"] = str(turn_signal.get("turn_intent_class", "") or "")
            action_payload["turn_reward"] = turn_signal.get("turn_reward")
            enriched["action"] = action_payload
            annotated_rows.append(enriched)

        active_rows = []
        active_meta = None

    for row in rows:
        current_row = dict(row)
        previous_screen = str(current_row.get("previous_screen", "") or "").upper()
        if previous_screen != "COMBAT":
            annotated_rows.append(current_row)
            continue

        before_state = current_row.get("before_state", {}) if isinstance(current_row.get("before_state"), dict) else {}
        after_state = current_row.get("after_state", {}) if isinstance(current_row.get("after_state"), dict) else {}
        state_identity = current_row.get("state_identity", {}) if isinstance(current_row.get("state_identity"), dict) else {}
        previous_identity = state_identity.get("previous", {}) if isinstance(state_identity.get("previous"), dict) else {}
        row_run_id = str(previous_identity.get("run_id", "") or "").strip()
        row_floor = previous_identity.get("floor")

        if active_meta is None or row_run_id != str(active_meta.get("run_id", "") or "").strip() or row_floor != active_meta.get("floor"):
            finalize_active(complete=False)
            encounter_index += 1
            start_hp = _player_hp(before_state)
            start_max_hp = _player_max_hp(before_state)
            encounter_signature = _encounter_signature(current_row)
            encounter_profile_id = _encounter_profile_id(current_row)
            encounter_id = f"{current_row.get('session_id', 'session')}::{encounter_index:04d}"
            active_meta = {
                "encounter_id": encounter_id,
                "encounter_index": encounter_index,
                "run_id": row_run_id,
                "floor": row_floor,
                "start_hp": start_hp,
                "start_max_hp": start_max_hp,
                "encounter_signature": encounter_signature,
                "encounter_profile_id": encounter_profile_id,
                "start_enemy_count": _alive_enemy_count(before_state),
                "kills_observed": 0,
            }

        if isinstance(active_meta, dict):
            kills_now = max(0, _alive_enemy_count(before_state) - _alive_enemy_count(after_state))
            active_meta["kills_observed"] = int(active_meta.get("kills_observed", 0) or 0) + kills_now

        active_rows.append(current_row)
        if str(current_row.get("next_screen", "") or "").upper() != "COMBAT":
            finalize_active(complete=True)
            continue
        if _crosses_into_new_combat(current_row):
            finalize_active(complete=False)

    finalize_active(complete=False)
    return annotated_rows


def build_row(session_path: Path, session_payload: dict[str, Any], transition: dict[str, Any]) -> dict[str, Any]:
    inferred_action = transition.get("inferred_action", {}) if isinstance(transition.get("inferred_action"), dict) else {}
    metadata = transition.get("metadata", {}) if isinstance(transition.get("metadata"), dict) else {}
    transition_summary = transition.get("transition_summary", {}) if isinstance(transition.get("transition_summary"), dict) else {}
    previous_identity = metadata.get("previous_state_identity", {}) if isinstance(metadata.get("previous_state_identity"), dict) else {}
    next_identity = metadata.get("next_state_identity", {}) if isinstance(metadata.get("next_state_identity"), dict) else {}
    previous_bundle = metadata.get("previous_true_rl_bundle", {}) if isinstance(metadata.get("previous_true_rl_bundle"), dict) else {}
    next_bundle = metadata.get("next_true_rl_bundle", {}) if isinstance(metadata.get("next_true_rl_bundle"), dict) else {}

    row = {
        "schema_version": "combat_transition_dataset_v1",
        "transition_id": transition.get("transition_id"),
        "session_id": session_payload.get("session_id"),
        "session_path": str(session_path),
        "transition_index": transition.get("transition_index"),
        "detected_at": transition.get("detected_at"),
        "mode": session_payload.get("mode"),
        "previous_screen": transition.get("previous_screen"),
        "next_screen": transition.get("next_screen"),
        "state_identity": {
            "previous": previous_identity,
            "next": next_identity,
        },
        "action": {
            "source": inferred_action.get("source"),
            "label_quality": transition_label_quality(inferred_action),
            "confidence": inferred_action.get("confidence"),
            "action_name": inferred_action.get("action_name"),
            "candidate_id": inferred_action.get("candidate_id"),
            "card_id": inferred_action.get("card_id"),
            "card_name": inferred_action.get("card_name"),
            "card_index": inferred_action.get("card_index"),
            "target_name": inferred_action.get("target_name"),
            "target_index": inferred_action.get("target_index"),
            "decision_tags": list(inferred_action.get("decision_tags", []) or []),
            "summary": inferred_action.get("summary"),
        },
        "transition_summary": transition_summary,
        "candidate_context": {
            "previous_candidate_count": metadata.get("previous_candidate_count"),
            "next_candidate_count": metadata.get("next_candidate_count"),
            "previous_candidate_ids": list(metadata.get("previous_candidate_ids", []) or []),
            "next_candidate_ids": list(metadata.get("next_candidate_ids", []) or []),
        },
        "true_rl": {
            "previous": previous_bundle,
            "next": next_bundle,
        },
        "state_hashes": {
            "previous_scene_key": metadata.get("previous_scene_key"),
            "next_scene_key": metadata.get("next_scene_key"),
            "previous_state_hash": metadata.get("previous_state_hash"),
            "next_state_hash": metadata.get("next_state_hash"),
        },
        "state_hints": {
            "previous_hint_present": metadata.get("previous_state_hint_present"),
            "next_hint_present": metadata.get("next_state_hint_present"),
        },
        "before_state": transition.get("before_state"),
        "after_state": transition.get("after_state"),
    }
    return row


def main() -> int:
    args = parse_args()
    session_files = collect_session_files(args)
    if not session_files:
        raise FileNotFoundError("No transition session files found.")

    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict[str, Any]] = []
    for session_path in session_files:
        session_payload = load_json(session_path)
        transitions = list(session_payload.get("transitions", []) or []) if isinstance(session_payload, dict) else []
        session_rows: list[dict[str, Any]] = []
        for transition in transitions:
            if not isinstance(transition, dict):
                continue
            session_rows.append(build_row(session_path, session_payload, transition))
        all_rows.extend(annotate_encounter_outcomes(session_rows))

    row_count = 0
    action_counts: Counter[str] = Counter()
    quality_counts: Counter[str] = Counter()
    turn_intent_counts: Counter[str] = Counter()
    with output_path.open("w", encoding="utf-8") as handle:
        for row in all_rows:
            if args.combat_only and str(row.get("previous_screen", "")).upper() != "COMBAT":
                continue
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            row_count += 1
            action_counts[str((row.get("action", {}) or {}).get("action_name", "unknown") or "unknown")] += 1
            quality_counts[str((row.get("action", {}) or {}).get("label_quality", "unknown") or "unknown")] += 1
            intent = str(
                (
                    (row.get("turn_signal", {}) if isinstance(row.get("turn_signal"), dict) else {}).get(
                        "turn_intent_class",
                        (row.get("action", {}) if isinstance(row.get("action"), dict) else {}).get("turn_intent_class", "unknown"),
                    )
                )
                or "unknown"
            ).strip()
            turn_intent_counts[intent or "unknown"] += 1

    print(f"Sessions: {len(session_files)}")
    print(f"Rows written: {row_count}")
    print(f"Output: {output_path}")
    if action_counts:
        print("Action counts:")
        for label, count in action_counts.most_common():
            print(f"  - {label}: {count}")
    if quality_counts:
        print("Label quality:")
        for label, count in quality_counts.most_common():
            print(f"  - {label}: {count}")
    if turn_intent_counts:
        print("Turn intent classes:")
        for label, count in turn_intent_counts.most_common():
            print(f"  - {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
