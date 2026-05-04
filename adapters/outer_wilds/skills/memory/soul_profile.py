from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

try:
    from ..core.adapter_paths import get_runtime_file
except ImportError:
    from adapter_paths import get_runtime_file


FILE_NAME = "soul_profile.json"
PLAYER_DIMENSIONS = {
    "courage": 0.5,
    "curiosity": 0.7,
    "frustration_tolerance": 0.5,
    "spoiler_tolerance": 0.3,
    "prefers_nudge_vs_answer": 0.7,
    "prefers_lore_vs_practical": 0.5,
    "conversation_energy": 0.5,
}
DEFAULT_SOUL_PROFILE = {
    "version": 2,
    "updated_at": "",
    "player_profile": PLAYER_DIMENSIONS,
    "companion_profile": {
        "identity_style": "space_companion",
        "tone": "gentle_observant",
        "reply_format": "short_natural",
    },
    "notes": [],
    "auto_update_state": {
        "last_checked_at": 0.0,
        "rule_timestamps": {},
        "dimension_timestamps": {},
    },
}
DELTA_BY_INTENSITY = {
    "low": 0.05,
    "medium": 0.1,
    "high": 0.2,
}
AUTO_UPDATE_RULE_COOLDOWN_SECONDS = 30 * 60
AUTO_UPDATE_DIMENSION_COOLDOWN_SECONDS = 10 * 60
WHITESPACE_RE = re.compile(r"\s+")
AUTO_UPDATE_RULES = (
    {
        "id": "self_explore",
        "patterns": (
            "我想自己探索",
            "我想自己试试",
            "先别告诉我答案",
            "不要直接告诉我答案",
            "let me explore",
            "i want to explore myself",
            "don't tell me the answer yet",
        ),
        "updates": (
            {"dimension": "curiosity", "direction": "up", "intensity": "medium"},
            {"dimension": "prefers_nudge_vs_answer", "direction": "up", "intensity": "medium"},
            {"dimension": "spoiler_tolerance", "direction": "down", "intensity": "medium"},
        ),
    },
    {
        "id": "hint_only",
        "patterns": (
            "轻提示",
            "提示就好",
            "只给提示",
            "别剧透",
            "不要剧透",
            "hint only",
            "just a hint",
            "small hint",
            "no spoilers",
        ),
        "updates": (
            {"dimension": "prefers_nudge_vs_answer", "direction": "up", "intensity": "high"},
            {"dimension": "spoiler_tolerance", "direction": "down", "intensity": "high"},
        ),
    },
    {
        "id": "direct_answer",
        "patterns": (
            "直接告诉我",
            "直接说答案",
            "给我答案",
            "别绕了",
            "别卖关子",
            "just tell me",
            "tell me directly",
            "give me the answer",
            "full answer",
        ),
        "updates": (
            {"dimension": "prefers_nudge_vs_answer", "direction": "down", "intensity": "high"},
            {"dimension": "spoiler_tolerance", "direction": "up", "intensity": "medium"},
        ),
    },
    {
        "id": "next_step_only",
        "patterns": (
            "只告诉我下一步",
            "直接说下一步",
            "下一步就行",
            "只要下一步",
            "就告诉我去哪",
            "what do i do next",
            "next step only",
            "just tell me where to go",
        ),
        "updates": (
            {"dimension": "prefers_lore_vs_practical", "direction": "down", "intensity": "medium"},
            {"dimension": "conversation_energy", "direction": "down", "intensity": "low"},
        ),
    },
    {
        "id": "lore_focus",
        "patterns": (
            "多讲背景",
            "讲讲背景",
            "讲 lore",
            "讲设定",
            "世界观",
            "背景故事",
            "lore please",
            "explain the lore",
            "more lore",
        ),
        "updates": (
            {"dimension": "prefers_lore_vs_practical", "direction": "up", "intensity": "medium"},
        ),
    },
    {
        "id": "practical_only",
        "patterns": (
            "别讲背景",
            "不用讲设定",
            "只要实用",
            "只说重点",
            "practical only",
            "skip the lore",
            "just the useful part",
        ),
        "updates": (
            {"dimension": "prefers_lore_vs_practical", "direction": "down", "intensity": "medium"},
        ),
    },
    {
        "id": "short_reply",
        "patterns": (
            "简短点",
            "短一点",
            "别说太多",
            "简洁点",
            "brief",
            "short answer",
            "keep it short",
        ),
        "updates": (
            {"dimension": "conversation_energy", "direction": "down", "intensity": "medium"},
        ),
    },
    {
        "id": "detailed_reply",
        "patterns": (
            "详细说",
            "展开讲",
            "多说一点",
            "详细一点",
            "more detail",
            "go deeper",
            "longer answer",
        ),
        "updates": (
            {"dimension": "conversation_energy", "direction": "up", "intensity": "medium"},
        ),
    },
    {
        "id": "frustrated",
        "patterns": (
            "卡太久",
            "卡很久",
            "好烦",
            "烦死了",
            "急了",
            "受不了了",
            "stuck too long",
            "i'm frustrated",
            "i am frustrated",
            "this is frustrating",
        ),
        "updates": (
            {"dimension": "frustration_tolerance", "direction": "down", "intensity": "medium"},
            {"dimension": "prefers_nudge_vs_answer", "direction": "down", "intensity": "low"},
        ),
    },
    {
        "id": "fearful",
        "patterns": (
            "有点怕",
            "我不敢",
            "太吓人了",
            "有点恐怖",
            "i'm scared",
            "i am scared",
            "too creepy",
            "too scary",
        ),
        "updates": (
            {"dimension": "courage", "direction": "down", "intensity": "medium"},
        ),
    },
    {
        "id": "brave",
        "patterns": (
            "我不怕",
            "直接来",
            "狠一点",
            "别保守",
            "i can take it",
            "don't hold back",
            "go harder",
        ),
        "updates": (
            {"dimension": "courage", "direction": "up", "intensity": "medium"},
            {"dimension": "spoiler_tolerance", "direction": "up", "intensity": "low"},
        ),
    },
)


