import datetime
import json
import os
import re
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADAPTER_DIR = os.path.dirname(CURRENT_DIR)
PROJECT_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))
for path in (CURRENT_DIR, PROJECT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from adapters.shared.runtime_contract import build_scene_snapshot_payload

from adapter_paths import get_default_wiki_paths, get_runtime_file
from case_log import (
    auto_append_case_from_turn,
    append_case_log,
    format_case_log_summary,
    is_case_candidate_turn,
    is_help_request,
    load_case_log,
    query_case_recall,
    read_case_log,
)
from progress_state import format_progress_snapshot, get_progress_snapshot
from scene_state import format_scene_state_summary, infer_scene_state, read_scene_state
from soul_profile import (
    auto_update_soul_from_user_text,
    build_soul_response_strategy,
    format_soul_profile_summary,
    format_soul_response_strategy,
    load_soul_profile,
    read_soul_profile,
    record_soul_observation,
    set_companion_style,
)
from wiki_gap import read_wiki_gap_report
from wiki_retrieval import format_search_report, plan_wiki_retrieval, search_local_wiki
from wiki_stub import (
    apply_wiki_stub_to_local_wiki,
    generate_wiki_stub,
    read_wiki_stub_drafts,
    review_wiki_stub_draft,
    save_wiki_stub_draft,
)

WINDOW_TITLE = "Outer Wilds"


def get_runtime_host_config(spoiler_level: str = "", **_kwargs) -> dict[str, object]:
    spoiler_rules = {
        "none": "Keep answers light on explicit reveals when possible, but never invent or dodge grounded facts.",
        "hint": "Favor hints when possible, but if the player clearly asks and the context is grounded, you may answer directly.",
        "normal": "Direct, grounded answers are allowed. Do not withhold supported late-game facts just to preserve mystery.",
        "explicit": "Give direct answers and step-by-step solutions whenever grounded context supports them.",
    }
    extra_system_rules: list[str] = []
    if str(spoiler_level or "").strip() in {"normal", "explicit"}:
        extra_system_rules.append(
            "For Outer Wilds capability testing, progress, scene, case, and soul context are informational only. Do not withhold a grounded answer to preserve discovery."
        )

    return {
        "focus_window_title": WINDOW_TITLE,
        "spoiler_rules": spoiler_rules,
        "extra_system_rules": extra_system_rules,
    }


def _ship_log_path(adapter_dir: str = "") -> str:
    return get_runtime_file("ship_log.json", adapter_dir)


def _case_log_path(adapter_dir: str = "") -> str:
    return get_runtime_file("case_log.json", adapter_dir)


def _wiki_paths(adapter_dir: str = "") -> list[str]:
    return get_default_wiki_paths(adapter_dir)
CLARIFY_REPLY_PATTERNS = (
    "你周围",
    "你看到",
    "你看到了什么",
    "告诉我",
    "描述一下",
    "是在",
    "还是",
    "what do you see",
    "tell me",
    "describe",
    "are you",
)
DIRECT_LOCATION_OPENERS = (
    "你现在正",
    "你现在在",
    "这里是",
    "你在",
    "回到了",
    "正在朝着",
    "正坐在",
    "看这",
)
MULTI_BLANK_RE = re.compile(r"\n{3,}")
MULTI_EXCLAIM_RE = re.compile(r"[!！]{2,}")
MULTI_QUESTION_RE = re.compile(r"[?？]{2,}")
LATE_GAME_SENSITIVE_REPLY_TERMS = (
    "ash twin project",
    "atp",
    "vessel",
    "灰烬双星计划",
    "灰烬双星",
)


MARKDOWN_HEADING_LINE_RE = re.compile(r"^\s{0,3}#{1,6}\s*(.+?)\s*$")
MARKDOWN_RULE_LINE_RE = re.compile(r"^\s*([-*_])\1{2,}\s*$")
SOCIAL_TURN_EXACT = {
    "\u8c22\u8c22",
    "\u8c22\u5566",
    "\u597d\u7684",
    "\u884c",
    "\u884c\u5427",
    "\u4f60\u5728\u5417",
    "\u5728\u5417",
    "\u55e8",
    "\u4f60\u597d",
    "hi",
    "hello",
    "thanks",
    "thank you",
}
SOCIAL_TURN_PATTERNS = (
    "\u8c22\u8c22",
    "\u8c22\u5566",
    "\u4f60\u5728\u5417",
    "\u5728\u5417",
    "\u65e9",
    "\u665a\u5b89",
    "thanks",
    "thank you",
    "hello",
    "hi",
)
LOCATION_QUERY_PATTERNS = (
    "\u8fd9\u662f\u54ea",
    "\u54ea\u91cc",
    "\u5728\u54ea",
    "\u6211\u5728\u54ea",
    "\u8fd9\u662f\u4ec0\u4e48\u5730\u65b9",
    "where am i",
    "what is this place",
    "where is this",
)
NEXT_STEP_PATTERNS = (
    "\u63a5\u4e0b\u6765",
    "\u4e0b\u4e00\u6b65",
    "\u7136\u540e\u5462",
    "\u73b0\u5728\u505a\u4ec0\u4e48",
    "\u73b0\u5728\u5e72\u561b",
    "\u53bb\u54ea",
    "\u600e\u4e48\u8fdb\u53bb",
    "\u600e\u4e48\u8fc7\u53bb",
    "\u600e\u4e48\u51fa\u53bb",
    "\u600e\u4e48\u4e0a\u53bb",
    "\u600e\u4e48\u4e0b\u53bb",
    "\u600e\u4e48\u5f00",
    "\u600e\u4e48\u7528",
    "where next",
    "what now",
    "next step",
    "how do i get in",
    "how do i get there",
    "how do i enter",
    "how do i use this",
    "what should i do next",
)
HINT_REQUEST_PATTERNS = (
    "\u63d0\u793a",
    "\u7ed9\u6211\u4e00\u70b9\u63d0\u793a",
    "\u522b\u5267\u900f",
    "\u522b\u76f4\u8bf4",
    "hint",
    "small hint",
    "nudge",
    "no spoilers",
)
DIRECT_ANSWER_PATTERNS = (
    "\u76f4\u63a5\u8bf4",
    "\u76f4\u63a5\u544a\u8bc9\u6211",
    "\u7ed9\u6211\u7b54\u6848",
    "\u522b\u7ed5",
    "\u76f4\u63a5",
    "tell me directly",
    "just tell me",
    "full answer",
)
DETAIL_REQUEST_PATTERNS = (
    "\u8be6\u7ec6",
    "\u5c55\u5f00\u8bb2",
    "\u591a\u8bf4\u4e00\u70b9",
    "\u8bb2\u8bb2",
    "more detail",
    "go deeper",
    "longer answer",
)
SHORT_REPLY_PATTERNS = (
    "\u7b80\u77ed\u70b9",
    "\u7b80\u6d01\u70b9",
    "\u522b\u8bf4\u592a\u591a",
    "keep it short",
    "brief",
    "short answer",
)
CORRECTION_PREFIX_PATTERNS = (
    "\u4e0d\uff0c\u662f",
    "\u4e0d\u662f",
    "\u4f60\u8bf4\u9519\u4e86",
    "\u6211\u8bf4\u7684\u662f",
    "no, it's",
    "no, i mean",
    "i mean",
)


def _normalize_reply_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _contains_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in text for pattern in patterns)


