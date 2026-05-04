from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
FIXTURE_PATH = ADAPTER_DIR / "fixtures" / "fast_decision_smoke.json"
CAPTURED_DIR = ADAPTER_DIR / "fixtures" / "captured"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import COMBAT_RL_DATASET, COMBAT_TEACHER_LABELS, LIVE_COACH_LABEL_QUEUE_DIR


DEFAULT_OUTPUT = COMBAT_RL_DATASET
DEFAULT_LABEL_QUEUE_DIR = LIVE_COACH_LABEL_QUEUE_DIR
DEFAULT_TEACHER_LABELS = COMBAT_TEACHER_LABELS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Export combat RL training rows from STS2 smoke fixtures, captured fixtures, "
            "or raw state JSON files."
        )
    )
    parser.add_argument(
        "--fixture",
        action="append",
        default=[],
        help=(
            "Fixture file or directory to scan. Can be repeated. "
            "If omitted, the default smoke fixture is used."
        ),
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Alias for --fixture. Accepts a fixture JSON file or directory. Can be repeated.",
    )
    parser.add_argument(
        "--include-smoke",
        action="store_true",
        help="Also include adapters/slay_the_spire2/fixtures/fast_decision_smoke.json.",
    )
    parser.add_argument(
        "--include-captured",
        action="store_true",
        help="Also include adapters/slay_the_spire2/fixtures/captured/ recursively if it exists.",
    )
    parser.add_argument(
        "--teacher-labels",
        action="append",
        default=[],
        help=(
            "Optional combat_teacher_label JSON/JSONL file or directory. "
            "Teacher-labeled transition states will be exported as additional training rows."
        ),
    )
    parser.add_argument(
        "--include-teacher-labels",
        action="store_true",
        help="Also include the adapter runtime combat_teacher_labels.jsonl file if it exists.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="Path to the output JSONL file. Defaults to the adapter runtime combat_rl_samples.jsonl file.",
    )
    parser.add_argument(
        "--label-queue",
        action="append",
        default=[],
        help=(
            "Optional labeled queue JSON file or directory. "
            "When provided, approved manual labels can replace the local teacher for matching captured scenes."
        ),
    )
    parser.add_argument(
        "--include-latest-label-queue",
        action="store_true",
        help="Also load the adapter runtime live_coach_label_queue/latest_queue.json file if it exists.",
    )
    parser.add_argument(
        "--no-dedupe",
        action="store_true",
        help="Keep duplicate combat rows instead of collapsing equivalent states.",
    )
    parser.add_argument(
        "--drop-rows-without-candidates",
        action="store_true",
        help="Drop exported rows that end up with zero legal candidates.",
    )
    parser.add_argument(
        "--drop-rows-without-teacher-candidate",
        action="store_true",
        help=(
            "Drop exported rows whose teacher does not map to a current candidate. "
            "Useful for captured/hybrid datasets before training."
        ),
    )
    parser.add_argument(
        "--merge-existing-output",
        action="store_true",
        help=(
            "Load the current --output JSONL first and merge its already-exported rows with newly computed rows. "
            "Useful for fast incremental exports."
        ),
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_json_or_jsonl(path: Path) -> Any:
    if path.suffix.lower() == ".jsonl":
        rows: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise ValueError(f"Line {line_number} in {path} is not a JSON object.")
                rows.append(payload)
        return rows
    return load_json(path)


def normalize_path_key(path: Path | str) -> str:
    return str(Path(path).resolve()).lower()


def unique_paths(paths: list[Path]) -> list[Path]:
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        normalized = str(path.resolve()).lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append(path.resolve())
    return unique


def collect_requested_paths(args: argparse.Namespace) -> list[Path]:
    requested: list[Path] = []
    for raw_path in list(args.fixture or []) + list(args.input or []):
        text = str(raw_path or "").strip()
        if text:
            requested.append(Path(text).resolve())

    if args.include_smoke:
        requested.append(FIXTURE_PATH.resolve())
    if args.include_captured:
        requested.append(CAPTURED_DIR.resolve())
    for raw_path in list(args.teacher_labels or []):
        text = str(raw_path or "").strip()
        if text:
            requested.append(Path(text).resolve())
    if args.include_teacher_labels and DEFAULT_TEACHER_LABELS.exists():
        requested.append(DEFAULT_TEACHER_LABELS.resolve())
    if not requested:
        requested.append(FIXTURE_PATH.resolve())

    return unique_paths(requested)


def expand_json_files(paths: list[Path]) -> tuple[list[Path], list[str]]:
    files: list[Path] = []
    warnings: list[str] = []

    for path in paths:
        resolved = path.resolve()
        if resolved.is_file():
            files.append(resolved)
            continue

        if resolved.is_dir():
            directory_files = sorted(
                item.resolve()
                for item in resolved.rglob("*")
                if item.is_file() and item.suffix.lower() in {".json", ".jsonl"}
            )
            if not directory_files:
                warnings.append(f"No JSON files found under {resolved}.")
                continue
            files.extend(directory_files)
            continue

        warnings.append(f"Missing input path: {resolved}")

    return unique_paths(files), warnings


def collect_label_queue_paths(args: argparse.Namespace) -> list[Path]:
    requested: list[Path] = []
    for raw_path in list(args.label_queue or []):
        text = str(raw_path or "").strip()
        if text:
            requested.append(Path(text).resolve())
    if args.include_latest_label_queue:
        latest_queue = (DEFAULT_LABEL_QUEUE_DIR / "latest_queue.json").resolve()
        if latest_queue.exists():
            requested.append(latest_queue)
    return unique_paths(requested)


def manual_label_status_allows_export(status: str) -> bool:
    normalized = str(status or "").strip().lower()
    return normalized in {"approved", "labeled", "done", "confirmed", "ready"}


def extract_manual_label(item: dict[str, Any]) -> dict[str, Any]:
    manual_label = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    if manual_label:
        return manual_label

    label_stub = item.get("label_stub", {}) if isinstance(item.get("label_stub"), dict) else {}
    if not label_stub:
        return {}

    final_action_name = str(label_stub.get("final_action_name", "")).strip()
    if not final_action_name:
        return {}

    return {
        "status": "approved",
        "use_for_training": True,
        "approved_rank": label_stub.get("approved_rank"),
        "chosen_action_name": final_action_name,
        "chosen_card_name": label_stub.get("final_card_name"),
        "chosen_card_index": label_stub.get("final_card_index"),
        "chosen_target_name": label_stub.get("final_target_name"),
        "chosen_target_index": label_stub.get("final_target_index"),
        "confirmed_tags": list(label_stub.get("confirmed_tags", []) or []),
        "notes": label_stub.get("note", ""),
        "reviewer": label_stub.get("reviewer", ""),
    }


def build_manual_label_lookup(args: argparse.Namespace) -> tuple[dict[str, dict[str, Any]], Counter[str], list[str]]:
    lookup: dict[str, dict[str, Any]] = {}
    stats: Counter[str] = Counter()
    warnings: list[str] = []
    requested_paths = collect_label_queue_paths(args)
    queue_files, path_warnings = expand_json_files(requested_paths)
    warnings.extend(path_warnings)
    stats["label_queue_paths"] = len(requested_paths)
    stats["label_queue_files"] = len(queue_files)

    for queue_file in queue_files:
        try:
            payload = load_json(queue_file)
        except Exception as exc:
            warnings.append(f"Failed to load label queue {queue_file}: {exc}")
            continue

        if isinstance(payload, dict) and isinstance(payload.get("items"), list):
            items = payload.get("items", [])
        elif isinstance(payload, list):
            items = payload
        else:
            warnings.append(f"Unsupported label queue format: {queue_file}")
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            stats["label_queue_items_seen"] += 1
            manual_label = extract_manual_label(item)
            if not manual_label:
                continue
            if not manual_label_status_allows_export(manual_label.get("status", "")):
                continue
            if manual_label.get("use_for_training") is False:
                continue

            capture_file = str(item.get("capture_file", item.get("capture_path", "")) or "").strip()
            if not capture_file:
                warnings.append(f"Approved manual label missing capture_file in {queue_file}")
                continue

            normalized_key = normalize_path_key(capture_file)
            if normalized_key in lookup:
                stats["label_queue_duplicates"] += 1
            lookup[normalized_key] = {
                "queue_file": str(queue_file.resolve()),
                "queue_id": item.get("queue_id"),
                "priority_score": item.get("priority_score"),
                "comparison": item.get("comparison", {}),
                "manual_label": manual_label,
                "recommendation": item.get("recommendation", {}),
                "inferred_action": item.get("inferred_action", {}),
            }
            stats["approved_manual_labels"] += 1

    return lookup, stats, warnings


def extract_state(payload: dict[str, Any]) -> dict[str, Any] | None:
    before_state = payload.get("before_state")
    if isinstance(before_state, dict):
        return before_state

    state = payload.get("state")
    if isinstance(state, dict):
        return state

    suggested_smoke_case = payload.get("suggested_smoke_case")
    if isinstance(suggested_smoke_case, dict) and isinstance(suggested_smoke_case.get("state"), dict):
        return suggested_smoke_case["state"]

    if "screen" in payload:
        return payload

    return None


def detect_fixture_type(payload: dict[str, Any]) -> str:
    if str(payload.get("schema_version", "") or "").strip() == "combat_teacher_label_v1":
        return "teacher_label"
    if any(key in payload for key in ("captured_at", "suggested_smoke_case", "source_file")):
        return "captured_fixture"
    if any(key in payload for key in ("builder", "builder_expect", "fast_path_expect", "user_text")):
        return "smoke_scenario"
    if isinstance(payload.get("state"), dict):
        return "state_wrapper"
    if "screen" in payload:
        return "raw_state"
    return "unknown"


def has_alive_combat_enemies(state: dict[str, Any]) -> bool:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    return any(isinstance(enemy, dict) and bool(enemy.get("is_alive", True)) for enemy in enemies)


def _copy_optional_dict(value: Any) -> dict[str, Any]:
    return copy.deepcopy(value) if isinstance(value, dict) else {}


def _teacher_label_encounter_signature(payload: dict[str, Any], teacher_meta: dict[str, Any]) -> str:
    state_identity = payload.get("state_identity", {}) if isinstance(payload.get("state_identity"), dict) else {}
    previous_identity = state_identity.get("previous", {}) if isinstance(state_identity.get("previous"), dict) else {}
    signature = str(previous_identity.get("encounter_signature", "") or "").strip()
    if signature:
        return signature

    encounter_outcome = teacher_meta.get("encounter_outcome", {}) if isinstance(teacher_meta.get("encounter_outcome"), dict) else {}
    signature = str(encounter_outcome.get("encounter_signature", "") or "").strip()
    if signature:
        return signature

    combat_summary = payload.get("combat_summary", {}) if isinstance(payload.get("combat_summary"), dict) else {}
    return str(combat_summary.get("encounter_signature", "") or "").strip()


def _build_outcome_targets(metadata: dict[str, Any]) -> dict[str, Any]:
    encounter_outcome = metadata.get("encounter_outcome", {}) if isinstance(metadata.get("encounter_outcome"), dict) else {}
    if not encounter_outcome or not bool(encounter_outcome.get("complete")):
        return {
            "win_prob_target": None,
            "expected_hp_loss_target": None,
            "expected_potion_cost_target": None,
            "target_source": None,
        }

    win_prob_target = None
    player_survived = encounter_outcome.get("player_survived")
    if isinstance(player_survived, bool):
        win_prob_target = 1.0 if player_survived else 0.0
    else:
        result = str(encounter_outcome.get("result", "") or "").strip().lower()
        if result in {"victory", "survived_exit"}:
            win_prob_target = 1.0
        elif result == "defeat":
            win_prob_target = 0.0

    expected_hp_loss_target = None
    normalized_hp_loss = encounter_outcome.get("normalized_hp_loss")
    if isinstance(normalized_hp_loss, (int, float)):
        expected_hp_loss_target = max(0.0, min(1.0, float(normalized_hp_loss)))

    target_source = None
    if win_prob_target is not None or expected_hp_loss_target is not None:
        target_source = "encounter_outcome"

    return {
        "win_prob_target": win_prob_target,
        "expected_hp_loss_target": expected_hp_loss_target,
        "expected_potion_cost_target": None,
        "target_source": target_source,
    }


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    return float(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(float(low), min(float(high), float(value)))


def _normalize_turn_signal(signal: dict[str, Any], *, source: str) -> dict[str, Any]:
    intent_class = str(signal.get("turn_intent_class", "") or "").strip() or "output_mid_loss"
    turn_reward = _clamp(_safe_float(signal.get("turn_reward", 0.0), 0.0), -1.5, 1.5)
    quality_band = str(signal.get("quality_band", "") or "").strip().lower()
    if quality_band not in {"high", "mid", "low"}:
        if turn_reward >= 0.55:
            quality_band = "high"
        elif turn_reward <= -0.25:
            quality_band = "low"
        else:
            quality_band = "mid"
    components = signal.get("components", {}) if isinstance(signal.get("components"), dict) else {}
    decision_tags = [
        str(item).strip()
        for item in list(signal.get("decision_tags", []) or [])
        if str(item).strip()
    ]
    return {
        "schema_version": "combat_turn_signal_v1",
        "turn_intent_class": intent_class,
        "turn_reward": round(float(turn_reward), 6),
        "quality_band": quality_band,
        "components": {
            key: value
            for key, value in components.items()
            if isinstance(key, str)
        },
        "decision_tags": decision_tags,
        "is_boss_encounter": bool(signal.get("is_boss_encounter")),
        "source": str(source or "").strip() or "derived_proxy",
    }


def _infer_turn_intent_class(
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


def _derive_turn_signal_proxy(
    *,
    metadata: dict[str, Any],
    observation_scalars: dict[str, Any],
    targets: dict[str, Any],
    teacher: dict[str, Any],
    selected_candidate: dict[str, Any] | None,
) -> dict[str, Any]:
    combat_summary = metadata.get("combat_summary", {}) if isinstance(metadata.get("combat_summary"), dict) else {}
    decision_tags = {
        str(item).strip().lower()
        for item in list(metadata.get("capture_tags", []) or [])
        if str(item).strip()
    }
    action_name = str(teacher.get("action_name", "") or "").strip()
    encounter_profile_id = str(metadata.get("encounter_profile_id", metadata.get("teacher_encounter_profile_id", "")) or "").strip().lower()
    encounter_signature = str(metadata.get("encounter_signature", combat_summary.get("encounter_signature", "")) or "").strip().lower()
    is_boss_encounter = any(
        token in f"{encounter_profile_id} {encounter_signature}"
        for token in (
            "slime_boss",
            "time_eater",
            "guardian",
            "champ",
            "collector",
            "automaton",
            "awakened_one",
            "donu",
            "deca",
            "boss",
        )
    )

    incoming_damage = _safe_float(
        observation_scalars.get("incoming_damage", combat_summary.get("incoming_damage", 0.0)),
        0.0,
    )
    max_hp = max(
        1.0,
        _safe_float(observation_scalars.get("player_max_hp", 0.0), 0.0),
    )
    incoming_pressure = incoming_damage / max_hp
    expected_hp_loss_target = targets.get("expected_hp_loss_target")

    selected_features = (
        selected_candidate.get("features", {})
        if isinstance(selected_candidate, dict) and isinstance(selected_candidate.get("features"), dict)
        else {}
    )
    enemy_damage_ratio = _safe_float(selected_features.get("target_damage_ratio"), 0.0)
    enemy_damage_ratio = _clamp(enemy_damage_ratio, 0.0, 1.0)
    kill_ratio = 0.0
    enemy_count = max(1.0, _safe_float(observation_scalars.get("enemy_count", combat_summary.get("enemy_count", 1.0)), 1.0))
    kill_ratio = _clamp(_safe_float(selected_features.get("projected_kill_count"), 0.0) / enemy_count, 0.0, 1.0)
    projected_unblocked_after = _safe_float(selected_features.get("projected_unblocked_after"), 0.0)
    hp_loss_norm = projected_unblocked_after / max_hp
    if isinstance(expected_hp_loss_target, (int, float)) and not isinstance(expected_hp_loss_target, bool):
        hp_loss_norm = 0.5 * hp_loss_norm + 0.5 * _clamp(float(expected_hp_loss_target), 0.0, 1.0)
    hp_loss_norm = _clamp(hp_loss_norm, 0.0, 1.0)
    block_coverage = _clamp(
        _safe_float(selected_features.get("projected_prevented_damage"), 0.0) / max(1.0, incoming_damage),
        0.0,
        1.0,
    )

    intent_class = _infer_turn_intent_class(
        action_name=action_name,
        decision_tags=decision_tags,
        hp_loss_norm=hp_loss_norm,
        enemy_damage_ratio=enemy_damage_ratio,
        kill_ratio=kill_ratio,
        incoming_pressure=incoming_pressure,
        is_boss_encounter=is_boss_encounter,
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
    stall_penalty = 0.0
    if action_name == "end_turn" and enemy_damage_ratio <= 0.01 and block_coverage < 0.5 and incoming_damage > 0:
        stall_penalty = 0.15

    turn_reward = (
        (1.2 * enemy_damage_ratio)
        + (0.8 * kill_ratio)
        + (0.4 * block_coverage)
        + setup_bonus
        - (1.2 * hp_loss_norm)
        - stall_penalty
    )
    turn_reward = _clamp(turn_reward, -1.5, 1.5)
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
            "hp_loss_norm": round(float(hp_loss_norm), 6),
            "enemy_damage_ratio": round(float(enemy_damage_ratio), 6),
            "kill_ratio": round(float(kill_ratio), 6),
            "block_coverage_vs_incoming": round(float(block_coverage), 6),
            "incoming_pressure": round(float(incoming_pressure), 6),
            "setup_bonus": round(float(setup_bonus), 6),
            "stall_penalty": round(float(stall_penalty), 6),
        },
        "decision_tags": sorted(decision_tags),
        "is_boss_encounter": bool(is_boss_encounter),
        "source": "derived_proxy",
    }


def _resolve_turn_signal(
    *,
    metadata: dict[str, Any],
    observation_scalars: dict[str, Any],
    targets: dict[str, Any],
    teacher: dict[str, Any],
    selected_candidate: dict[str, Any] | None,
) -> dict[str, Any]:
    turn_signal = metadata.get("turn_signal", {}) if isinstance(metadata.get("turn_signal"), dict) else {}
    if turn_signal and str(turn_signal.get("turn_intent_class", "") or "").strip():
        return _normalize_turn_signal(turn_signal, source="transition_dataset")
    return _normalize_turn_signal(
        _derive_turn_signal_proxy(
            metadata=metadata,
            observation_scalars=observation_scalars,
            targets=targets,
            teacher=teacher,
            selected_candidate=selected_candidate,
        ),
        source="derived_proxy",
    )


def normalize_fixture_entry(
    payload: Any,
    fixture_path: Path,
    item_index: int,
) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None

    state = extract_state(payload)
    if not isinstance(state, dict):
        return None

    screen = str(state.get("screen", payload.get("screen", "UNKNOWN"))).upper()
    fixture_type = detect_fixture_type(payload)
    name = str(payload.get("name", "")).strip() or f"{fixture_path.stem}_{item_index}"
    live_meta = payload.get("live_meta") if isinstance(payload.get("live_meta"), dict) else {}
    suggested_smoke_case = (
        payload.get("suggested_smoke_case")
        if isinstance(payload.get("suggested_smoke_case"), dict)
        else {}
    )

    metadata: dict[str, Any] = {
        "fixture_type": fixture_type,
        "fixture_item_index": item_index,
    }
    teacher_label_payload = payload if fixture_type == "teacher_label" else None

    if fixture_type == "teacher_label":
        metadata["transition_id"] = payload.get("transition_id")
        metadata["session_id"] = payload.get("session_id")
        teacher_meta = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
        benchmark_tag = str(teacher_meta.get("benchmark_tag", "") or "").strip()
        if benchmark_tag:
            metadata["benchmark_tag"] = benchmark_tag
        teacher_solver = str(teacher_meta.get("teacher_solver", "") or "").strip()
        if teacher_solver:
            metadata["teacher_solver"] = teacher_solver
        teacher_method = str(teacher_meta.get("teacher_method", "") or "").strip()
        if teacher_method:
            metadata["teacher_method"] = teacher_method
        teacher_encounter_profile_id = str(teacher_meta.get("teacher_encounter_profile_id", "") or "").strip()
        if teacher_encounter_profile_id:
            metadata["teacher_encounter_profile_id"] = teacher_encounter_profile_id
        teacher_encounter_profile_source = str(teacher_meta.get("teacher_encounter_profile_source", "") or "").strip()
        if teacher_encounter_profile_source:
            metadata["teacher_encounter_profile_source"] = teacher_encounter_profile_source
        encounter_progress = _copy_optional_dict(teacher_meta.get("encounter_progress"))
        if encounter_progress:
            metadata["encounter_progress"] = encounter_progress
        encounter_outcome = _copy_optional_dict(teacher_meta.get("encounter_outcome"))
        if encounter_outcome:
            metadata["encounter_outcome"] = encounter_outcome
            encounter_profile_id = str(encounter_outcome.get("encounter_profile_id", "") or "").strip()
            if encounter_profile_id:
                metadata["encounter_profile_id"] = encounter_profile_id
        turn_signal = _copy_optional_dict(teacher_meta.get("turn_signal"))
        if turn_signal:
            metadata["turn_signal"] = turn_signal
            metadata["turn_intent_class"] = str(turn_signal.get("turn_intent_class", "") or "").strip()
            metadata["turn_reward"] = turn_signal.get("turn_reward")
        if not turn_signal:
            turn_intent_class = str(teacher_meta.get("turn_intent_class", "") or "").strip()
            if turn_intent_class:
                metadata["turn_intent_class"] = turn_intent_class
            turn_reward = teacher_meta.get("turn_reward")
            if isinstance(turn_reward, (int, float)) and not isinstance(turn_reward, bool):
                metadata["turn_reward"] = float(turn_reward)
        encounter_signature = _teacher_label_encounter_signature(payload, teacher_meta)
        if encounter_signature:
            metadata["encounter_signature"] = encounter_signature
        encounter_profile = payload.get("encounter_profile", {}) if isinstance(payload.get("encounter_profile"), dict) else {}
        profile_id = str(encounter_profile.get("profile_id", "") or "").strip()
        if profile_id:
            metadata["encounter_profile_id"] = profile_id
        expected_action = payload.get("expected_action", {}) if isinstance(payload.get("expected_action"), dict) else {}
        decision_tags = [
            str(item).strip()
            for item in list(expected_action.get("decision_tags", []) or [])
            if str(item).strip()
        ]
        if decision_tags:
            metadata["capture_tags"] = decision_tags

    capture_source = str(payload.get("source", "")).strip()
    if capture_source:
        metadata["capture_source"] = capture_source

    source_file = str(payload.get("source_file", "")).strip()
    if source_file:
        metadata["source_file"] = source_file

    captured_at = str(payload.get("captured_at", "")).strip()
    if captured_at:
        metadata["captured_at"] = captured_at

    suggested_builder = str(suggested_smoke_case.get("builder", "")).strip()
    if suggested_builder:
        metadata["suggested_builder"] = suggested_builder

    smoke_builder = str(payload.get("builder", "")).strip()
    if smoke_builder:
        metadata["smoke_builder"] = smoke_builder

    tags = [
        str(item).strip()
        for item in list(payload.get("tags", []) or [])
        if str(item).strip()
    ]
    if tags:
        metadata["capture_tags"] = tags

    capture_notes = [
        str(item).strip()
        for item in list(payload.get("capture_notes", []) or [])
        if str(item).strip()
    ]
    if capture_notes:
        metadata["capture_notes"] = capture_notes

    scene_summary = payload.get("scene_summary")
    if isinstance(scene_summary, dict):
        compact_scene_summary = {
            key: scene_summary.get(key)
            for key in ("screen", "floor", "turn", "available_action_count")
            if scene_summary.get(key) is not None
        }
        if compact_scene_summary:
            metadata["scene_summary"] = compact_scene_summary

    combat_summary = payload.get("combat_summary")
    if isinstance(combat_summary, dict):
        compact_combat_summary = {
            key: combat_summary.get(key)
            for key in (
                "encounter_signature",
                "enemy_count",
                "enemy_names",
                "attacker_count",
                "incoming_damage",
                "pressure_bucket",
                "player_power_count",
                "enemy_power_count_total",
                "draw_pile_count",
                "discard_pile_count",
                "exhaust_pile_count",
                "relic_count",
            )
            if combat_summary.get(key) not in (None, [], "")
        }
        if compact_combat_summary:
            metadata["combat_summary"] = compact_combat_summary

    action_details = live_meta.get("available_action_details", [])
    if not isinstance(action_details, list):
        action_details = []

    return {
        "name": name,
        "screen": screen,
        "state": copy.deepcopy(state),
        "fixture_path": fixture_path.resolve(),
        "fixture_type": fixture_type,
        "action_details": copy.deepcopy(action_details),
        "source_metadata": metadata,
        "teacher_label_payload": copy.deepcopy(teacher_label_payload),
    }


def load_fixture_entries(path: Path) -> tuple[list[dict[str, Any]], Counter[str], list[str]]:
    stats: Counter[str] = Counter()
    warnings: list[str] = []

    try:
        payload = load_json_or_jsonl(path)
    except Exception as exc:
        warnings.append(f"Failed to load {path}: {exc}")
        return [], stats, warnings

    items = payload if isinstance(payload, list) else [payload]
    entries: list[dict[str, Any]] = []
    stats["files_scanned"] += 1
    stats["items_seen"] += len(items)

    for item_index, item in enumerate(items):
        entry = normalize_fixture_entry(item, path, item_index)
        if not isinstance(entry, dict):
            stats["items_invalid"] += 1
            warnings.append(f"Skipped non-state item in {path} at index {item_index}.")
            continue

        if entry["screen"] != "COMBAT":
            stats["items_non_combat"] += 1
            continue

        if not has_alive_combat_enemies(entry["state"]):
            stats["items_terminal_combat"] += 1
            continue

        stats["items_combat"] += 1
        stats[f"source_{entry['fixture_type']}"] += 1
        entries.append(entry)

    return entries, stats, warnings


def install_mock_state(state: dict[str, Any], action_details: list[dict[str, Any]] | None = None) -> None:
    state_copy = copy.deepcopy(state)
    details_copy = copy.deepcopy(action_details or [])
    skills.api_layer.get_game_state = lambda: copy.deepcopy(state_copy)
    skills.api_layer.get_available_actions_details = lambda: copy.deepcopy(details_copy)


@contextmanager
def local_teacher_mode():
    original_policy_path = os.environ.pop("STS2_RL_POLICY_PATH", None)
    try:
        yield
    finally:
        if original_policy_path is not None:
            os.environ["STS2_RL_POLICY_PATH"] = original_policy_path


@contextmanager
def installed_mock_state(state: dict[str, Any], action_details: list[dict[str, Any]] | None = None):
    original_get_game_state = skills.api_layer.get_game_state
    original_get_available_actions_details = skills.api_layer.get_available_actions_details
    install_mock_state(state, action_details=action_details)
    try:
        yield
    finally:
        skills.api_layer.get_game_state = original_get_game_state
        skills.api_layer.get_available_actions_details = original_get_available_actions_details


def match_candidate_id(candidates: list[dict], decision: dict | None) -> str | None:
    if not isinstance(decision, dict):
        return None

    action_name = str(decision.get("action_name", "")).strip()
    card_index = decision.get("card_index")
    target_index = decision.get("target_index")
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("action_name", "")).strip() != action_name:
            continue
        if candidate.get("card_index") != card_index:
            continue
        if candidate.get("target_index") != target_index:
            continue
        return str(candidate.get("candidate_id", "")).strip() or None
    return None


def build_ranked_candidates(
    candidates: list[dict[str, Any]],
    chosen_candidate_id: str | None,
    *,
    max_ranked: int = 3,
) -> list[dict[str, Any]]:
    normalized_choice = str(chosen_candidate_id or "").strip()
    if not normalized_choice:
        return []

    chosen_candidate: dict[str, Any] | None = None
    fallback_candidates: list[dict[str, Any]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        candidate_id = str(candidate.get("candidate_id", "") or "").strip()
        if not candidate_id:
            continue
        if candidate_id == normalized_choice and chosen_candidate is None:
            chosen_candidate = candidate
            continue
        if bool(candidate.get("enabled", True)):
            fallback_candidates.append(candidate)

    if not isinstance(chosen_candidate, dict):
        return []

    def ranking_score(candidate: dict[str, Any], *, is_chosen: bool) -> float:
        features = dict(candidate.get("features", {}) or {})
        preview = dict(candidate.get("preview", {}) or {})
        if is_chosen:
            return 1.0
        return round(
            (
                0.25 * float(features.get("projected_damage", 0.0) or 0.0)
                + 0.35 * float(features.get("projected_block_delta", 0.0) or 0.0)
                + 0.20 * float(features.get("projected_prevented_damage", 0.0) or 0.0)
                - 0.30 * float(features.get("projected_unblocked_after", 0.0) or 0.0)
                - 0.15 * float(features.get("is_end_turn", 0.0) or 0.0)
                + 0.05 * float(preview.get("projected_damage", 0.0) or 0.0)
            ),
            4,
        )

    ranked_pool = [
        {
            "candidate": chosen_candidate,
            "rank_score": 1.0,
            "is_chosen": True,
        }
    ]
    for candidate in fallback_candidates:
        ranked_pool.append(
            {
                "candidate": candidate,
                "rank_score": ranking_score(candidate, is_chosen=False),
                "is_chosen": False,
            }
        )

    ranked_pool.sort(
        key=lambda item: (
            0 if item["is_chosen"] else 1,
            -float(item["rank_score"]),
            str(item["candidate"].get("candidate_id", "") or ""),
        )
    )

    best_score = float(ranked_pool[0]["rank_score"]) if ranked_pool else 1.0
    ranked_items: list[dict[str, Any]] = []
    for rank, item in enumerate(ranked_pool[: max(1, int(max_ranked))], start=1):
        candidate = item["candidate"]
        candidate_score = float(item["rank_score"])
        ranked_items.append(
            {
                "rank": rank,
                "candidate_id": candidate.get("candidate_id"),
                "action_name": candidate.get("action_name"),
                "card_name": candidate.get("card_name"),
                "card_index": candidate.get("card_index"),
                "target_name": candidate.get("target_name"),
                "target_index": candidate.get("target_index"),
                "teacher_score": round(candidate_score, 4),
                "teacher_probability": round(max(0.0, 1.0 - (0.2 * float(rank - 1))), 4),
                "margin_vs_best": round(best_score - candidate_score, 4),
                "regret": round(max(0.0, best_score - candidate_score), 4),
                "is_chosen": bool(item["is_chosen"]),
            }
        )
    return ranked_items


def build_teacher_payload(candidates: list[dict], decision: dict | None) -> dict:
    if not isinstance(decision, dict):
        return {}

    candidate_id = match_candidate_id(candidates, decision)
    ranked_candidates = build_ranked_candidates(candidates, candidate_id)
    return {
        "type": decision.get("type"),
        "source": decision.get("source"),
        "source_detail": "local_fast_decision",
        "confidence": decision.get("confidence"),
        "action_name": decision.get("action_name"),
        "card_index": decision.get("card_index"),
        "target_index": decision.get("target_index"),
        "candidate_id": candidate_id,
        "ranked_candidates": ranked_candidates,
        "top_candidate_ids": [
            str(item.get("candidate_id", "") or "")
            for item in ranked_candidates
            if str(item.get("candidate_id", "") or "").strip()
        ],
    }


def _first_turn_plan_step(state: dict[str, Any]) -> dict[str, Any] | None:
    plan = skills.get_combat_turn_plan(request_state=state, max_steps=1)
    if not isinstance(plan, dict):
        return None
    steps = list(plan.get("steps", []) or [])
    if not steps or not isinstance(steps[0], dict):
        return None
    return dict(steps[0])


def build_lightweight_local_teacher_payload(
    state: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any], str | None]:
    step = _first_turn_plan_step(state)
    if not isinstance(step, dict):
        return {}, "lightweight local teacher did not produce a first-step plan"

    action_name = str(step.get("action_name", "") or "").strip()
    if action_name not in {"play_card", "end_turn"}:
        return {}, f"lightweight local teacher returned unsupported action `{action_name or 'unknown'}`"

    default_confidence = 0.82 if action_name == "play_card" else 0.88
    decision = {
        "type": "combat_export_fast_decision",
        "source": "local_combat_rules",
        "confidence": step.get("confidence", default_confidence),
        "action_name": action_name,
        "card_index": step.get("card_index"),
        "target_index": step.get("target_index"),
    }
    teacher = build_teacher_payload(candidates, decision)
    if not teacher.get("candidate_id"):
        return teacher, (
            "lightweight local teacher step did not map to any current candidate "
            f"(action={action_name} card_index={decision.get('card_index')} target_index={decision.get('target_index')})"
        )
    teacher["source_detail"] = "export_turn_plan_first_step"
    return teacher, None


def match_manual_candidate(
    candidates: list[dict],
    *,
    action_name: str,
    card_index: int | None = None,
    target_index: int | None = None,
    card_name: str = "",
    target_name: str = "",
    candidate_id: str = "",
) -> dict | None:
    normalized_candidate_id = str(candidate_id or "").strip()
    if normalized_candidate_id:
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("candidate_id", "")).strip() == normalized_candidate_id:
                return candidate

    normalized_action = str(action_name or "").strip()
    normalized_card_name = str(card_name or "").strip()
    normalized_target_name = str(target_name or "").strip()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("action_name", "")).strip() != normalized_action:
            continue
        if isinstance(card_index, int) and candidate.get("card_index") != card_index:
            continue
        if isinstance(target_index, int) and candidate.get("target_index") != target_index:
            continue
        if normalized_card_name and str(candidate.get("card_name", "")).strip() not in {"", normalized_card_name}:
            continue
        if normalized_target_name and str(candidate.get("target_name", "")).strip() not in {"", normalized_target_name}:
            continue
        return candidate
    return None