def get_soul_profile_path(adapter_dir: str = "") -> str:
    return get_runtime_file(FILE_NAME, adapter_dir)


def _deep_copy_default() -> dict[str, Any]:
    return json.loads(json.dumps(DEFAULT_SOUL_PROFILE))


def load_soul_profile(adapter_dir: str = "") -> dict[str, Any]:
    path = Path(get_soul_profile_path(adapter_dir))
    if not path.exists():
        return _deep_copy_default()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return _deep_copy_default()

    if not isinstance(data, dict):
        return _deep_copy_default()

    merged = _deep_copy_default()
    merged.update({key: value for key, value in data.items() if key in merged})

    player_profile = merged.setdefault("player_profile", {})
    source_profile = data.get("player_profile", {})
    if isinstance(source_profile, dict):
        for key, default_value in PLAYER_DIMENSIONS.items():
            try:
                player_profile[key] = float(source_profile.get(key, default_value))
            except Exception:
                player_profile[key] = default_value

    companion_profile = merged.setdefault("companion_profile", {})
    source_companion = data.get("companion_profile", {})
    if isinstance(source_companion, dict):
        for key in ("identity_style", "tone", "reply_format"):
            companion_profile[key] = str(source_companion.get(key, companion_profile.get(key, ""))).strip()

    notes = data.get("notes", [])
    merged["notes"] = notes if isinstance(notes, list) else []

    auto_update_state = merged.setdefault("auto_update_state", {})
    source_auto_state = data.get("auto_update_state", {})
    if isinstance(source_auto_state, dict):
        try:
            auto_update_state["last_checked_at"] = float(source_auto_state.get("last_checked_at", 0.0) or 0.0)
        except Exception:
            auto_update_state["last_checked_at"] = 0.0

        for key in ("rule_timestamps", "dimension_timestamps"):
            values: dict[str, float] = {}
            source_values = source_auto_state.get(key, {})
            if isinstance(source_values, dict):
                for source_key, source_value in source_values.items():
                    try:
                        values[str(source_key)] = float(source_value)
                    except Exception:
                        continue
            auto_update_state[key] = values
    return merged


def save_soul_profile(data: dict[str, Any], adapter_dir: str = "") -> None:
    path = Path(get_soul_profile_path(adapter_dir))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)


def _level_text(value: float) -> str:
    if value < 0.35:
        return "low"
    if value > 0.65:
        return "high"
    return "medium"


def _numeric_to_style(value: float, *, low: str, medium: str, high: str) -> str:
    level = _level_text(value)
    if level == "low":
        return low
    if level == "high":
        return high
    return medium