def _looks_like_social_turn(user_text: str) -> bool:
    normalized = _normalize_reply_text(user_text)
    if not normalized:
        return False
    if normalized in SOCIAL_TURN_EXACT:
        return True
    return len(normalized) <= 12 and _contains_any(normalized, SOCIAL_TURN_PATTERNS)


def _wants_detailed_breakdown(user_text: str) -> bool:
    normalized = _normalize_reply_text(user_text)
    if not normalized:
        return False
    if _contains_any(normalized, SHORT_REPLY_PATTERNS):
        return False
    return _contains_any(normalized, DETAIL_REQUEST_PATTERNS)


def _wants_direct_answer(user_text: str) -> bool:
    return _contains_any(_normalize_reply_text(user_text), DIRECT_ANSWER_PATTERNS)


def _has_correction_signal(user_text: str) -> bool:
    normalized = _normalize_reply_text(user_text)
    if not normalized:
        return False
    return any(normalized.startswith(pattern) for pattern in CORRECTION_PREFIX_PATTERNS)


def _classify_turn_contract(user_text: str, scene_state: dict[str, object]) -> str:
    normalized = _normalize_reply_text(user_text)
    need_type = str(scene_state.get("player_need_type", "")).strip()

    if _looks_like_social_turn(normalized):
        return "social"
    if _has_correction_signal(normalized) and not _contains_any(
        normalized,
        LOCATION_QUERY_PATTERNS + NEXT_STEP_PATTERNS + HINT_REQUEST_PATTERNS,
    ):
        return "lore"
    if need_type == "navigation" and _contains_any(normalized, LOCATION_QUERY_PATTERNS):
        return "location"
    if need_type == "navigation" and _contains_any(normalized, NEXT_STEP_PATTERNS):
        return "next_step"
    if need_type == "stuck_hint":
        return "hint"
    if need_type == "lore_explanation":
        return "lore"
    if _contains_any(normalized, LOCATION_QUERY_PATTERNS):
        return "location"
    if _contains_any(normalized, NEXT_STEP_PATTERNS):
        return "next_step"
    if _contains_any(normalized, HINT_REQUEST_PATTERNS):
        return "hint"
    return "default_compact"


def _reply_lock_confidence(scene_state: dict[str, object], contract: str) -> float:
    confidence_text = str(scene_state.get("confidence", "medium")).strip().lower()
    if contract == "social":
        return 0.92
    if confidence_text == "high":
        return 0.86
    if confidence_text == "low":
        return 0.7
    return 0.78


def _build_reply_length_rule(reply_length: str, wants_detail: bool) -> str:
    if wants_detail:
        return "A little more detail is welcome this turn, but keep it readable and avoid textbook formatting."
    if reply_length == "short":
        return "Keep the reply to about 2-3 short sentences unless the player explicitly asks for more."
    if reply_length == "medium":
        return "Keep the reply to about 4-6 short sentences unless a longer breakdown is clearly needed."
    return "Keep the reply to about 3-5 short sentences by default."


def _build_turn_contract_system_lines(
    *,
    user_text: str,
    scene_state: dict[str, object],
    soul_strategy: dict[str, str],
) -> tuple[list[str], str]:
    contract = _classify_turn_contract(user_text, scene_state)
    wants_detail = _wants_detailed_breakdown(user_text)
    wants_direct = _wants_direct_answer(user_text)
    correction_signal = _has_correction_signal(user_text)
    should_clarify = bool(scene_state.get("should_clarify"))

    lines = [
        "Outer Wilds local reply contract for this turn:",
        "Stay grounded in scene, progress, screenshot, case memory, and local wiki evidence, but write like a live companion beside the player.",
        "Do not sound like a wiki page, walkthrough article, FAQ, or design document.",
        "Default to plain prose. Do not use markdown headings, section dividers, or numbered sections unless the player explicitly asks for a structured breakdown.",
        _build_reply_length_rule(str(soul_strategy.get("reply_length", "short_to_medium")), wants_detail),
        "Lead with the answer, object name, or immediate next action in the first sentence.",
    ]

    knowledge_emphasis = str(soul_strategy.get("knowledge_emphasis", "balanced_lore_and_action")).strip()
    if knowledge_emphasis == "practical_next_step_first":
        lines.append("Prefer action first. Only add lore if it improves the player's next move.")
    elif knowledge_emphasis == "lore_context_then_action":
        lines.append("A brief lore anchor is allowed, but keep it tightly tied to the current question.")

    frustration_handling = str(soul_strategy.get("frustration_handling", "")).strip()
    if frustration_handling == "reduce_pressure_and_offer_small_steps":
        lines.append("Reduce pressure. Offer one manageable step at a time.")

    if correction_signal:
        lines.append("The player is correcting a previous misunderstanding. Drop the old referent immediately and answer the corrected target only.")

    if wants_direct:
        lines.append("The player wants a direct answer now. Do not hide the answer behind vague hints.")

    if should_clarify:
        lines.append("Ask at most one short clarifying question only if the current scene is too ambiguous to answer reliably.")
    else:
        lines.append("If the current context is specific enough, answer directly instead of stalling with a clarifying question.")

    if contract == "social":
        lines.extend(
            [
                "Reply in one warm line, or two very short lines at most.",
                "Do not switch into analysis mode or recap lore unless the player asks.",
            ]
        )
    elif contract == "location":
        lines.extend(
            [
                "For a location or identification question, identify first and then give one or two grounded cues.",
                "If confidence is not high, use low-commitment wording such as 'looks like' instead of absolute certainty.",
            ]
        )
    elif contract == "next_step":
        lines.extend(
            [
                "For a next-step question, give one immediate recommendation first.",
                "At most add one short reason or one thing to watch for after the action.",
            ]
        )
    elif contract == "hint":
        lines.extend(
            [
                "For a hint request, give one observation plus one small nudge.",
                "Do not dump the full solution unless the player explicitly asks for the answer.",
            ]
        )
    elif contract == "lore":
        lines.extend(
            [
                "For a lore or object question, name the thing in sentence one.",
                "Then give 2-3 grounded lines covering what it is, what it does, and why it matters here.",
                "Do not narrate tool usage with phrases like 'I checked the wiki' or 'the retrieval says'.",
            ]
        )
    else:
        lines.append("Keep the answer compact, grounded, and conversational.")

    return lines, contract


