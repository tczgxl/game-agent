from __future__ import annotations

import json
from typing import Any

try:
    from ..memory.case_log import (
        infer_help_request_type,
        infer_missing_knowledge,
        infer_scene_context,
        is_case_candidate_turn,
    )
    from .progress_state import get_progress_snapshot
except ImportError:
    from case_log import (
        infer_help_request_type,
        infer_missing_knowledge,
        infer_scene_context,
        is_case_candidate_turn,
    )
    from progress_state import get_progress_snapshot


HIGH_URGENCY_PATTERNS = (
    "卡住",
    "急",
    "烦",
    "受不了",
    "救命",
    "stuck",
    "frustrated",
    "urgent",
)
MEDIUM_URGENCY_PATTERNS = (
    "怎么",
    "如何",
    "怎么办",
    "下一步",
    "where next",
    "what now",
    "hint",
)
IMMEDIATE_PATTERNS = (
    "现在",
    "立刻",
    "马上",
    "赶紧",
    "right now",
    "immediately",
)
def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _confidence_text(score: int) -> str:
    if score >= 4:
        return "high"
    if score >= 2:
        return "medium"
    return "low"


def _infer_urgency(user_text: str, *, help_request: bool, player_need_type: str) -> str:
    lowered = _normalize_text(user_text)
    score = 0
    if help_request:
        score += 1
    if player_need_type in {"stuck_hint", "navigation"}:
        score += 1
    if any(pattern in lowered for pattern in HIGH_URGENCY_PATTERNS):
        score += 2
    elif any(pattern in lowered for pattern in MEDIUM_URGENCY_PATTERNS):
        score += 1
    if any(pattern in lowered for pattern in IMMEDIATE_PATTERNS):
        score += 1

    if score >= 4:
        return "high"
    if score >= 2:
        return "medium"
    return "low"


def _build_tool_priority(
    *,
    help_request: bool,
    player_need_type: str,
    scene_specificity: str,
    scene_tags: list[str],
) -> list[str]:
    ordered: list[str] = ["read_scene_state", "read_progress_snapshot", "read_soul_profile"]

    if help_request and scene_specificity != "unknown":
        ordered.append("query_case_recall")
    if player_need_type == "lore_explanation" or "dlc" in scene_tags or "nomai" in scene_tags:
        ordered.append("search_ow_wiki")
    if help_request and scene_specificity != "unknown":
        ordered.append("append_case_log")

    deduped: list[str] = []
    for name in ordered:
        if name not in deduped:
            deduped.append(name)
    return deduped


def _build_response_posture(
    *,
    help_request: bool,
    player_need_type: str,
    scene_specificity: str,
    urgency: str,
) -> str:
    if not help_request:
        return "light_context_only"
    if scene_specificity == "unknown":
        return "clarify_then_guide"
    if player_need_type == "lore_explanation":
        return "explain_meaning_then_anchor_to_scene"
    if player_need_type == "navigation":
        return "direct_route_guidance" if urgency == "high" else "route_guidance"
    if urgency == "high":
        return "reduce_friction_and_be_more_direct"
    return "balanced_guidance"