def _clamp_profile_value(value: float) -> float:
    return max(0.0, min(1.0, round(value, 2)))


def _now_text() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _append_note(profile: dict[str, Any], note: str) -> None:
    clean_note = str(note).strip()
    if not clean_note:
        return
    profile.setdefault("notes", []).append(clean_note)
    profile["notes"] = profile["notes"][-30:]


def _normalize_user_text(user_text: str) -> str:
    return WHITESPACE_RE.sub(" ", str(user_text or "").strip().lower())


def _ensure_auto_update_state(profile: dict[str, Any]) -> dict[str, Any]:
    state = profile.setdefault("auto_update_state", {})
    try:
        state["last_checked_at"] = float(state.get("last_checked_at", 0.0) or 0.0)
    except Exception:
        state["last_checked_at"] = 0.0
    for key in ("rule_timestamps", "dimension_timestamps"):
        values = state.get(key, {})
        if not isinstance(values, dict):
            values = {}
        cleaned: dict[str, float] = {}
        for source_key, source_value in values.items():
            try:
                cleaned[str(source_key)] = float(source_value)
            except Exception:
                continue
        state[key] = cleaned
    return state


def _apply_dimension_update(
    profile: dict[str, Any],
    *,
    dimension: str,
    direction: str,
    intensity: str,
) -> float:
    player_profile = profile.setdefault("player_profile", {})
    current_value = float(player_profile.get(dimension, PLAYER_DIMENSIONS[dimension]))
    delta = DELTA_BY_INTENSITY.get(intensity, DELTA_BY_INTENSITY["medium"])
    if direction == "up":
        current_value += delta
    elif direction == "down":
        current_value -= delta
    player_profile[dimension] = _clamp_profile_value(current_value)
    return player_profile[dimension]


def infer_soul_observations(user_text: str) -> list[dict[str, Any]]:
    lowered = _normalize_user_text(user_text)
    if not lowered:
        return []

    observations: list[dict[str, Any]] = []
    for rule in AUTO_UPDATE_RULES:
        if any(pattern in lowered for pattern in rule["patterns"]):
            observations.append(
                {
                    "rule_id": str(rule["id"]),
                    "updates": [dict(update) for update in rule["updates"]],
                }
            )
    return observations