def _reply_starts_with_clarification(reply: str) -> bool:
    clean = str(reply or "").strip()
    lowered = _normalize_reply_text(clean)
    if not lowered:
        return False
    first_block = next((block.strip() for block in clean.split("\n\n") if block.strip()), clean)
    lowered_block = _normalize_reply_text(first_block)
    if any(lowered_block.startswith(marker) for marker in DIRECT_LOCATION_OPENERS):
        return False

    question_positions = [first_block.find(marker) for marker in ("?", "？")]
    question_positions = [position for position in question_positions if position >= 0]
    if not question_positions:
        return False
    first_question_index = min(question_positions)
    if first_question_index > 120:
        return False
    question_scope = _normalize_reply_text(first_block[: first_question_index + 1])
    return any(marker in question_scope for marker in CLARIFY_REPLY_PATTERNS)


def _build_clarify_first_reply(scene_state: dict, interaction_mode: str = "") -> str:
    tone_suffix = "我再低剧透帮你定位。" if interaction_mode == "companion" else "我再低剧透帮你判断。"
    if "dlc" in scene_state.get("scene_tags", []):
        return (
            "你周围更像哪一种：是昏暗的木屋、环形水道，还是高塔里的封闭房间？"
            f"先告诉我一个最明显的地标，{tone_suffix}"
        )
    return (
        "你周围更像哪一种：是封闭房间、传送装置附近，还是一片开阔的外部区域？"
        f"先告诉我一个最明显的地标，{tone_suffix}"
    )


def _build_runtime_minimum_contract() -> str:
    return "\n".join(
        [
            "Current runtime contract:",
            "- wiki_rule=If the answer depends on lore, named entities, mechanics, routes, or other game knowledge, use `search_ow_wiki` instead of guessing.",
            "- grounding_rule=Do not invent facts that are not grounded in the current screenshot, progress snapshot, scene state, case memory, or local wiki.",
        ]
    )


def _build_scene_runtime_snapshot(scene_state: dict[str, object]) -> str:
    return "\n".join(
        [
            "Scene snapshot:",
            (
                f"- help_request={scene_state.get('help_request', False)} | "
                f"need_type={scene_state.get('player_need_type', 'generic_help')} | "
                f"urgency={scene_state.get('urgency', 'low')}"
            ),
            (
                f"- scene={scene_state.get('scene_guess', 'unknown')} | "
                f"progress={scene_state.get('progress_segment', 'unknown')} | "
                f"dlc={scene_state.get('dlc_segment', 'unknown')}"
            ),
        ]
    )