def infer_scene_state(
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    interaction_mode: str = "",
    spoiler_level: str = "",
    **_kwargs,
) -> dict[str, Any]:
    snapshot = get_progress_snapshot(save_dir=save_dir)
    progress_available = bool(snapshot.get("available"))
    progress_segment = str(snapshot.get("primary_segment", {}).get("key", "")).strip() if progress_available else "unknown"
    dlc_segment = str(snapshot.get("dlc_segment", {}).get("key", "")).strip() if progress_available else "unknown"

    help_request = is_case_candidate_turn(user_text)
    player_need_type = infer_help_request_type(user_text)
    scene_context = infer_scene_context(
        user_text,
        progress_segment=progress_segment,
        dlc_segment=dlc_segment,
    )
    scene_guess = str(scene_context.get("scene_guess", "")).strip()
    scene_specificity = str(scene_context.get("specificity", "unknown")).strip() or "unknown"
    scene_tags = [item.strip() for item in str(scene_context.get("scene_tags", "")).split(",") if item.strip()]
    urgency = _infer_urgency(
        user_text,
        help_request=help_request,
        player_need_type=player_need_type,
    )

    confidence_score = 0
    if progress_available:
        confidence_score += 1
    if help_request:
        confidence_score += 1
    if scene_specificity == "segment":
        confidence_score += 1
    elif scene_specificity == "scene":
        confidence_score += 3

    likely_missing_knowledge = ""
    if help_request and scene_guess:
        likely_missing_knowledge = infer_missing_knowledge(
            player_need_type=player_need_type,
            scene_guess=scene_guess,
            scene_tags=",".join(scene_tags),
        )

    tool_priority = _build_tool_priority(
        help_request=help_request,
        player_need_type=player_need_type,
        scene_specificity=scene_specificity,
        scene_tags=scene_tags,
    )
    should_clarify = help_request and scene_specificity == "unknown"
    case_recall_ready = help_request and scene_specificity in {"scene", "segment"}
    auto_case_logging_ready = help_request and scene_specificity in {"scene", "segment"}

    return {
        "available": True,
        "progress_available": progress_available,
        "progress_segment": progress_segment or "unknown",
        "dlc_segment": dlc_segment or "unknown",
        "scene_guess": scene_guess or "unknown",
        "scene_specificity": scene_specificity,
        "scene_tags": scene_tags,
        "help_request": help_request,
        "player_need_type": player_need_type,
        "urgency": urgency,
        "confidence": _confidence_text(confidence_score),
        "interaction_mode": interaction_mode or "default",
        "spoiler_level": spoiler_level or "normal",
        "likely_missing_knowledge": likely_missing_knowledge,
        "tool_priority": tool_priority,
        "response_posture": _build_response_posture(
            help_request=help_request,
            player_need_type=player_need_type,
            scene_specificity=scene_specificity,
            urgency=urgency,
        ),
        "spoiler_clarify_first": False,
        "spoiler_guard": "",
        "should_clarify": should_clarify,
        "case_recall_ready": case_recall_ready,
        "auto_case_logging_ready": auto_case_logging_ready,
        "clarify_rule": (
            "Ask one short clarifying question only when the scene is still too ambiguous to answer reliably."
            if should_clarify
            else "Answer directly when the current context is specific enough."
        ),
    }


def format_scene_state_summary(state: dict[str, Any]) -> str:
    scene_tags = state.get("scene_tags", [])
    tags_text = " / ".join(scene_tags) if scene_tags else "none"
    tool_text = " / ".join(state.get("tool_priority", [])) if state.get("tool_priority") else "none"
    lines = [
        "Scene state:",
        (
            f"- help_request={state.get('help_request', False)} | "
            f"need_type={state.get('player_need_type', 'none')} | "
            f"urgency={state.get('urgency', 'low')} | "
            f"confidence={state.get('confidence', 'low')}"
        ),
        (
            f"- scene={state.get('scene_guess', 'unknown')} | "
            f"specificity={state.get('scene_specificity', 'unknown')} | "
            f"tags={tags_text}"
        ),
        (
            f"- progress={state.get('progress_segment', 'unknown')} | "
            f"dlc={state.get('dlc_segment', 'unknown')} | "
            f"response_posture={state.get('response_posture', 'balanced_guidance')}"
        ),
        f"- tool_priority={tool_text}",
        f"- clarify_rule={state.get('clarify_rule', '')}",
    ]
    missing_knowledge = str(state.get("likely_missing_knowledge", "")).strip()
    if missing_knowledge:
        lines.append(f"- likely_missing_knowledge={missing_knowledge}")
    spoiler_guard = str(state.get("spoiler_guard", "")).strip()
    if spoiler_guard:
        lines.append(f"- spoiler_guard={spoiler_guard}")
    return "\n".join(lines)


def read_scene_state(
    view: str = "summary",
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    interaction_mode: str = "",
    spoiler_level: str = "",
    **_kwargs,
) -> str:
    state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    if view == "all":
        return json.dumps(state, ensure_ascii=False, indent=2)
    return format_scene_state_summary(state)