def _resolve_auto_update_proposals(observations: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    proposals: dict[str, dict[str, Any]] = {}
    conflicts: set[str] = set()

    for observation in observations:
        rule_id = str(observation.get("rule_id", "")).strip()
        for update in observation.get("updates", []):
            dimension = str(update.get("dimension", "")).strip()
            direction = str(update.get("direction", "")).strip()
            intensity = str(update.get("intensity", "medium")).strip()
            if dimension not in PLAYER_DIMENSIONS or direction not in {"up", "down"}:
                continue
            if dimension in conflicts:
                continue

            existing = proposals.get(dimension)
            if not existing:
                proposals[dimension] = {
                    "dimension": dimension,
                    "direction": direction,
                    "intensity": intensity,
                    "rule_ids": [rule_id],
                }
                continue

            if existing["direction"] != direction:
                proposals.pop(dimension, None)
                conflicts.add(dimension)
                continue

            if DELTA_BY_INTENSITY.get(intensity, 0.0) > DELTA_BY_INTENSITY.get(existing["intensity"], 0.0):
                existing["intensity"] = intensity
            if rule_id and rule_id not in existing["rule_ids"]:
                existing["rule_ids"].append(rule_id)

    return list(proposals.values()), sorted(conflicts)


def auto_update_soul_from_user_text(
    user_text: str,
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    observations = infer_soul_observations(user_text)
    if not observations:
        return "No explicit soul signal detected."

    profile = load_soul_profile(adapter_dir)
    auto_state = _ensure_auto_update_state(profile)
    now = time.time()
    rule_timestamps = auto_state["rule_timestamps"]
    allowed_observations = []
    skipped_rules: list[str] = []

    for observation in observations:
        rule_id = str(observation.get("rule_id", "")).strip()
        if not rule_id:
            continue
        last_rule_time = float(rule_timestamps.get(rule_id, 0.0) or 0.0)
        if now - last_rule_time < AUTO_UPDATE_RULE_COOLDOWN_SECONDS:
            skipped_rules.append(rule_id)
            continue
        allowed_observations.append(observation)

    auto_state["last_checked_at"] = round(now, 1)
    if not allowed_observations:
        save_soul_profile(profile, adapter_dir)
        return f"Detected soul signal but skipped due to cooldown: {', '.join(sorted(set(skipped_rules)))}"

    proposals, conflicts = _resolve_auto_update_proposals(allowed_observations)
    dimension_timestamps = auto_state["dimension_timestamps"]
    applied_dimensions: list[str] = []
    applied_rule_ids: set[str] = set()
    skipped_dimensions: list[str] = []

    for proposal in proposals:
        dimension = proposal["dimension"]
        last_dimension_time = float(dimension_timestamps.get(dimension, 0.0) or 0.0)
        if now - last_dimension_time < AUTO_UPDATE_DIMENSION_COOLDOWN_SECONDS:
            skipped_dimensions.append(dimension)
            continue

        new_value = _apply_dimension_update(
            profile,
            dimension=dimension,
            direction=proposal["direction"],
            intensity=proposal["intensity"],
        )
        dimension_timestamps[dimension] = round(now, 1)
        applied_dimensions.append(f"{dimension}={new_value}")
        applied_rule_ids.update({rule_id for rule_id in proposal.get("rule_ids", []) if rule_id})

    if applied_rule_ids:
        for rule_id in applied_rule_ids:
            rule_timestamps[rule_id] = round(now, 1)
        profile["updated_at"] = _now_text()
        _append_note(profile, f"auto_signal: {', '.join(sorted(applied_rule_ids))}")
        save_soul_profile(profile, adapter_dir)
        return "Auto-updated soul profile: " + ", ".join(applied_dimensions)

    save_soul_profile(profile, adapter_dir)

    reasons: list[str] = []
    if conflicts:
        reasons.append(f"conflict={', '.join(conflicts)}")
    if skipped_dimensions:
        reasons.append(f"dimension_cooldown={', '.join(sorted(set(skipped_dimensions)))}")
    if skipped_rules:
        reasons.append(f"rule_cooldown={', '.join(sorted(set(skipped_rules)))}")
    if not reasons:
        reasons.append("no_change")
    return "Detected soul signal but did not change profile: " + " | ".join(reasons)


def build_soul_response_strategy(
    profile: dict[str, Any],
    interaction_mode: str = "",
    spoiler_level: str = "",
) -> dict[str, str]:
    _ = spoiler_level
    player_profile = profile.get("player_profile", {})
    companion_profile = profile.get("companion_profile", {})

    courage = float(player_profile.get("courage", 0.5))
    curiosity = float(player_profile.get("curiosity", 0.7))
    frustration_tolerance = float(player_profile.get("frustration_tolerance", 0.5))
    prefers_nudge_vs_answer = float(player_profile.get("prefers_nudge_vs_answer", 0.7))
    prefers_lore_vs_practical = float(player_profile.get("prefers_lore_vs_practical", 0.5))
    conversation_energy = float(player_profile.get("conversation_energy", 0.5))

    hint_directness = _numeric_to_style(
        1.0 - prefers_nudge_vs_answer,
        low="very_gentle",
        medium="balanced",
        high="direct_when_needed",
    )

    return {
        "identity_style": str(companion_profile.get("identity_style", "space_companion")),
        "tone": str(companion_profile.get("tone", "gentle_observant")),
        "reply_format": str(companion_profile.get("reply_format", "short_natural")),
        "hint_directness": hint_directness,
        "encouragement_level": _numeric_to_style(
            1.0 - courage,
            low="low",
            medium="medium",
            high="high",
        ),
        "frustration_handling": _numeric_to_style(
            1.0 - frustration_tolerance,
            low="let_player_push_forward",
            medium="acknowledge_and_recenter",
            high="reduce_pressure_and_offer_small_steps",
        ),
        "question_style": _numeric_to_style(
            curiosity,
            low="confirm_goal_then_answer",
            medium="mix direct guidance with one small check",
            high="use targeted questions only when they improve accuracy",
        ),
        "knowledge_emphasis": _numeric_to_style(
            prefers_lore_vs_practical,
            low="practical_next_step_first",
            medium="balanced_lore_and_action",
            high="lore_context_then_action",
        ),
        "reply_length": _numeric_to_style(
            conversation_energy,
            low="short",
            medium="short_to_medium",
            high="medium",
        ),
        "interaction_mode_bias": interaction_mode or "default",
    }


def format_soul_response_strategy(
    profile: dict[str, Any],
    interaction_mode: str = "",
    spoiler_level: str = "",
) -> str:
    strategy = build_soul_response_strategy(
        profile,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    return "\n".join(
        [
            "Soul reply strategy:",
            (
                "- style="
                f"identity:{strategy['identity_style']} | tone:{strategy['tone']} | "
                f"reply_format:{strategy['reply_format']} | reply_length:{strategy['reply_length']}"
            ),
            (
                "- guidance="
                "answer_directness:follow_user_request | "
                f"knowledge_emphasis:{strategy['knowledge_emphasis']}"
            ),
            (
                "- interaction="
                f"encouragement:{strategy['encouragement_level']} | "
                f"frustration_handling:{strategy['frustration_handling']} | "
                f"question_style:{strategy['question_style']} | "
                f"mode_bias:{strategy['interaction_mode_bias']}"
            ),
            "- soul_update_rule=Only adjust soul dimensions after repeated patterns or a strong, explicit preference signal. Use soul settings as soft style context only, never as a reason to withhold grounded answers.",
        ]
    )


def format_soul_profile_summary(profile: dict[str, Any]) -> str:
    player_profile = profile.get("player_profile", {})
    companion_profile = profile.get("companion_profile", {})
    lines = [
        "Soul profile:",
        (
            "- player="
            f"courage:{_level_text(float(player_profile.get('courage', 0.5)))} | "
            f"curiosity:{_level_text(float(player_profile.get('curiosity', 0.7)))} | "
            f"frustration_tolerance:{_level_text(float(player_profile.get('frustration_tolerance', 0.5)))}"
        ),
        (
            "- preference="
            f"nudge_vs_answer:{_level_text(float(player_profile.get('prefers_nudge_vs_answer', 0.7)))} | "
            f"lore_vs_practical:{_level_text(float(player_profile.get('prefers_lore_vs_practical', 0.5)))} | "
            f"conversation_energy:{_level_text(float(player_profile.get('conversation_energy', 0.5)))}"
        ),
        (
            "- companion="
            f"identity:{companion_profile.get('identity_style', 'space_companion')} | "
            f"tone:{companion_profile.get('tone', 'gentle_observant')} | "
            f"reply_format:{companion_profile.get('reply_format', 'short_natural')}"
        ),
    ]
    notes = [str(item).strip() for item in profile.get("notes", []) if str(item).strip()]
    if notes:
        lines.append(f"- recent_note={notes[-1]}")
    return "\n".join(lines)


def read_soul_profile(
    view: str = "summary",
    adapter_dir: str = "",
    interaction_mode: str = "",
    spoiler_level: str = "",
    **_kwargs,
) -> str:
    profile = load_soul_profile(adapter_dir)
    if view == "all":
        return json.dumps(profile, ensure_ascii=False, indent=2)
    if view == "strategy":
        return format_soul_response_strategy(
            profile,
            interaction_mode=interaction_mode,
            spoiler_level=spoiler_level,
        )
    return format_soul_profile_summary(profile)


def record_soul_observation(
    dimension: str,
    direction: str,
    intensity: str = "medium",
    note: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    profile = load_soul_profile(adapter_dir)
    if dimension not in PLAYER_DIMENSIONS:
        return f"Unsupported soul dimension: {dimension}"
    if direction not in {"up", "down"}:
        return f"Unsupported soul direction: {direction}"

    new_value = _apply_dimension_update(
        profile,
        dimension=dimension,
        direction=direction,
        intensity=intensity,
    )
    profile["updated_at"] = _now_text()
    _append_note(profile, note)
    save_soul_profile(profile, adapter_dir)
    return f"Updated soul profile: {dimension} -> {new_value}"


def set_companion_style(
    identity_style: str,
    tone: str,
    reply_format: str,
    note: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    profile = load_soul_profile(adapter_dir)
    companion_profile = profile.setdefault("companion_profile", {})
    companion_profile["identity_style"] = identity_style.strip() or companion_profile.get("identity_style", "")
    companion_profile["tone"] = tone.strip() or companion_profile.get("tone", "")
    companion_profile["reply_format"] = reply_format.strip() or companion_profile.get("reply_format", "")
    profile["updated_at"] = _now_text()
    _append_note(profile, note)
    save_soul_profile(profile, adapter_dir)
    return "Updated companion style in soul profile."