def build_manual_teacher_payload(candidates: list[dict], label_entry: dict | None) -> tuple[dict, str | None]:
    if not isinstance(label_entry, dict):
        return {}, None

    manual_label = label_entry.get("manual_label", {}) if isinstance(label_entry.get("manual_label"), dict) else {}
    recommendation = label_entry.get("recommendation", {}) if isinstance(label_entry.get("recommendation"), dict) else {}
    top_choices = list(recommendation.get("top_choices", []) or [])
    approved_rank = manual_label.get("approved_rank")
    candidate_hint = {}
    if isinstance(approved_rank, int):
        for item in top_choices:
            if not isinstance(item, dict):
                continue
            if int(item.get("rank", -1) or -1) != approved_rank:
                continue
            candidate_hint = item
            break
        if not candidate_hint and approved_rank == 1 and recommendation:
            candidate_hint = {
                "action_name": recommendation.get("action_name", recommendation.get("action")),
                "card_name": recommendation.get("card_name", recommendation.get("card")),
                "card_index": recommendation.get("card_index"),
                "target_name": recommendation.get("target_name", recommendation.get("target")),
                "target_index": recommendation.get("target_index"),
                "candidate_id": recommendation.get("candidate_id"),
            }

    action_name = str(manual_label.get("chosen_action_name", "")).strip() or str(candidate_hint.get("action_name", "")).strip()
    if not action_name:
        return {}, "manual label missing chosen_action_name or approved_rank"

    teacher = {
        "type": "manual_label",
        "source": "manual_label_queue",
        "confidence": manual_label.get("confidence", 1.0),
        "action_name": action_name,
        "card_index": manual_label.get("chosen_card_index"),
        "target_index": manual_label.get("chosen_target_index"),
        "candidate_id": None,
        "queue_id": label_entry.get("queue_id"),
        "queue_file": label_entry.get("queue_file"),
        "reviewer": manual_label.get("reviewer"),
        "notes": manual_label.get("notes"),
    }

    matched_candidate = match_manual_candidate(
        candidates,
        action_name=teacher["action_name"],
        card_index=teacher["card_index"] if isinstance(teacher["card_index"], int) else candidate_hint.get("card_index"),
        target_index=teacher["target_index"] if isinstance(teacher["target_index"], int) else candidate_hint.get("target_index"),
        card_name=str(manual_label.get("chosen_card_name", "")).strip() or str(candidate_hint.get("card_name", "")).strip(),
        target_name=str(manual_label.get("chosen_target_name", "")).strip() or str(candidate_hint.get("target_name", "")).strip(),
        candidate_id=str(manual_label.get("candidate_id", "")).strip() or str(candidate_hint.get("candidate_id", "")).strip(),
    )
    if not isinstance(matched_candidate, dict):
        return teacher, (
            "manual label does not map to any current candidate "
            f"(action={teacher['action_name']} card_index={teacher['card_index']} target_index={teacher['target_index']})"
        )

    teacher["candidate_id"] = matched_candidate.get("candidate_id")
    teacher["card_index"] = matched_candidate.get("card_index")
    teacher["target_index"] = matched_candidate.get("target_index")
    teacher["source_detail"] = "manual_label_queue"
    teacher["ranked_candidates"] = build_ranked_candidates(candidates, teacher["candidate_id"])
    teacher["top_candidate_ids"] = [
        str(item.get("candidate_id", "") or "")
        for item in list(teacher.get("ranked_candidates", []) or [])
        if str(item.get("candidate_id", "") or "").strip()
    ]
    return teacher, None