def _build_soul_runtime_snapshot(
    adapter_dir: str = "",
    *,
    interaction_mode: str = "",
    spoiler_level: str = "",
) -> str:
    soul_profile = load_soul_profile(adapter_dir=adapter_dir)
    summary = format_soul_profile_summary(soul_profile)
    strategy = format_soul_response_strategy(
        soul_profile,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    return "\n".join(
        [
            summary,
            strategy,
            "Soul note: this is player/context background, not a hard reply template or spoiler limiter.",
        ]
    )


def _build_retrieval_contract(user_text: str) -> str:
    decision = plan_wiki_retrieval(user_text)
    return "\n".join(
        [
            "Current retrieval contract:",
            f"- strategy={decision.strategy} | risk={decision.risk}",
            f"- reason={decision.reason}",
            f"- planned_query={decision.query}",
            "- action_rule=Use retrieval when needed, but do not guess unsupported facts.",
        ]
    )


def _recommended_wiki_mode(user_text: str) -> str:
    lowered = str(user_text or "").strip().lower()
    if any(keyword in lowered for keyword in ("rag", "retrieval", "compare", "a/b", "ab test", "召回", "检索", "重排")):
        return "compare"
    decision = plan_wiki_retrieval(user_text)
    if decision.strategy == "rag_retrieve_with_rerank":
        return "rag"
    if decision.strategy == "rag_retrieve":
        return "rag"
    return "rag"


def _should_add_wiki_tool(user_text: str) -> bool:
    strategy = plan_wiki_retrieval(user_text).strategy
    return strategy in {"rag_retrieve", "rag_retrieve_with_rerank"}


def _lightly_polish_reply(reply: str) -> str:
    clean = str(reply or "").strip()
    if not clean:
        return clean
    clean = MULTI_BLANK_RE.sub("\n\n", clean)
    clean = MULTI_EXCLAIM_RE.sub("！", clean)
    clean = MULTI_QUESTION_RE.sub("？", clean)
    return clean.strip()


def _flatten_markdown_layout(reply: str) -> str:
    flattened_lines: list[str] = []
    for raw_line in str(reply or "").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            flattened_lines.append("")
            continue
        if MARKDOWN_RULE_LINE_RE.match(stripped):
            continue
        heading_match = MARKDOWN_HEADING_LINE_RE.match(stripped)
        if heading_match:
            heading_text = heading_match.group(1).strip().strip("*").strip()
            if heading_text:
                if heading_text.endswith((":", "：", ".", "!", "?")):
                    flattened_lines.append(heading_text)
                else:
                    flattened_lines.append(f"{heading_text}:")
            continue
        flattened_lines.append(raw_line)
    return "\n".join(flattened_lines)


def _should_flatten_reply_layout(user_text: str, scene_state: dict[str, object]) -> bool:
    if _wants_detailed_breakdown(user_text):
        return False
    if _looks_like_social_turn(user_text):
        return True
    need_type = str(scene_state.get("player_need_type", "")).strip()
    if need_type in {"navigation", "stuck_hint", "lore_explanation"}:
        return True
    normalized = _normalize_reply_text(user_text)
    return _contains_any(normalized, LOCATION_QUERY_PATTERNS + NEXT_STEP_PATTERNS + HINT_REQUEST_PATTERNS)


def get_dynamic_context(save_dir: str = "", adapter_dir: str = "", **_kwargs) -> str:
    interaction_mode = str(_kwargs.get("interaction_mode", "")).strip()
    spoiler_level = str(_kwargs.get("spoiler_level", "")).strip()
    user_text = str(_kwargs.get("user_text", "")).strip()
    prompt_lines = [
        "If you need game lore or named entities, call `search_ow_wiki` instead of guessing.",
        "Use the local wiki, progress snapshot, scene state, screenshot evidence, and case memory as grounding sources.",
        "Do not invent facts that are not supported by those sources.",
    ]
    if spoiler_level in {"normal", "explicit"}:
        prompt_lines.extend(
            [
                "Capability-testing mode: do not preserve mystery or withhold grounded answers just to stay low-spoiler.",
                "Treat progress, scene, case, and soul data as context disclosures, not reply restrictions.",
            ]
        )

    progress_snapshot = get_progress_snapshot(save_dir=save_dir)
    prompt_lines.append(format_progress_snapshot(progress_snapshot))
    scene_state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    prompt_lines.append(_build_scene_runtime_snapshot(scene_state))

    case_log_summary = format_case_log_summary(load_case_log(adapter_dir=adapter_dir))
    prompt_lines.append(case_log_summary)
    prompt_lines.append(
        _build_soul_runtime_snapshot(
            adapter_dir=adapter_dir,
            interaction_mode=interaction_mode,
            spoiler_level=spoiler_level,
        )
    )
    prompt_lines.append(_build_runtime_minimum_contract())
    prompt_lines.append(_build_retrieval_contract(user_text))

    case_log_path = _case_log_path(adapter_dir)
    if os.path.exists(case_log_path):
        try:
            with open(case_log_path, "r", encoding="utf-8") as file:
                data = json.load(file)
            last_updated = str(data.get("updated_at", "")).strip()
            if last_updated:
                last_time = datetime.datetime.strptime(last_updated, "%Y-%m-%dT%H:%M:%S")
                diff_minutes = int((datetime.datetime.now() - last_time).total_seconds() / 60.0)
                if diff_minutes >= 20:
                    prompt_lines.append(
                        f"Case memory has not been updated for about {diff_minutes} minutes. If the current help request is specific, log it."
                    )
        except Exception:
            pass

    if interaction_mode:
        prompt_lines.append(f"Runtime mode hint from launcher: {interaction_mode}")
    return "\n".join(prompt_lines)


def get_local_prompt_hints(
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object] | None:
    clean_user_text = str(user_text or "").strip()
    if not clean_user_text:
        return None

    interaction_mode = str(_kwargs.get("interaction_mode", "")).strip()
    spoiler_level = str(_kwargs.get("spoiler_level", "")).strip()
    scene_state = infer_scene_state(
        user_text=clean_user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    soul_strategy = build_soul_response_strategy(
        load_soul_profile(adapter_dir=adapter_dir),
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    system_lines, contract = _build_turn_contract_system_lines(
        user_text=clean_user_text,
        scene_state=scene_state,
        soul_strategy=soul_strategy,
    )
    confidence = _reply_lock_confidence(scene_state, contract)
    reason_summary = (
        f"contract={contract} | "
        f"need={scene_state.get('player_need_type', 'generic_help')} | "
        f"scene_confidence={scene_state.get('confidence', 'medium')} | "
        f"reply_length={soul_strategy.get('reply_length', 'short_to_medium')}"
    )

    return {
        "source": "outer_wilds_local_prompt_contract",
        "reply_lock": {
            "recommended_label": contract,
            "decision_kind": "reply_contract",
            "confidence": confidence,
            "reason_summary": reason_summary,
        },
        "debug_summary": {
            "contract": contract,
            "need_type": scene_state.get("player_need_type", "generic_help"),
            "scene_guess": scene_state.get("scene_guess", "unknown"),
            "scene_confidence": scene_state.get("confidence", "medium"),
            "reply_length": soul_strategy.get("reply_length", "short_to_medium"),
            "knowledge_emphasis": soul_strategy.get("knowledge_emphasis", "balanced_lore_and_action"),
            "should_clarify": bool(scene_state.get("should_clarify")),
        },
        "system_messages": ["\n".join(system_lines)],
    }


def get_shared_scene_snapshot(
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> dict[str, object]:
    interaction_mode = str(_kwargs.get("interaction_mode", "")).strip()
    spoiler_level = str(_kwargs.get("spoiler_level", "")).strip()
    scene_state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    if not isinstance(scene_state, dict):
        return {}

    scene_guess = str(scene_state.get("scene_guess", "unknown")).strip()
    player_need_type = str(scene_state.get("player_need_type", "generic_help")).strip()
    urgency = str(scene_state.get("urgency", "low")).strip()
    confidence = str(scene_state.get("confidence", "medium")).strip()
    progress_segment = str(scene_state.get("progress_segment", "unknown")).strip()
    response_posture = str(scene_state.get("response_posture", "balanced_guidance")).strip()
    tool_priority = list(scene_state.get("tool_priority", []) or [])
    scene_tags = list(scene_state.get("scene_tags", []) or [])

    available_actions = [
        {
            "name": str(tool_name).strip(),
            "label": str(tool_name).strip().replace("_", " "),
            "enabled": True,
        }
        for tool_name in tool_priority[:6]
        if str(tool_name).strip()
    ]
    entities = [
        {
            "label": str(tag).strip(),
            "kind": "scene_tag",
            "summary": "",
        }
        for tag in scene_tags[:6]
        if str(tag).strip()
    ]
    resources = [
        {"label": "confidence", "value": confidence or "unknown"},
        {"label": "urgency", "value": urgency or "unknown"},
    ]
    if progress_segment and progress_segment != "unknown":
        resources.append({"label": "progress", "value": progress_segment})

    summary = (
        f"need={player_need_type or 'generic_help'} | "
        f"posture={response_posture or 'balanced_guidance'} | "
        f"progress={progress_segment or 'unknown'}"
    )
    focus = f"{player_need_type or 'generic_help'} | {scene_guess or 'unknown_scene'}"

    return build_scene_snapshot_payload(
        scene_kind="outer_wilds_help",
        title=scene_guess or "Exploration support",
        summary=summary,
        focus=focus,
        available_actions=available_actions,
        entities=entities,
        resources=resources,
        metadata={
            "scene_specificity": str(scene_state.get("scene_specificity", "unknown")).strip(),
            "interaction_mode": interaction_mode or "default",
            "spoiler_level": spoiler_level or "normal",
        },
    )


def read_progress_snapshot(view: str = "summary", save_dir: str = "", adapter_dir: str = "", **_kwargs) -> str:
    snapshot = get_progress_snapshot(save_dir=save_dir)
    if view == "all":
        return json.dumps(snapshot, ensure_ascii=False, indent=2)
    return format_progress_snapshot(snapshot)


def _get_active_tools_legacy(
    all_tools: list[dict],
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> list[str]:
    tool_names = {tool.get("function", {}).get("name", "") for tool in all_tools if isinstance(tool, dict)}
    selected = {"read_scene_state", "read_progress_snapshot", "read_soul_profile"}
    lowered = (user_text or "").strip().lower()
    scene_state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=str(_kwargs.get("interaction_mode", "")).strip(),
        spoiler_level=str(_kwargs.get("spoiler_level", "")).strip(),
    )
    selected.update(scene_state.get("tool_priority", []))

    if is_case_candidate_turn(user_text):
        selected.update({"query_case_recall", "append_case_log"})
    if any(keyword in lowered for keyword in ("记录", "案例", "case", "历史", "上次")):
        selected.add("read_case_log")
    if any(keyword in lowered for keyword in ("wiki", "知识库", "词条", "缺口", "补充", "完善")):
        selected.update({"read_wiki_gap_report", "read_case_log", "search_ow_wiki"})
    if any(keyword in lowered for keyword in ("stub", "草稿", "模板", "词条草稿", "draft")):
        selected.update({"generate_wiki_stub", "save_wiki_stub_draft", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("审核", "通过", "拒绝", "驳回", "归档", "批准", "reopen", "approve", "reject", "archive")):
        selected.update({"review_wiki_stub_draft", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("应用草稿", "并入wiki", "写入wiki", "合并到wiki", "apply wiki", "promote draft")):
        selected.update({"apply_wiki_stub_to_local_wiki", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("人设", "语气", "习惯", "画像", "soul")):
        selected.update({"read_soul_profile", "record_soul_observation", "set_companion_style"})
    if any(keyword in lowered for keyword in ("日志", "ship log", "飞船日志", "传闻", "发现")):
        selected.update({"read_ship_log", "update_ship_log"})

    explicit_ship_log_terms = ("ship log", "shiplog", "椋炶埞鏃ュ織", "鑸规棩蹇?", "鑸鏃ュ織")
    wiki_lookup_terms = (
        "量子",
        "量子月",
        "量子卫星",
        "诺麦",
        "挪麦",
        "nomai",
        "幽灵物质",
        "ghost matter",
        "安康鱼",
        "anglerfish",
        "异星客",
        "陌生人",
        "stranger",
        "陌生人号",
        "宇宙之眼",
        "灰烬双星",
        "ash twin",
        "太阳站",
        "sun station",
        "黑棘星",
        "dark bramble",
        "vessel",
        "航船",
        "逃生舱",
        "第六位置",
        "第六个位置",
        "六号地点",
        "信号望远镜",
        "signal scope",
        "旅行者",
        "文物",
        "遗物",
        "提灯",
        "幻灯片",
        "投影屋",
        "档案室",
        "密室",
        "熄灯后",
        "死着入梦",
        "死亡入梦",
        "放下文物",
        "放下提灯",
        "绿火",
        "梦境",
        "梦世界",
        "木筏",
        "暗河",
        "守卫",
        "警钟",
        "鹿角守卫",
        "星光海湾",
        "河流低地",
        "燃烬岛屿",
        "隐秘峡谷",
        "无尽峡谷",
        "林地区域",
        "水库",
        "大坝",
        "井",
        "下井",
        "岛屿高塔",
        "两盏灯",
        "熄灯",
        "斯雷特",
        "slate",
        "霍恩费尔斯",
        "hornfels",
        "哈尔",
        "hal",
        "加布罗",
        "gabbro",
        "瑞拜克",
        "riebeck",
        "切特",
        "chert",
        "费尔德斯巴",
        "费尔德斯帕",
        "feldspar",
        "索拉纳姆",
        "solanum",
        "幽禁者",
        "prisoner",
    )
    if any(keyword in lowered for keyword in wiki_lookup_terms):
        selected.add("search_ow_wiki")

    wiki_lookup_fallback_terms = (
        "quantum",
        "quantum moon",
        "quantum rules",
        "ash twin project",
        "sun station",
        "eye of the universe",
        "signal scope",
        "signalscope",
        "traveler",
        "vessel",
        "ghost matter",
        "nomai",
        "stranger",
        "the stranger",
        "artifact",
        "reels",
        "reel",
        "archives",
        "archive",
        "dark bramble",
        "anglerfish",
        "量子",
        "量子月",
        "量子月亮",
        "量子规则",
        "第六位置",
        "第六个位置",
        "六号地点",
        "挪麦人",
        "幽灵物质",
        "安康鱼",
        "异星客",
        "陌生人",
        "遗物",
        "文物",
        "提灯",
        "幻灯片",
        "投影屋",
        "档案室",
        "密室",
        "打着灯",
        "绿火",
        "梦里",
        "熄灯后",
        "死着入梦",
        "死亡入梦",
        "放下文物",
        "放下提灯",
        "木筏",
        "暗河",
        "河流低地",
        "燃烬岛屿",
        "隐秘峡谷",
        "无尽峡谷",
        "林地区域",
        "水库",
        "大坝",
        "守卫",
        "鹿角守卫",
        "警钟",
        "星光海湾",
        "下井",
        "井口",
        "两盏灯",
        "熄灯",
        "岛屿高塔",
        "斯雷特",
        "slate",
        "霍恩费尔斯",
        "hornfels",
        "哈尔",
        "hal",
        "加布罗",
        "gabbro",
        "瑞拜克",
        "riebeck",
        "切特",
        "chert",
        "费尔德斯巴",
        "费尔德斯帕",
        "feldspar",
        "索拉纳姆",
        "solanum",
        "幽禁者",
        "prisoner",
        "灰烬双星",
        "太阳站",
        "黑棘星",
        "宇宙之眼",
        "信号望远镜",
        "旅行者",
        "航船",
        "逃生舱",
    )
    if any(keyword in lowered for keyword in wiki_lookup_fallback_terms):
        selected.add("search_ow_wiki")

    retrieval_test_terms = ("rag", "retrieval", "compare", "a/b", "ab test", "召回", "检索")
    if any(keyword in lowered for keyword in retrieval_test_terms):
        selected.add("search_ow_wiki")
    if _should_add_wiki_tool(user_text):
        selected.add("search_ow_wiki")

    explicit_ship_log_terms = (
        "ship log",
        "shiplog",
        "\u98de\u8239\u65e5\u5fd7",
        "\u8239\u65e5\u5fd7",
        "\u822a\u884c\u65e5\u5fd7",
    )
    if any(keyword in lowered for keyword in explicit_ship_log_terms):
        selected.update({"read_ship_log", "update_ship_log"})
    if "read_ship_log" in selected and not any(keyword in lowered for keyword in explicit_ship_log_terms):
        selected.discard("read_ship_log")
        selected.discard("update_ship_log")

    return [name for name in selected if name in tool_names]


def get_active_tools(
    all_tools: list[dict],
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> list[str]:
    tool_names = {tool.get("function", {}).get("name", "") for tool in all_tools if isinstance(tool, dict)}
    selected = {"read_scene_state", "read_progress_snapshot", "read_soul_profile"}
    lowered = (user_text or "").strip().lower()
    scene_state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=str(_kwargs.get("interaction_mode", "")).strip(),
        spoiler_level=str(_kwargs.get("spoiler_level", "")).strip(),
    )
    selected.update(scene_state.get("tool_priority", []))

    if is_case_candidate_turn(user_text):
        selected.update({"query_case_recall", "append_case_log"})
    if any(keyword in lowered for keyword in ("记录", "案例", "case", "历史", "上次")):
        selected.add("read_case_log")
    if any(keyword in lowered for keyword in ("wiki", "知识库", "词条", "缺口", "补充", "完善")):
        selected.update({"read_wiki_gap_report", "read_case_log", "search_ow_wiki"})
    if any(keyword in lowered for keyword in ("stub", "草稿", "模板", "词条草稿", "draft")):
        selected.update({"generate_wiki_stub", "save_wiki_stub_draft", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("审核", "通过", "拒绝", "驳回", "归档", "批准", "reopen", "approve", "reject", "archive")):
        selected.update({"review_wiki_stub_draft", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("应用草稿", "并入wiki", "写入wiki", "合并到wiki", "apply wiki", "promote draft")):
        selected.update({"apply_wiki_stub_to_local_wiki", "read_wiki_stub_drafts"})
    if any(keyword in lowered for keyword in ("人设", "语气", "习惯", "画像", "soul")):
        selected.update({"read_soul_profile", "record_soul_observation", "set_companion_style"})

    wiki_lookup_terms = (
        "量子",
        "量子月",
        "量子卫星",
        "诺麦",
        "挪麦",
        "nomai",
        "幽灵物质",
        "ghost matter",
        "安康鱼",
        "anglerfish",
        "异星客",
        "陌生人",
        "stranger",
        "陌生人号",
        "宇宙之眼",
        "灰烬双星",
        "ash twin",
        "太阳站",
        "sun station",
        "黑棘星",
        "dark bramble",
        "vessel",
        "航船",
        "逃生舱",
        "第六位置",
        "第六个位置",
        "六号地点",
        "信号望远镜",
        "signal scope",
        "旅行者",
        "梦世界",
        "幽禁者",
        "文物",
        "遗物",
        "提灯",
        "幻灯片",
        "投影屋",
        "档案室",
        "密室",
        "熄灯后",
        "死着入梦",
        "死亡入梦",
        "放下文物",
        "放下提灯",
        "绿火",
        "梦境",
        "木筏",
        "暗河",
        "守卫",
        "警钟",
        "鹿角守卫",
        "星光海湾",
        "河流低地",
        "燃烬岛屿",
        "隐秘峡谷",
        "无尽峡谷",
        "林地区域",
        "水库",
        "大坝",
        "井",
        "下井",
        "岛屿高塔",
        "两盏灯",
        "熄灯",
        "斯雷特",
        "slate",
        "霍恩费尔斯",
        "hornfels",
        "哈尔",
        "hal",
        "加布罗",
        "gabbro",
        "瑞拜克",
        "riebeck",
        "切特",
        "chert",
        "费尔德斯巴",
        "费尔德斯帕",
        "feldspar",
        "索拉纳姆",
        "solanum",
        "幽禁者",
        "prisoner",
    )
    if any(keyword in lowered for keyword in wiki_lookup_terms):
        selected.add("search_ow_wiki")

    wiki_lookup_fallback_terms = (
        "quantum",
        "quantum moon",
        "quantum rules",
        "ash twin project",
        "sun station",
        "eye of the universe",
        "signal scope",
        "signalscope",
        "traveler",
        "vessel",
        "artifact",
        "reels",
        "reel",
        "archives",
        "archive",
        "ghost matter",
        "nomai",
        "stranger",
        "the stranger",
        "dark bramble",
        "anglerfish",
        "文物",
        "遗物",
        "提灯",
        "幻灯片",
        "投影屋",
        "档案室",
        "密室",
        "绿火",
        "打着灯",
        "梦境",
        "梦里",
        "熄灯后",
        "死着入梦",
        "死亡入梦",
        "放下文物",
        "放下提灯",
        "木筏",
        "暗河",
        "第六位置",
        "第六个位置",
        "六号地点",
        "河流低地",
        "燃烬岛屿",
        "隐秘峡谷",
        "无尽峡谷",
        "林地区域",
        "水库",
        "大坝",
        "守卫",
        "鹿角守卫",
        "警钟",
        "星光海湾",
        "下井",
        "井口",
        "两盏灯",
        "熄灯",
        "岛屿高塔",
        "斯雷特",
        "slate",
        "霍恩费尔斯",
        "hornfels",
        "哈尔",
        "hal",
        "加布罗",
        "gabbro",
        "瑞拜克",
        "riebeck",
        "切特",
        "chert",
        "费尔德斯巴",
        "费尔德斯帕",
        "feldspar",
        "索拉纳姆",
        "solanum",
        "幽禁者",
        "prisoner",
        "旅行者",
        "航船",
        "逃生舱",
        "陌生人",
        "异星客",
        "幽灵物质",
        "安康鱼",
        "挪麦人",
    )
    if any(keyword in lowered for keyword in wiki_lookup_fallback_terms):
        selected.add("search_ow_wiki")

    retrieval_test_terms = ("rag", "retrieval", "compare", "a/b", "ab test", "召回", "检索")
    if any(keyword in lowered for keyword in retrieval_test_terms):
        selected.add("search_ow_wiki")

    explicit_ship_log_terms = (
        "ship log",
        "shiplog",
        "飞船日志",
        "船日志",
        "航行日志",
    )
    if any(keyword in lowered for keyword in explicit_ship_log_terms):
        selected.update({"read_ship_log", "update_ship_log"})
    if "read_ship_log" in selected and not any(keyword in lowered for keyword in explicit_ship_log_terms):
        selected.discard("read_ship_log")
        selected.discard("update_ship_log")

    return [name for name in selected if name in tool_names]


def on_user_message(
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    return auto_update_soul_from_user_text(
        user_text=user_text,
        adapter_dir=adapter_dir,
        interaction_mode=str(_kwargs.get("interaction_mode", "")).strip(),
        spoiler_level=str(_kwargs.get("spoiler_level", "")).strip(),
    )


def postprocess_assistant_reply(
    user_text: str = "",
    assistant_reply: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    interaction_mode = str(_kwargs.get("interaction_mode", "")).strip()
    spoiler_level = str(_kwargs.get("spoiler_level", "")).strip()
    scene_state = infer_scene_state(
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        interaction_mode=interaction_mode,
        spoiler_level=spoiler_level,
    )
    polished = _lightly_polish_reply(assistant_reply)
    if _should_flatten_reply_layout(user_text, scene_state):
        polished = _flatten_markdown_layout(polished)
        polished = _lightly_polish_reply(polished)
    return polished


def on_assistant_reply(
    user_text: str = "",
    assistant_reply: str = "",
    tool_names: list[str] | None = None,
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    return auto_append_case_from_turn(
        user_text=user_text,
        assistant_reply=assistant_reply,
        tool_names=tool_names,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        spoiler_level=str(_kwargs.get("spoiler_level", "")).strip(),
        interaction_mode=str(_kwargs.get("interaction_mode", "")).strip(),
        fast_path=bool(_kwargs.get("fast_path", False)),
    )


def read_ship_log(action: str = "read_all", save_dir: str = "", adapter_dir: str = "", **_kwargs) -> str:
    ship_log_file = _ship_log_path(adapter_dir)
    if not os.path.exists(ship_log_file):
        return "No ship log data found yet."

    try:
        with open(ship_log_file, "r", encoding="utf-8") as file:
            data = json.load(file)
        return json.dumps(data, ensure_ascii=False, indent=2)
    except Exception as error:
        return f"Failed to read ship log: {error}"


def update_ship_log(
    planet: str,
    entry_type: str,
    info: str,
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    data = {"last_updated": "", "planets": {}}
    ship_log_file = _ship_log_path(adapter_dir)
    os.makedirs(os.path.dirname(ship_log_file), exist_ok=True)

    if os.path.exists(ship_log_file):
        try:
            with open(ship_log_file, "r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception:
            pass

    planets = data.setdefault("planets", {})
    planets.setdefault(planet, {"explored": [], "rumors": []})
    safe_entry_type = entry_type if entry_type in {"explored", "rumors"} else "explored"

    if info not in planets[planet][safe_entry_type]:
        planets[planet][safe_entry_type].append(info)
        message = f"Saved new {safe_entry_type} entry for {planet}."
    else:
        message = f"Entry already exists for {planet}; refreshed timestamp only."

    data["last_updated"] = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    try:
        with open(ship_log_file, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=4)
        return message
    except Exception as error:
        return f"Failed to write ship log: {error}"


def search_ow_wiki(
    keyword: str = "",
    mode: str = "rag",
    top_k: int = 3,
    save_dir: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    effective_keyword = str(keyword or "").strip()
    effective_mode = str(mode or "").strip().lower() or "rag"
    if not effective_keyword:
        effective_keyword = str(_kwargs.get("user_text", "")).strip()
    if effective_mode == "rag":
        effective_mode = _recommended_wiki_mode(effective_keyword)
        if effective_mode == "compare":
            effective_mode = "rag"
    report = search_local_wiki(
        effective_keyword,
        mode=effective_mode,
        top_k=top_k,
        adapter_dir=adapter_dir,
        preferred_paths=_wiki_paths(adapter_dir),
    )
    return format_search_report(report)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_scene_state",
            "description": "Read the structured interpretation of the current turn, including scene guess, need type, urgency, and tool priorities.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all"],
                        "description": "Use summary by default, or all for full structured scene-state data.",
                    },
                    "user_text": {
                        "type": "string",
                        "description": "Optional current player message to interpret. If omitted, the runtime may provide it.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_progress_snapshot",
            "description": "Read the current Outer Wilds progress snapshot derived from the local save file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all"],
                        "description": "Use summary by default, or all for full structured data.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_case_log",
            "description": "Read recent case memory about when and why the player needed AI help.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all"],
                        "description": "Use summary by default, or all for the full case log.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_wiki_gap_report",
            "description": "Summarize which gameplay topics repeatedly appear in cases and are likely under-covered in the local wiki.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all"],
                        "description": "Use summary by default, or all for the full structured wiki-gap report.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_wiki_stub",
            "description": "Generate a draft wiki entry from current case-memory evidence for a missing or high-demand topic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all"],
                        "description": "Use summary by default, or all for the full draft payload.",
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Optional explicit topic id from the wiki-gap report. If omitted, use the top recommended topic.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_wiki_stub_draft",
            "description": "Persist a generated wiki stub draft into wiki_stub_drafts.json for later curation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic_id": {
                        "type": "string",
                        "description": "Optional explicit topic id from the wiki-gap report. If omitted, use the top recommended topic.",
                    },
                    "overwrite": {
                        "type": "boolean",
                        "description": "Overwrite an existing draft for the same topic if true.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_wiki_stub_drafts",
            "description": "Read the saved wiki stub drafts queue.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "all", "pending", "approved", "rejected", "archived", "applied"],
                        "description": "Use summary by default, all for full stored drafts, or a status value to filter the queue.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_wiki_stub_draft",
            "description": "Review a saved wiki stub draft by approving, rejecting, archiving, or reopening it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["approve", "reject", "archive", "reopen"],
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Optional draft topic id. If omitted, use the latest saved draft.",
                    },
                    "note": {
                        "type": "string",
                        "description": "Optional short audit note explaining the decision.",
                    }
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_wiki_stub_to_local_wiki",
            "description": "Promote a saved wiki stub draft into the local wiki store.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic_id": {
                        "type": "string",
                        "description": "Optional draft topic id. If omitted, use the latest saved draft or the top generated topic.",
                    },
                    "overwrite": {
                        "type": "boolean",
                        "description": "Overwrite the target wiki entry if it already exists.",
                    },
                    "target_entry_key": {
                        "type": "string",
                        "description": "Optional explicit target wiki entry key. If omitted, use the matched entry or the draft entry key.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_case_recall",
            "description": "Find similar historical help cases for the current progress segment and scene.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "progress_segment": {"type": "string"},
                    "scene_guess": {"type": "string"},
                    "player_need_type": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_case_log",
            "description": "Save a concrete help case so similar future scenes can be recalled later.",
            "parameters": {
                "type": "object",
                "properties": {
                    "progress_segment": {"type": "string"},
                    "scene_guess": {"type": "string"},
                    "player_question": {"type": "string"},
                    "player_need_type": {"type": "string"},
                    "ai_response_type": {"type": "string"},
                    "missing_knowledge": {"type": "string"},
                    "resolved": {"type": "boolean"},
                    "followup_needed": {"type": "string"},
                    "spoiler_level": {"type": "string"},
                    "note": {"type": "string"},
                    "used_wiki_topics": {"type": "string"},
                    "scene_tags": {"type": "string"},
                },
                "required": [
                    "progress_segment",
                    "scene_guess",
                    "player_question",
                    "player_need_type",
                    "ai_response_type",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_soul_profile",
            "description": "Read the current player habit profile and companion style profile.",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": ["summary", "strategy", "all"],
                        "description": "Use summary by default, strategy for reply rules, or all for the full soul profile.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_soul_observation",
            "description": "Adjust one player habit dimension when a repeated preference or reaction becomes clear.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dimension": {
                        "type": "string",
                        "enum": [
                            "courage",
                            "curiosity",
                            "frustration_tolerance",
                            "spoiler_tolerance",
                            "prefers_nudge_vs_answer",
                            "prefers_lore_vs_practical",
                            "conversation_energy",
                        ],
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down"],
                    },
                    "intensity": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                    },
                    "note": {"type": "string"},
                },
                "required": ["dimension", "direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_companion_style",
            "description": "Update the companion identity supplement stored in the soul profile.",
            "parameters": {
                "type": "object",
                "properties": {
                    "identity_style": {"type": "string"},
                    "tone": {"type": "string"},
                    "reply_format": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["identity_style", "tone", "reply_format"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_ship_log",
            "description": "Legacy compatibility only. Read the local ship log when the user explicitly asks for ship-log-style progress.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "Use read_all.",
                    }
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_ship_log",
            "description": "Legacy compatibility only. Persist a discovery into the local ship log when the user explicitly wants ship-log-style output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "planet": {"type": "string"},
                    "entry_type": {"type": "string", "enum": ["explored", "rumors"]},
                    "info": {"type": "string"},
                },
                "required": ["planet", "entry_type", "info"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_ow_wiki",
            "description": "Search the local Outer Wilds wiki cache. Use mode=rag for the lexical RAG retriever, mode=embedding for dense retrieval, mode=hybrid for combined retrieval, mode=keyword for the old baseline, or mode=compare for A/B testing across all retrievers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["rag", "embedding", "hybrid", "keyword", "compare"],
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "How many top wiki entries to return, between 1 and 5.",
                    },
                },
                "required": ["keyword"],
            },
        },
    },
]


SKILL_GROUPS = [
    {
        "id": "ow_state_and_memory",
        "label": "Outer Wilds State And Memory",
        "scope": "adapter",
        "description": "Scene reading, progress tracking, case memory, and companion-style tools tied to the current Outer Wilds run.",
        "tools": [
            "read_scene_state",
            "read_progress_snapshot",
            "read_case_log",
            "query_case_recall",
            "append_case_log",
            "read_soul_profile",
            "record_soul_observation",
            "set_companion_style",
            "read_ship_log",
            "update_ship_log",
        ],
    },
    {
        "id": "ow_local_wiki_workbench",
        "label": "Outer Wilds Local Wiki Workbench",
        "scope": "adapter",
        "description": "Outer Wilds specific wiki retrieval, gap review, and stub authoring tools.",
        "tools": [
            "read_wiki_gap_report",
            "generate_wiki_stub",
            "save_wiki_stub_draft",
            "read_wiki_stub_drafts",
            "review_wiki_stub_draft",
            "apply_wiki_stub_to_local_wiki",
            "search_ow_wiki",
        ],
    },
]


def get_active_tools(
    all_tools: list[dict],
    user_text: str = "",
    save_dir: str = "",
    adapter_dir: str = "",
    **kwargs,
) -> list[str]:
    # Keep one effective tool-selection path. The legacy selector already
    # includes the local wiki retrieval gate that we want for lore prompts.
    return _get_active_tools_legacy(
        all_tools,
        user_text=user_text,
        save_dir=save_dir,
        adapter_dir=adapter_dir,
        **kwargs,
    )
