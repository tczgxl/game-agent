from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator


DEFAULT_RUNTIME_COMBAT_CONFIG: dict[str, Any] = {
    "mode": "local",
    "policy_path": "",
    "rl_min_confidence": 0.65,
    "teacher_max_candidates": 6,
    "teacher_min_preview_confidence": 0.72,
    "teacher_max_uncertainty": 0.40,
}

_VALID_MODES = {"local", "rl", "teacher", "hybrid"}


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        text = str(value or "").strip()
        return int(text) if text else None
    except (TypeError, ValueError):
        return None


def _float_or_default(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clean_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in _VALID_MODES else ""


def _env_value(name: str) -> str:
    return str(os.getenv(name, "") or "").strip()


def _unique_actions(actions: list[str] | None) -> list[str]:
    unique: list[str] = []
    for item in list(actions or []):
        name = str(item or "").strip()
        if name and name not in unique:
            unique.append(name)
    return unique


def _available_actions_from_state(state: dict[str, Any]) -> list[str]:
    raw_actions = state.get("available_actions", []) if isinstance(state, dict) else []
    if not isinstance(raw_actions, list):
        return []
    return _unique_actions([str(item or "").strip() for item in raw_actions])


def _enemy_intent_damage(enemy: dict[str, Any]) -> int:
    intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
    total = 0
    for intent in intents:
        if not isinstance(intent, dict):
            continue
        damage = _int_or_none(intent.get("total_damage"))
        if isinstance(damage, int) and damage > 0:
            total += damage
    return total


def _combat_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []

    player_snapshot = {
        "current_hp": _int_or_none(player.get("current_hp", run.get("current_hp", state.get("current_hp")))),
        "max_hp": _int_or_none(player.get("max_hp", run.get("max_hp", state.get("max_hp")))),
        "block": _int_or_none(player.get("block", combat.get("block", state.get("block")))),
        "energy": _int_or_none(player.get("energy", combat.get("energy", state.get("energy")))),
        "incoming_damage": _int_or_none(combat.get("incoming_damage", state.get("incoming_damage"))),
    }

    enemy_snapshot: list[dict[str, Any]] = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        enemy_snapshot.append(
            {
                "index": _int_or_none(enemy.get("index")),
                "name": str(enemy.get("name", "") or "").strip(),
                "current_hp": _int_or_none(enemy.get("current_hp")),
                "max_hp": _int_or_none(enemy.get("max_hp")),
                "intent_damage": _enemy_intent_damage(enemy),
            }
        )

    if not isinstance(player_snapshot.get("incoming_damage"), int):
        player_snapshot["incoming_damage"] = sum(
            int(enemy.get("intent_damage", 0) or 0)
            for enemy in enemy_snapshot
            if isinstance(enemy, dict)
        )

    return {
        "player": player_snapshot,
        "enemies": enemy_snapshot,
    }


def _combat_preview_summary(preview: dict[str, Any]) -> dict[str, Any]:
    return {
        "projected_damage": _int_or_none(preview.get("projected_damage")),
        "projected_block_delta": _int_or_none(preview.get("projected_block_delta")),
        "projected_unblocked_after": _int_or_none(preview.get("projected_unblocked_after")),
        "projected_incoming_after": _int_or_none(preview.get("projected_incoming_after")),
        "projected_block_after": _int_or_none(preview.get("projected_block_after")),
        "remaining_energy": _int_or_none(preview.get("remaining_energy")),
        "projected_kill_count": _int_or_none(preview.get("projected_kill_count")),
        "target_name": str(preview.get("target_name", "") or "").strip(),
    }


def _format_target_name(target_index: int | None, target_name: Any) -> str:
    name = str(target_name or "").strip()
    if isinstance(target_index, int):
        return f"{target_index}:{name}" if name else str(target_index)
    return name


def default_combat_policy_path(adapter_dir: str | Path | None = None) -> str:
    if adapter_dir:
        base_dir = Path(adapter_dir).resolve()
    else:
        base_dir = Path(__file__).resolve().parents[1]
    candidates = [
        base_dir / "runtime" / "promoted_policy" / "combat_mlp_ranker_policy.json",
        base_dir / "runtime" / "promoted_policy" / "combat_linear_ranker_policy.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    return ""


def should_enable_runtime_combat_bridge(
    *,
    interaction_mode: str = "",
    action_permission: str = "",
    config: dict[str, Any] | None = None,
) -> bool:
    configured_mode = _clean_mode((config or {}).get("mode")) if isinstance(config, dict) else ""
    if configured_mode:
        return configured_mode != "local"

    env_mode = _clean_mode(_env_value("STS2_COMBAT_RUNTIME_MODE"))
    if env_mode:
        return env_mode != "local"

    return str(action_permission or "").strip() == "auto_action" or str(interaction_mode or "").strip() == "autopilot"


def resolve_runtime_combat_config(
    *,
    interaction_mode: str = "",
    action_permission: str = "",
    config: dict[str, Any] | None = None,
    adapter_dir: str | Path | None = None,
) -> dict[str, Any]:
    raw_config = dict(config or {}) if isinstance(config, dict) else {}
    resolved = dict(DEFAULT_RUNTIME_COMBAT_CONFIG)

    configured_mode = _clean_mode(raw_config.get("mode"))
    env_mode = _clean_mode(_env_value("STS2_COMBAT_RUNTIME_MODE"))
    if configured_mode:
        resolved["mode"] = configured_mode
    elif env_mode:
        resolved["mode"] = env_mode
    elif should_enable_runtime_combat_bridge(
        interaction_mode=interaction_mode,
        action_permission=action_permission,
    ):
        resolved["mode"] = "hybrid"

    configured_policy = str(raw_config.get("policy_path", "") or "").strip()
    env_policy = _env_value("STS2_RL_POLICY_PATH")
    if configured_policy:
        resolved["policy_path"] = configured_policy
    elif env_policy:
        resolved["policy_path"] = env_policy
    elif resolved["mode"] != "local":
        resolved["policy_path"] = default_combat_policy_path(adapter_dir=adapter_dir)

    resolved["rl_min_confidence"] = _float_or_default(
        raw_config.get("rl_min_confidence", _env_value("STS2_RL_MIN_CONFIDENCE") or resolved["rl_min_confidence"]),
        float(DEFAULT_RUNTIME_COMBAT_CONFIG["rl_min_confidence"]),
    )
    resolved["teacher_max_candidates"] = max(
        1,
        int(
            _float_or_default(
                raw_config.get(
                    "teacher_max_candidates",
                    _env_value("STS2_COMBAT_TEACHER_MAX_CANDIDATES") or resolved["teacher_max_candidates"],
                ),
                float(DEFAULT_RUNTIME_COMBAT_CONFIG["teacher_max_candidates"]),
            )
        ),
    )
    resolved["teacher_min_preview_confidence"] = _float_or_default(
        raw_config.get(
            "teacher_min_preview_confidence",
            _env_value("STS2_COMBAT_TEACHER_MIN_PREVIEW_CONFIDENCE")
            or resolved["teacher_min_preview_confidence"],
        ),
        float(DEFAULT_RUNTIME_COMBAT_CONFIG["teacher_min_preview_confidence"]),
    )
    resolved["teacher_max_uncertainty"] = _float_or_default(
        raw_config.get(
            "teacher_max_uncertainty",
            _env_value("STS2_COMBAT_TEACHER_MAX_UNCERTAINTY") or resolved["teacher_max_uncertainty"],
        ),
        float(DEFAULT_RUNTIME_COMBAT_CONFIG["teacher_max_uncertainty"]),
    )
    return resolved


@contextmanager
def _temporary_rl_policy_env(policy_path: str | None, min_confidence: float | None) -> Iterator[None]:
    original_policy_path = os.environ.get("STS2_RL_POLICY_PATH")
    original_min_confidence = os.environ.get("STS2_RL_MIN_CONFIDENCE")

    if str(policy_path or "").strip():
        os.environ["STS2_RL_POLICY_PATH"] = str(policy_path).strip()
    else:
        os.environ.pop("STS2_RL_POLICY_PATH", None)

    if isinstance(min_confidence, (int, float)):
        os.environ["STS2_RL_MIN_CONFIDENCE"] = str(float(min_confidence))
    else:
        os.environ.pop("STS2_RL_MIN_CONFIDENCE", None)

    try:
        yield
    finally:
        if original_policy_path is not None:
            os.environ["STS2_RL_POLICY_PATH"] = original_policy_path
        else:
            os.environ.pop("STS2_RL_POLICY_PATH", None)

        if original_min_confidence is not None:
            os.environ["STS2_RL_MIN_CONFIDENCE"] = original_min_confidence
        else:
            os.environ.pop("STS2_RL_MIN_CONFIDENCE", None)


def _decision_type(action_name: str) -> str:
    return "combat_end_turn" if action_name == "end_turn" else "combat_play_card"


def _action_name_from_decision(decision: dict[str, Any] | None) -> str:
    if not isinstance(decision, dict):
        return ""
    return str(decision.get("action_name", "") or "").strip().lower()


def _preview_summary_from_decision(decision: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(decision, dict):
        return {}
    preview = decision.get("preview_summary")
    return dict(preview) if isinstance(preview, dict) else {}


def _visible_gap_from_decision(decision: dict[str, Any] | None) -> int | None:
    if not isinstance(decision, dict):
        return None
    snapshot = decision.get("combat_snapshot")
    if not isinstance(snapshot, dict):
        return None
    player = snapshot.get("player")
    if not isinstance(player, dict):
        return None
    incoming = _int_or_none(player.get("incoming_damage"))
    block = _int_or_none(player.get("block"))
    if not isinstance(incoming, int):
        return None
    return max(0, incoming - (block or 0))


def _mark_local_override(
    decision: dict[str, Any] | None,
    *,
    remote_decision: dict[str, Any] | None,
    reason: str,
) -> dict[str, Any] | None:
    if not isinstance(decision, dict):
        return None
    marked = dict(decision)
    debug_summary = dict(marked.get("debug_summary", {}) or {})
    runtime_bridge = dict(debug_summary.get("runtime_bridge", {}) or {})
    runtime_bridge["override_remote_source"] = str((remote_decision or {}).get("source", "") or "").strip()
    runtime_bridge["override_reason"] = reason
    debug_summary["runtime_bridge"] = runtime_bridge
    marked["debug_summary"] = debug_summary
    return marked


def _should_prefer_local_decision(
    local_decision: dict[str, Any] | None,
    remote_decision: dict[str, Any] | None,
) -> bool:
    local_action = _action_name_from_decision(local_decision)
    remote_action = _action_name_from_decision(remote_decision)
    if local_action != "play_card":
        return False
    if not isinstance(_int_or_none((local_decision or {}).get("card_index")), int):
        return False
    if remote_action == "end_turn":
        return True
    if remote_action != "play_card":
        return False

    local_preview = _preview_summary_from_decision(local_decision)
    remote_preview = _preview_summary_from_decision(remote_decision)
    local_gap = _int_or_none(local_preview.get("projected_unblocked_after"))
    remote_gap = _int_or_none(remote_preview.get("projected_unblocked_after"))
    if not isinstance(local_gap, int) or not isinstance(remote_gap, int):
        return False

    current_gap = _visible_gap_from_decision(local_decision)
    if not isinstance(current_gap, int) or current_gap < 4:
        return False

    local_kills = _int_or_none(local_preview.get("projected_kill_count")) or 0
    remote_kills = _int_or_none(remote_preview.get("projected_kill_count")) or 0
    local_confidence = _float_or_default((local_decision or {}).get("confidence"), 0.0)
    remote_confidence = _float_or_default((remote_decision or {}).get("confidence"), 0.0)
    if remote_kills > local_kills:
        return False
    if local_confidence + 0.02 < remote_confidence:
        return False
    return local_gap + 3 <= remote_gap and local_gap <= max(2, current_gap // 2)


def _augment_local_decision(
    decision: dict[str, Any] | None,
    *,
    state: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any] | None:
    if not isinstance(decision, dict):
        return None

    enriched = dict(decision)
    target_index = _int_or_none(enriched.get("target_index"))
    target_name = _format_target_name(target_index, enriched.get("target_name"))
    if target_name:
        enriched["target_name"] = target_name

    if not isinstance(enriched.get("combat_snapshot"), dict):
        enriched["combat_snapshot"] = _combat_snapshot(state)

    debug_summary = dict(enriched.get("debug_summary", {}) or {})
    debug_summary["runtime_bridge"] = {
        "mode": str(config.get("mode", "local") or "local"),
        "source": str(enriched.get("source", "local_combat_rules") or "local_combat_rules"),
        "policy_path": str(config.get("policy_path", "") or "").strip(),
    }
    enriched["debug_summary"] = debug_summary
    return enriched


def _build_teacher_decision(
    *,
    state: dict[str, Any],
    actions: list[str],
    config: dict[str, Any],
    teacher_query: Callable[..., Any] | None,
) -> dict[str, Any] | None:
    if not callable(teacher_query):
        return None

    payload = teacher_query(
        request_state=state,
        max_candidates=int(config.get("teacher_max_candidates", 6) or 6),
    )
    if not isinstance(payload, dict) or not bool(payload.get("available")):
        return None

    ranked_candidates = [item for item in list(payload.get("ranked_candidates", []) or []) if isinstance(item, dict)]
    top_candidate = ranked_candidates[0] if ranked_candidates else payload.get("best_action")
    if not isinstance(top_candidate, dict):
        return None

    action_name = str(top_candidate.get("action_name", "") or "").strip()
    if not action_name or action_name not in set(actions):
        return None

    preview = dict(top_candidate.get("preview", {}) or {})
    summary_metadata = dict(top_candidate.get("summary_metadata", {}) or {})
    preview_confidence = _float_or_default(
        preview.get("confidence", top_candidate.get("confidence")),
        0.0,
    )
    uncertainty = _float_or_default(summary_metadata.get("uncertainty"), 1.0)
    if preview_confidence < float(config.get("teacher_min_preview_confidence", 0.72) or 0.72):
        return None
    if uncertainty > float(config.get("teacher_max_uncertainty", 0.40) or 0.40):
        return None

    encounter_profile = payload.get("encounter_profile", {}) if isinstance(payload.get("encounter_profile"), dict) else {}
    encounter_name = str(
        encounter_profile.get("display_name", "")
        or encounter_profile.get("profile_id", "")
        or ""
    ).strip()
    raw_label = (
        preview.get("label")
        or top_candidate.get("card_name")
        or top_candidate.get("label")
        or action_name
    )
    label = str(raw_label or action_name).strip()
    card_name = str(top_candidate.get("card_name", "") or label).strip()
    target_index = _int_or_none(top_candidate.get("target_index"))
    target_name = _format_target_name(target_index, top_candidate.get("target_name", preview.get("target_name", "")))

    reasons: list[str] = []
    if encounter_name:
        reasons.append(f"Teacher rollout for {encounter_name} preferred this line.")
    reason_text = str(top_candidate.get("reason", "") or preview.get("reason", "")).strip()
    if reason_text:
        reasons.append(reason_text)
    if not reasons:
        reasons.append("Encounter-specific visible rollout preferred this combat action.")

    decision = {
        "type": _decision_type(action_name),
        "label": "End Turn" if action_name == "end_turn" else label,
        "action_name": action_name,
        "card_name": card_name,
        "confidence": preview_confidence,
        "source": "combat_teacher_rollout",
        "reasons": reasons[:2],
        "encounter_name": encounter_name,
        "target_index": target_index,
        "target_name": target_name,
        "preview_summary": _combat_preview_summary(preview),
        "combat_snapshot": _combat_snapshot(state),
        "debug_summary": {
            "runtime_bridge": {
                "mode": str(config.get("mode", "hybrid") or "hybrid"),
                "source": "combat_teacher_rollout",
                "encounter_name": encounter_name,
                "uncertainty": uncertainty,
            }
        },
    }
    if action_name == "play_card":
        card_index = _int_or_none(top_candidate.get("card_index"))
        if not isinstance(card_index, int):
            return None
        decision["card_index"] = card_index
    return decision


def _build_rl_decision(
    *,
    state: dict[str, Any],
    actions: list[str],
    config: dict[str, Any],
    rl_query: Callable[..., Any] | None,
) -> dict[str, Any] | None:
    if not callable(rl_query):
        return None

    with _temporary_rl_policy_env(
        str(config.get("policy_path", "") or "").strip(),
        _float_or_default(config.get("rl_min_confidence"), float(DEFAULT_RUNTIME_COMBAT_CONFIG["rl_min_confidence"])),
    ):
        payload = rl_query(request_state=state)

    if not isinstance(payload, dict):
        return None

    selected_step = payload.get("selected_step")
    if not isinstance(selected_step, dict):
        return None

    action_name = str(selected_step.get("action_name", "") or "").strip()
    if not action_name or action_name not in set(actions):
        return None

    policy = payload.get("policy", {}) if isinstance(payload.get("policy"), dict) else {}
    preview = dict(selected_step.get("preview", {}) or {})
    policy_name = str(
        selected_step.get("policy_name", "")
        or policy.get("policy_name", "")
        or Path(str(policy.get("path", "") or "")).stem
        or "combat_policy"
    ).strip()
    reason_text = str(
        selected_step.get("policy_reason", "")
        or selected_step.get("reason", "")
        or preview.get("reason", "")
    ).strip()

    target_index = _int_or_none(selected_step.get("target_index"))
    target_name = _format_target_name(target_index, selected_step.get("target_name", preview.get("target_name", "")))
    label = str(
        selected_step.get("label")
        or selected_step.get("card_name")
        or selected_step.get("action_name")
        or action_name
    ).strip()
    reasons = [f"RL policy {policy_name} ranked this action highest."]
    if reason_text:
        reasons.append(reason_text)

    decision = {
        "type": _decision_type(action_name),
        "label": "End Turn" if action_name == "end_turn" else label,
        "action_name": action_name,
        "card_name": str(selected_step.get("card_name", "") or label).strip(),
        "confidence": _float_or_default(selected_step.get("confidence"), 0.0),
        "source": "combat_rl_policy",
        "reasons": reasons[:2],
        "policy_name": policy_name,
        "target_index": target_index,
        "target_name": target_name,
        "preview_summary": _combat_preview_summary(preview),
        "combat_snapshot": _combat_snapshot(state),
        "debug_summary": {
            "runtime_bridge": {
                "mode": str(config.get("mode", "hybrid") or "hybrid"),
                "source": "combat_rl_policy",
                "policy_name": policy_name,
                "policy_path": str(config.get("policy_path", "") or "").strip(),
            },
            "rl_policy": dict((selected_step.get("policy_debug", {}) or {})),
        },
    }
    if action_name == "play_card":
        card_index = _int_or_none(selected_step.get("card_index"))
        if not isinstance(card_index, int):
            return None
        decision["card_index"] = card_index
    return decision


def build_runtime_combat_bridge_decision(
    state: dict[str, Any],
    *,
    actions: list[str] | None = None,
    interaction_mode: str = "",
    action_permission: str = "",
    config: dict[str, Any] | None = None,
    local_builder: Callable[..., Any] | None = None,
    teacher_query: Callable[..., Any] | None = None,
    rl_query: Callable[..., Any] | None = None,
    adapter_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    resolved_config = resolve_runtime_combat_config(
        interaction_mode=interaction_mode,
        action_permission=action_permission,
        config=config,
        adapter_dir=adapter_dir,
    )
    action_names = _unique_actions(actions) or _available_actions_from_state(state)
    local_cache: dict[str, Any] = {"ready": False, "decision": None}

    def build_local_fallback() -> dict[str, Any] | None:
        if not bool(local_cache.get("ready")):
            local_cache["ready"] = True
            if not callable(local_builder):
                local_cache["decision"] = None
            else:
                with _temporary_rl_policy_env("", None):
                    local_decision = local_builder(state)
                local_cache["decision"] = _augment_local_decision(local_decision, state=state, config=resolved_config)
        decision = local_cache.get("decision")
        return dict(decision) if isinstance(decision, dict) else None

    mode = str(resolved_config.get("mode", "local") or "local").strip().lower()
    if mode == "local":
        return build_local_fallback()

    if mode in {"teacher", "hybrid"}:
        teacher_decision = _build_teacher_decision(
            state=state,
            actions=action_names,
            config=resolved_config,
            teacher_query=teacher_query,
        )
        if teacher_decision is not None:
            local_decision = build_local_fallback()
            if _should_prefer_local_decision(local_decision, teacher_decision):
                return _mark_local_override(
                    local_decision,
                    remote_decision=teacher_decision,
                    reason="prefer_lower_visible_damage_gap",
                )
            return teacher_decision

    if mode in {"rl", "teacher", "hybrid"}:
        rl_decision = _build_rl_decision(
            state=state,
            actions=action_names,
            config=resolved_config,
            rl_query=rl_query,
        )
        if rl_decision is not None:
            local_decision = build_local_fallback()
            if _should_prefer_local_decision(local_decision, rl_decision):
                return _mark_local_override(
                    local_decision,
                    remote_decision=rl_decision,
                    reason="prefer_lower_visible_damage_gap",
                )
            return rl_decision

    return build_local_fallback()