def build_teacher_asset_payload(candidates: list[dict], teacher_label_payload: dict | None) -> tuple[dict, str | None]:
    if not isinstance(teacher_label_payload, dict):
        return {}, None

    expected_action = (
        teacher_label_payload.get("expected_action", {})
        if isinstance(teacher_label_payload.get("expected_action"), dict)
        else {}
    )
    teacher_section = (
        teacher_label_payload.get("teacher", {})
        if isinstance(teacher_label_payload.get("teacher"), dict)
        else {}
    )
    best_action = teacher_section.get("best_action", {}) if isinstance(teacher_section.get("best_action"), dict) else {}
    teacher_meta = (
        teacher_label_payload.get("metadata", {})
        if isinstance(teacher_label_payload.get("metadata"), dict)
        else {}
    )

    action_name = str(best_action.get("action_name", "") or "").strip() or str(expected_action.get("action_name", "") or "").strip()
    if not action_name:
        return {}, "teacher label missing best_action.action_name"

    matched_candidate = match_manual_candidate(
        candidates,
        action_name=action_name,
        card_index=best_action.get("card_index") if isinstance(best_action.get("card_index"), int) else expected_action.get("card_index"),
        target_index=best_action.get("target_index") if isinstance(best_action.get("target_index"), int) else expected_action.get("target_index"),
        card_name=str(best_action.get("card_name", "")).strip() or str(expected_action.get("card_name", "")).strip(),
        target_name=str(best_action.get("target_name", "")).strip() or str(expected_action.get("target_name", "")).strip(),
        candidate_id=str(best_action.get("candidate_id", "")).strip() or str(expected_action.get("candidate_id", "")).strip(),
    )
    if not isinstance(matched_candidate, dict):
        return {}, (
            "teacher label does not map to any current candidate "
            f"(action={action_name} card_index={best_action.get('card_index')} target_index={best_action.get('target_index')})"
        )

    ranked_candidates = []
    for rank, item in enumerate(list(teacher_section.get("ranked_candidates", []) or []), start=1):
        if not isinstance(item, dict):
            continue
        teacher_score = item.get("teacher_score")
        if teacher_score is None:
            teacher_score = item.get("score", item.get("root_score"))
        teacher_probability = item.get("teacher_probability")
        if teacher_probability is None and isinstance(item.get("rank"), int):
            teacher_probability = round(max(0.0, 1.0 - (0.2 * float(int(item.get("rank", rank)) - 1))), 4)
        normalized_rank = int(item.get("rank", rank) or rank)
        normalized = {
            "rank": normalized_rank,
            "candidate_id": item.get("candidate_id"),
            "action_name": item.get("action_name"),
            "card_name": item.get("card_name"),
            "card_index": item.get("card_index"),
            "target_name": item.get("target_name"),
            "target_index": item.get("target_index"),
            "teacher_score": round(float(teacher_score), 4) if isinstance(teacher_score, (int, float)) else None,
            "teacher_probability": teacher_probability,
            "margin_vs_best": item.get("margin_vs_best"),
            "regret": item.get("regret"),
            "is_chosen": bool(item.get("is_chosen", normalized_rank == 1)),
        }
        ranked_candidates.append(normalized)
    if not ranked_candidates:
        ranked_candidates = build_ranked_candidates(candidates, str(matched_candidate.get("candidate_id", "") or ""))

    teacher = {
        "type": "teacher_label_asset",
        "source": "transition_teacher_label",
        "source_detail": "combat_teacher_labels",
        "confidence": expected_action.get("confidence", 1.0),
        "action_name": matched_candidate.get("action_name", action_name),
        "card_index": matched_candidate.get("card_index"),
        "target_index": matched_candidate.get("target_index"),
        "candidate_id": matched_candidate.get("candidate_id"),
        "ranked_candidates": ranked_candidates,
        "top_candidate_ids": [
            str(item.get("candidate_id", "") or "")
            for item in ranked_candidates
            if str(item.get("candidate_id", "") or "").strip()
        ],
        "teacher_solver": teacher_meta.get("teacher_solver"),
        "teacher_method": teacher_meta.get("teacher_method"),
    }
    return teacher, None


def build_row(
    entry: dict[str, Any],
    *,
    manual_label_lookup: dict[str, dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    stats: Counter[str] | None = None,
    analysis_cache: dict[str, dict[str, Any]] | None = None,
) -> dict:
    name = str(entry.get("name", "unnamed"))
    fixture_path = Path(entry["fixture_path"]).resolve()
    state = entry["state"]
    action_details = entry.get("action_details") if isinstance(entry.get("action_details"), list) else []
    analysis_key = hashlib.sha1(
        json.dumps(
            {
                "state": state,
                "action_details": action_details,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    analysis_bundle = analysis_cache.get(analysis_key) if isinstance(analysis_cache, dict) else None
    if isinstance(analysis_bundle, dict):
        rl_state = analysis_bundle.get("rl_state", {})
        light_teacher = analysis_bundle.get("light_teacher", {})
        if isinstance(stats, Counter):
            stats["analysis_cache_hits"] += 1
    else:
        rl_state = skills.query_combat_rl_state(request_state=state)
        candidates_for_cache = list(rl_state.get("candidates", []) or []) if isinstance(rl_state, dict) else []
        light_teacher, _light_teacher_warning = build_lightweight_local_teacher_payload(state, candidates_for_cache)
        analysis_bundle = {
            "rl_state": rl_state,
            "light_teacher": light_teacher,
        }
        if isinstance(analysis_cache, dict):
            analysis_cache[analysis_key] = analysis_bundle

    if not isinstance(rl_state, dict):
        raise RuntimeError(f"query_combat_rl_state failed for {name}")

    candidates = list(rl_state.get("candidates", []) or [])
    teacher: dict[str, Any] = {}
    teacher_source = ""
    teacher_label_payload = entry.get("teacher_label_payload") if isinstance(entry.get("teacher_label_payload"), dict) else None
    if isinstance(teacher_label_payload, dict):
        teacher_asset, teacher_asset_warning = build_teacher_asset_payload(candidates, teacher_label_payload)
        if teacher_asset.get("candidate_id"):
            teacher = teacher_asset
            teacher_source = "teacher_label_asset"
            if isinstance(stats, Counter):
                stats["rows_with_teacher_label_asset"] += 1
        elif isinstance(warnings, list) and teacher_asset_warning:
            warnings.append(f"{fixture_path}: {teacher_asset_warning}")
    label_entry = None
    if isinstance(manual_label_lookup, dict):
        label_entry = manual_label_lookup.get(normalize_path_key(fixture_path))
        if isinstance(label_entry, dict):
            manual_teacher, manual_warning = build_manual_teacher_payload(candidates, label_entry)
            if manual_teacher.get("candidate_id"):
                teacher = manual_teacher
                teacher_source = "manual_label_queue"
                if isinstance(stats, Counter):
                    stats["rows_with_manual_teacher"] += 1
            else:
                if isinstance(stats, Counter):
                    stats["manual_labels_unmapped"] += 1
                if isinstance(warnings, list) and manual_warning:
                    warnings.append(f"{fixture_path}: {manual_warning}")
    if not teacher.get("candidate_id"):
        teacher = analysis_bundle.get("light_teacher", {}) if isinstance(analysis_bundle, dict) else {}
        if teacher.get("candidate_id"):
            teacher_source = "local_teacher"
            if isinstance(stats, Counter):
                stats["rows_using_lightweight_local_teacher"] += 1
    if not teacher.get("candidate_id"):
        with installed_mock_state(state, action_details=action_details), local_teacher_mode():
            full_local_teacher = skills._build_combat_fast_decision(state)
        teacher = build_teacher_payload(candidates, full_local_teacher)
        if teacher.get("candidate_id"):
            teacher_source = "local_teacher"
            teacher["source_detail"] = "local_fast_decision_fallback"
            if isinstance(stats, Counter):
                stats["rows_using_full_local_teacher_fallback"] += 1
        elif isinstance(warnings, list):
            warnings.append(f"{fixture_path}: local teacher did not map to any current candidate")
    if not teacher_source:
        teacher_source = "local_teacher"

    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    metadata = {
        "floor": run.get("floor", state.get("floor")),
        "turn": state.get("turn"),
        "character_id": run.get("character_id"),
        "fixture_type": entry.get("fixture_type"),
        "teacher_source": teacher_source,
        "analysis_key": analysis_key,
        **dict(entry.get("source_metadata", {}) or {}),
    }
    if isinstance(label_entry, dict) and teacher_source == "manual_label_queue":
        metadata["manual_label_queue_id"] = label_entry.get("queue_id")
        metadata["manual_label_queue_file"] = label_entry.get("queue_file")
    if teacher_source == "teacher_label_asset":
        metadata["teacher_label_transition_id"] = metadata.get("transition_id")
        metadata["teacher_label_session_id"] = metadata.get("session_id")

    teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()
    selected_candidate = next(
        (
            candidate
            for candidate in candidates
            if isinstance(candidate, dict)
            and str(candidate.get("candidate_id", "") or "").strip() == teacher_candidate_id
        ),
        None,
    )
    targets = _build_outcome_targets(metadata)
    turn_signal = _resolve_turn_signal(
        metadata=metadata,
        observation_scalars=dict((rl_state.get("observation", {}) if isinstance(rl_state.get("observation"), dict) else {}).get("scalars", {}) or {}),
        targets=targets,
        teacher=teacher,
        selected_candidate=selected_candidate if isinstance(selected_candidate, dict) else None,
    )
    metadata["turn_signal"] = dict(turn_signal)
    metadata["turn_intent_class"] = str(turn_signal.get("turn_intent_class", "") or "")
    metadata["turn_reward"] = turn_signal.get("turn_reward")
    metadata["turn_signal_source"] = str(turn_signal.get("source", "") or "")

    return {
        "sample_type": "combat_ranking",
        "scenario_name": name,
        "fixture_path": str(fixture_path),
        "metadata": metadata,
        "observation": rl_state.get("observation", {}),
        "candidate_feature_names": rl_state.get("candidate_feature_names", []),
        "candidates": candidates,
        "teacher": teacher,
        "targets": targets,
        "training_signal": dict(turn_signal),
    }


def build_row_dedupe_key(row: dict[str, Any]) -> str:
    signature = {
        "observation": row.get("observation", {}),
        "candidate_feature_names": row.get("candidate_feature_names", []),
        "candidates": [
            {
                "candidate_id": candidate.get("candidate_id"),
                "label": candidate.get("label"),
                "action_name": candidate.get("action_name"),
                "card_index": candidate.get("card_index"),
                "target_index": candidate.get("target_index"),
                "features": candidate.get("features", {}),
            }
            for candidate in list(row.get("candidates", []) or [])
            if isinstance(candidate, dict)
        ],
        "teacher_candidate_id": dict(row.get("teacher", {}) or {}).get("candidate_id"),
    }
    raw = json.dumps(signature, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _row_dedupe_priority(row: dict[str, Any]) -> tuple[int, int, int]:
    metadata = row.get("metadata", {}) if isinstance(row.get("metadata"), dict) else {}
    teacher_source = str(metadata.get("teacher_source", "") or "").strip().lower()
    fixture_type = str(metadata.get("fixture_type", "") or "").strip().lower()
    encounter_outcome = metadata.get("encounter_outcome", {}) if isinstance(metadata.get("encounter_outcome"), dict) else {}

    source_priority = 0
    if teacher_source == "manual_label_queue":
        source_priority = 4
    elif teacher_source == "teacher_label_asset" or fixture_type == "teacher_label":
        source_priority = 3
    elif fixture_type == "smoke_scenario":
        source_priority = 2
    elif fixture_type == "captured_fixture":
        source_priority = 1

    outcome_priority = 0
    if encounter_outcome:
        outcome_priority = 1
        if isinstance(encounter_outcome.get("normalized_hp_loss"), (int, float)):
            outcome_priority = 2
        if bool(encounter_outcome.get("complete")):
            outcome_priority = 3

    teacher = row.get("teacher", {}) if isinstance(row.get("teacher"), dict) else {}
    ranked_candidates = teacher.get("ranked_candidates", []) if isinstance(teacher.get("ranked_candidates"), list) else []
    teacher_depth = len(ranked_candidates)
    return (source_priority, outcome_priority, teacher_depth)


def dedupe_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    unique_rows: list[dict[str, Any]] = []
    seen_indices: dict[str, int] = {}
    removed = 0

    for row in rows:
        dedupe_key = build_row_dedupe_key(row)
        row.setdefault("metadata", {})["dedupe_key"] = dedupe_key
        existing_index = seen_indices.get(dedupe_key)
        if existing_index is not None:
            removed += 1
            existing_row = unique_rows[existing_index]
            if _row_dedupe_priority(row) > _row_dedupe_priority(existing_row):
                unique_rows[existing_index] = row
            continue
        seen_indices[dedupe_key] = len(unique_rows)
        unique_rows.append(row)

    return unique_rows, removed


def filter_rows(
    rows: list[dict[str, Any]],
    *,
    drop_rows_without_candidates: bool = False,
    drop_rows_without_teacher_candidate: bool = False,
) -> tuple[list[dict[str, Any]], Counter[str]]:
    filtered_rows: list[dict[str, Any]] = []
    stats: Counter[str] = Counter()

    for row in rows:
        candidates = [
            candidate
            for candidate in list(row.get("candidates", []) or [])
            if isinstance(candidate, dict)
        ]
        candidate_ids = {
            str(candidate.get("candidate_id", "") or "").strip()
            for candidate in candidates
            if str(candidate.get("candidate_id", "") or "").strip()
        }
        teacher = dict(row.get("teacher", {}) or {})
        teacher_candidate_id = str(teacher.get("candidate_id", "") or "").strip()

        if drop_rows_without_candidates and not candidate_ids:
            stats["rows_removed_without_candidates"] += 1
            continue

        if drop_rows_without_teacher_candidate:
            if not teacher_candidate_id:
                stats["rows_removed_without_teacher_candidate"] += 1
                continue
            if teacher_candidate_id not in candidate_ids:
                stats["rows_removed_unmapped_teacher_candidate"] += 1
                continue

        filtered_rows.append(row)

    return filtered_rows, stats


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_existing_export_rows(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    if not path.is_file():
        return rows, warnings

    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except Exception as exc:
                warnings.append(f"Failed to parse existing output line {line_number} in {path}: {exc}")
                continue
            if not isinstance(payload, dict):
                warnings.append(f"Existing output line {line_number} in {path} is not a JSON object.")
                continue
            if str(payload.get("sample_type", "") or "").strip() != "combat_ranking":
                warnings.append(f"Skipped non-combat_ranking row at line {line_number} in {path}.")
                continue
            rows.append(payload)
    return rows, warnings


def main() -> int:
    args = parse_args()
    output_path = Path(args.output).resolve()
    requested_paths = collect_requested_paths(args)
    input_files, path_warnings = expand_json_files(requested_paths)
    warnings: list[str] = list(path_warnings)
    manual_label_lookup, label_stats, label_warnings = build_manual_label_lookup(args)
    warnings.extend(label_warnings)

    if not input_files:
        raise RuntimeError("No JSON fixture files found to export.")

    rows: list[dict[str, Any]] = []
    stats: Counter[str] = Counter()
    analysis_cache: dict[str, dict[str, Any]] = {}
    stats["requested_paths"] = len(requested_paths)
    stats["input_files"] = len(input_files)
    stats.update(label_stats)

    if args.merge_existing_output and output_path.is_file():
        existing_rows, existing_warnings = load_existing_export_rows(output_path)
        rows.extend(existing_rows)
        warnings.extend(existing_warnings)
        stats["existing_rows_loaded"] = len(existing_rows)

    for fixture_path in input_files:
        entries, entry_stats, entry_warnings = load_fixture_entries(fixture_path)
        stats.update(entry_stats)
        warnings.extend(entry_warnings)

        for entry in entries:
            row = build_row(
                entry,
                manual_label_lookup=manual_label_lookup,
                warnings=warnings,
                stats=stats,
                analysis_cache=analysis_cache,
            )
            rows.append(row)

    deduped_rows = rows
    removed_duplicates = 0
    if not args.no_dedupe:
        deduped_rows, removed_duplicates = dedupe_rows(rows)

    filtered_rows = deduped_rows
    filter_stats: Counter[str] = Counter()
    if args.drop_rows_without_candidates or args.drop_rows_without_teacher_candidate:
        filtered_rows, filter_stats = filter_rows(
            deduped_rows,
            drop_rows_without_candidates=args.drop_rows_without_candidates,
            drop_rows_without_teacher_candidate=args.drop_rows_without_teacher_candidate,
        )
        stats.update(filter_stats)

    write_jsonl(output_path, filtered_rows)

    print(f"Requested paths: {len(requested_paths)}")
    for path in requested_paths:
        print(f"  - {path}")
    print(f"JSON files scanned: {stats['input_files']}")
    print(f"Fixture items seen: {stats['items_seen']}")
    print(f"Combat items exported before dedupe: {len(rows)}")
    print(f"Non-combat items skipped: {stats['items_non_combat']}")
    print(f"Terminal combat items skipped: {stats['items_terminal_combat']}")
    print(f"Invalid items skipped: {stats['items_invalid']}")
    print(f"Duplicate rows removed: {removed_duplicates}")
    if args.drop_rows_without_candidates or args.drop_rows_without_teacher_candidate:
        print(
            "Quality rows removed: "
            f"{stats['rows_removed_without_candidates'] + stats['rows_removed_without_teacher_candidate'] + stats['rows_removed_unmapped_teacher_candidate']}"
        )
        if stats["rows_removed_without_candidates"]:
            print(f"  - without candidates: {stats['rows_removed_without_candidates']}")
        if stats["rows_removed_without_teacher_candidate"]:
            print(f"  - without teacher candidate: {stats['rows_removed_without_teacher_candidate']}")
        if stats["rows_removed_unmapped_teacher_candidate"]:
            print(f"  - unmapped teacher candidate: {stats['rows_removed_unmapped_teacher_candidate']}")
    print(f"Rows written: {len(filtered_rows)}")
    if stats["existing_rows_loaded"]:
        print(f"Existing exported rows merged: {stats['existing_rows_loaded']}")
    if stats["approved_manual_labels"]:
        print(f"Approved manual labels loaded: {stats['approved_manual_labels']}")
        print(f"Rows using manual teacher: {stats['rows_with_manual_teacher']}")
        print(f"Manual labels unmapped: {stats['manual_labels_unmapped']}")
    if stats["source_smoke_scenario"]:
        print(f"Smoke combat items: {stats['source_smoke_scenario']}")
    if stats["source_captured_fixture"]:
        print(f"Captured combat items: {stats['source_captured_fixture']}")
    if stats["source_teacher_label"]:
        print(f"Teacher-label combat items: {stats['source_teacher_label']}")
    if stats["rows_with_teacher_label_asset"]:
        print(f"Rows using teacher-label asset: {stats['rows_with_teacher_label_asset']}")
    if stats["rows_using_lightweight_local_teacher"]:
        print(f"Rows using lightweight local teacher: {stats['rows_using_lightweight_local_teacher']}")
    if stats["rows_using_full_local_teacher_fallback"]:
        print(f"Rows using full local teacher fallback: {stats['rows_using_full_local_teacher_fallback']}")
    if stats["analysis_cache_hits"]:
        print(f"Repeated-state analysis cache hits: {stats['analysis_cache_hits']}")
    if stats["source_raw_state"]:
        print(f"Raw-state combat items: {stats['source_raw_state']}")
    if stats["source_state_wrapper"]:
        print(f"Wrapped-state combat items: {stats['source_state_wrapper']}")
    print(f"Output: {output_path}")

    if warnings:
        print("Warnings:")
        for item in warnings[:20]:
            print(f"  - {item}")
        if len(warnings) > 20:
            print(f"  - ... {len(warnings) - 20} more warnings")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
