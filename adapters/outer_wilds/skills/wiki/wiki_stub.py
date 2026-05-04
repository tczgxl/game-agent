from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

try:
    from ..core.adapter_paths import get_runtime_file
    from ..memory.case_log import load_case_log
    from .wiki_gap import TOPIC_RULES, _display_path, analyze_wiki_gaps, load_local_wiki
except ImportError:
    from adapter_paths import get_runtime_file
    from case_log import load_case_log
    from wiki_gap import TOPIC_RULES, _display_path, analyze_wiki_gaps, load_local_wiki


DRAFT_FILE_NAME = "wiki_stub_drafts.json"
WIKI_FILE_NAME = "ow_wiki.json"
MAX_EXAMPLE_QUESTIONS = 3
REVIEW_STATUS_VALUES = ("pending", "approved", "rejected", "archived", "applied")
REVIEW_ACTION_TO_STATUS = {
    "approve": "approved",
    "reject": "rejected",
    "archive": "archived",
    "reopen": "pending",
}
TOPIC_STUB_META = {
    "quantum_rules": {
        "entry_key": "量子规则 量子月亮 常见卡点",
        "core_concepts": [
            "Explain the observation rule, photo rule, and entanglement rule in player-facing language.",
            "Clarify how the Quantum Moon differs from ordinary locations without giving the full solution by default.",
            "Anchor hints around what the player can notice now rather than the end-state answer.",
        ],
        "common_misunderstandings": [
            "The player may think the moon route is a hidden input puzzle instead of a rule-application puzzle.",
            "The player may know one quantum rule but fail to connect it to the current room or shrine layout.",
        ],
        "hint_policy": "Default to rule-based nudges first. Only give the full route when the player explicitly accepts direct guidance.",
    },
    "ash_twin_project": {
        "entry_key": "灰烬双星计划 传送塔 常见卡点",
        "core_concepts": [
            "Explain the relation between towers, celestial alignment, and timing windows.",
            "Separate lore understanding from route execution so hints can scale cleanly.",
            "Clarify the minimum prerequisite knowledge a player needs before entering ATP-related spaces.",
        ],
        "common_misunderstandings": [
            "The player may think entry is blocked by an item gate rather than timing and positioning.",
            "The player may confuse Ash Twin towers with other warp destinations and lose the route chain.",
        ],
        "hint_policy": "Start with timing and positioning hints. Avoid revealing the full endgame route unless the player asks.",
    },
    "vessel_route": {
        "entry_key": "Vessel 终局路线 常见卡点",
        "core_concepts": [
            "Explain the route chain that connects the required clues without skipping prerequisites.",
            "Clarify what counts as preparation versus final execution.",
            "Keep endgame spoilers separated from navigation help.",
        ],
        "common_misunderstandings": [
            "The player may know the destination but not the prerequisite route chain.",
            "The player may be mixing late-game objectives from different threads into one step.",
        ],
        "hint_policy": "Confirm whether the player wants preparation help or final-route help before giving direct answers.",
    },
    "signals_and_travelers": {
        "entry_key": "旅行者 信号望远镜 常见卡点",
        "core_concepts": [
            "Map each traveler or signal clue to its exploration value.",
            "Clarify when signal-following is enough and when the player should switch to text clues or landmarks.",
            "Keep this entry lightweight and beginner-friendly.",
        ],
        "common_misunderstandings": [
            "The player may not realize which signals matter for progression versus atmosphere.",
            "The player may hear a signal but not know what planet or sub-area it implies.",
        ],
        "hint_policy": "Prefer short next-step guidance over heavy lore unless the player explicitly asks for background.",
    },
    "nomai_ruins": {
        "entry_key": "诺麦遗迹 翻译器 常见卡点",
        "core_concepts": [
            "Explain how to read Nomai text for direction, not only for lore.",
            "Separate clue clusters so the player can connect conversations across locations.",
            "Clarify when a text wall is giving motivation, route information, or puzzle rules.",
        ],
        "common_misunderstandings": [
            "The player may read text as flavor only and miss action-driving clues.",
            "The player may know the lore meaning but still miss the practical implication.",
        ],
        "hint_policy": "Lead with what the text implies for the current scene, then add background if requested.",
    },
    "ghost_matter": {
        "entry_key": "幽灵物质 危险识别 常见卡点",
        "core_concepts": [
            "Explain how to detect and route around ghost matter safely.",
            "Clarify what information the scout provides in hazardous spaces.",
            "Keep the advice concise and survival-oriented.",
        ],
        "common_misunderstandings": [
            "The player may think the hazard is random or unavoidable.",
            "The player may forget that visual visibility and actual danger placement differ.",
        ],
        "hint_policy": "Use short tactical guidance first. Only expand into lore if the player asks why it exists.",
    },
    "dlc_stranger": {
        "entry_key": "异星客 梦境 文物 常见卡点",
        "core_concepts": [
            "Separate real-world exploration, artifact usage, and dream-world rules.",
            "Explain how observation and reel evidence should change the player's hypothesis.",
            "Preserve DLC discovery by keeping hints one layer shallower than the player's current request.",
        ],
        "common_misunderstandings": [
            "The player may not know whether a clue applies in the real location or the dream layer.",
            "The player may miss that the DLC often teaches rules through repeated environmental evidence.",
        ],
        "hint_policy": "Default to soft hints and observation prompts. Escalate only after repeated frustration or explicit consent.",
    },
}


def _draft_path(adapter_dir: str = "") -> Path:
    return Path(get_runtime_file(DRAFT_FILE_NAME, adapter_dir))


def _now_text() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().split())


def _normalize_review_history(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    history: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        history.append(
            {
                "action": str(item.get("action", "")).strip(),
                "status": str(item.get("status", "")).strip(),
                "at": str(item.get("at", "")).strip(),
                "note": str(item.get("note", "")).strip(),
                "previous_status": str(item.get("previous_status", "")).strip(),
            }
        )
    return history


def _ensure_stub_lifecycle(stub: dict[str, Any]) -> dict[str, Any]:
    review_status = str(stub.get("review_status", "")).strip()
    if review_status not in REVIEW_STATUS_VALUES:
        review_status = "applied" if isinstance(stub.get("applied_to_local_wiki"), dict) else "pending"
    stub["review_status"] = review_status
    stub["reviewed_at"] = str(stub.get("reviewed_at", "")).strip()
    stub["review_note"] = str(stub.get("review_note", "")).strip()
    stub["review_history"] = _normalize_review_history(stub.get("review_history", []))
    if "applied_to_local_wiki" not in stub or not isinstance(stub.get("applied_to_local_wiki"), dict):
        stub["applied_to_local_wiki"] = {}
    return stub


def _append_review_history(
    stub: dict[str, Any],
    *,
    action: str,
    status: str,
    note: str = "",
    previous_status: str = "",
) -> None:
    history = _normalize_review_history(stub.get("review_history", []))
    history.append(
        {
            "action": action.strip(),
            "status": status.strip(),
            "at": _now_text(),
            "note": note.strip(),
            "previous_status": previous_status.strip(),
        }
    )
    stub["review_history"] = history[-20:]


def _load_drafts(adapter_dir: str = "") -> dict[str, Any]:
    path = _draft_path(adapter_dir)
    if not path.exists():
        return {"version": 1, "updated_at": "", "drafts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "updated_at": "", "drafts": {}}
    if not isinstance(data, dict):
        return {"version": 1, "updated_at": "", "drafts": {}}
    drafts = data.get("drafts", {})
    return {
        "version": int(data.get("version", 1) or 1),
        "updated_at": str(data.get("updated_at", "")).strip(),
        "drafts": {
            str(key).strip(): _ensure_stub_lifecycle(dict(value))
            for key, value in drafts.items()
            if isinstance(key, str) and isinstance(value, dict)
        }
        if isinstance(drafts, dict)
        else {},
    }


def _save_drafts(data: dict[str, Any], adapter_dir: str = "") -> None:
    path = _draft_path(adapter_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)


def _wiki_write_path(adapter_dir: str = "") -> Path:
    _wiki_data, wiki_path = load_local_wiki(adapter_dir)
    if wiki_path:
        return Path(wiki_path).resolve()

    if adapter_dir:
        return (Path(adapter_dir) / "skills" / WIKI_FILE_NAME).resolve()
    return (Path(__file__).resolve().parent / WIKI_FILE_NAME).resolve()


def _load_wiki_for_write(adapter_dir: str = "") -> tuple[dict[str, Any], Path]:
    wiki_data, wiki_path = load_local_wiki(adapter_dir)
    path = Path(wiki_path).resolve() if wiki_path else _wiki_write_path(adapter_dir)
    return (wiki_data if isinstance(wiki_data, dict) else {}), path


def _save_local_wiki(data: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(path)


def _find_topic_rule(topic_id: str) -> dict[str, Any]:
    for rule in TOPIC_RULES:
        if str(rule.get("id", "")).strip() == topic_id.strip():
            return dict(rule)
    return {}


def _score_case_for_rule(case: dict[str, Any], rule: dict[str, Any]) -> int:
    score = 0
    scene_guess = str(case.get("scene_guess", "")).strip()
    if scene_guess in rule.get("scene_guesses", ()):
        score += 3

    case_tags = {item.strip() for item in str(case.get("scene_tags", "")).split(",") if item.strip()}
    rule_tags = set(rule.get("scene_tags", ()))
    score += len(case_tags & rule_tags)

    text_pool = " ".join(
        [
            str(case.get("player_question", "")).strip().lower(),
            str(case.get("missing_knowledge", "")).strip().lower(),
            str(case.get("followup_needed", "")).strip().lower(),
        ]
    )
    if any(str(keyword).strip().lower() in text_pool for keyword in rule.get("keywords", ())):
        score += 2
    return score


def _candidate_by_topic_id(report: dict[str, Any], topic_id: str) -> dict[str, Any]:
    topic_id = topic_id.strip()
    for candidate in report.get("topic_candidates", []):
        if str(candidate.get("topic_id", "")).strip() == topic_id:
            return dict(candidate)
    return {}


def _select_draft_key(drafts: dict[str, Any], topic_id: str = "") -> str:
    entries = drafts.get("drafts", {})
    if not isinstance(entries, dict) or not entries:
        return ""
    if topic_id.strip() and topic_id.strip() in entries:
        return topic_id.strip()
    return next(reversed(entries))


def _select_topic_candidate(report: dict[str, Any], topic_id: str = "") -> dict[str, Any]:
    if topic_id.strip():
        explicit = _candidate_by_topic_id(report, topic_id)
        if explicit:
            return explicit
    recommended = report.get("recommended_topics", [])
    if recommended:
        return dict(recommended[0])
    candidates = report.get("topic_candidates", [])
    if candidates:
        return dict(candidates[0])
    return {}


def _example_questions(cases: list[dict[str, Any]], limit: int = MAX_EXAMPLE_QUESTIONS) -> list[str]:
    results: list[str] = []
    for case in cases:
        question = _normalize_text(str(case.get("player_question", "")).replace("\n", " "))
        if question and question not in results:
            results.append(question)
        if len(results) >= limit:
            break
    return results


def _related_segments(cases: list[dict[str, Any]]) -> list[str]:
    seen: list[str] = []
    for case in cases:
        segment = str(case.get("progress_segment", "")).strip()
        if segment and segment not in seen:
            seen.append(segment)
    return seen[:4]


def _source_case_ids(cases: list[dict[str, Any]]) -> list[str]:
    return [str(case.get("id", "")).strip() for case in cases[:4] if str(case.get("id", "")).strip()]


def _build_applied_wiki_entry(stub: dict[str, Any]) -> dict[str, Any]:
    draft_entry = stub.get("draft_entry", {})
    return {
        "_entry_type": "case_memory_stub_applied",
        "title": str(draft_entry.get("title", "")).strip(),
        "status": "applied_to_local_wiki",
        "source_topic_id": str(stub.get("topic_id", "")).strip(),
        "source_coverage": str(stub.get("coverage", "")).strip(),
        "matched_wiki_entry": str(stub.get("matched_wiki_entry", "")).strip(),
        "summary": str(draft_entry.get("why_now", "")).strip(),
        "scene_scope": list(draft_entry.get("scene_scope", [])),
        "related_progress_segments": list(draft_entry.get("related_progress_segments", [])),
        "player_need_patterns": list(draft_entry.get("player_need_patterns", [])),
        "common_questions": list(draft_entry.get("common_questions", [])),
        "core_concepts_to_cover": list(draft_entry.get("core_concepts_to_cover", [])),
        "common_misunderstandings": list(draft_entry.get("common_misunderstandings", [])),
        "likely_missing_knowledge": str(draft_entry.get("likely_missing_knowledge", "")).strip(),
        "hint_policy": str(draft_entry.get("hint_policy", "")).strip(),
        "source_case_ids": list(draft_entry.get("source_case_ids", [])),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
    }


def build_wiki_stub(topic_id: str = "", adapter_dir: str = "") -> dict[str, Any]:
    report = analyze_wiki_gaps(adapter_dir=adapter_dir)
    candidate = _select_topic_candidate(report, topic_id=topic_id)
    if not candidate:
        return {
            "available": False,
            "error": "No wiki-gap topic candidate is available yet.",
        }

    topic_id = str(candidate.get("topic_id", "")).strip()
    rule = _find_topic_rule(topic_id)
    meta = TOPIC_STUB_META.get(topic_id, {})
    cases = [case for case in load_case_log(adapter_dir).get("cases", []) if isinstance(case, dict)]
    related_cases = [case for case in cases if _score_case_for_rule(case, rule) > 0] if rule else []
    related_cases.sort(key=lambda case: str(case.get("timestamp", "")), reverse=True)

    entry_key = str(meta.get("entry_key", candidate.get("label", topic_id))).strip() or topic_id
    core_concepts = list(meta.get("core_concepts", [])) or [
        "Explain the minimum rule or clue the player usually lacks in this topic.",
        "Separate light-hint guidance from direct explanation.",
        "Keep the entry tied to concrete scene signals rather than abstract lore only.",
    ]
    misunderstandings = list(meta.get("common_misunderstandings", [])) or [
        "Players often understand part of the clue but miss the scene-level application.",
    ]
    hint_policy = str(meta.get("hint_policy", "")).strip() or "Default to progressive hinting and escalate only when asked."

    top_scene = str(candidate.get("top_scene", "")).strip()
    top_missing = str(candidate.get("top_missing_knowledge", "")).strip()
    draft_entry = {
        "title": str(candidate.get("label", topic_id)).strip() or topic_id,
        "status": "draft_from_case_memory",
        "why_now": str(candidate.get("recommendation_reason", "")).strip(),
        "scene_scope": [item for item in [top_scene] if item],
        "related_progress_segments": _related_segments(related_cases),
        "player_need_patterns": sorted(
            {
                str(case.get("player_need_type", "")).strip()
                for case in related_cases
                if str(case.get("player_need_type", "")).strip()
            }
        ),
        "common_questions": _example_questions(related_cases),
        "core_concepts_to_cover": core_concepts,
        "common_misunderstandings": misunderstandings,
        "likely_missing_knowledge": top_missing,
        "hint_policy": hint_policy,
        "source_case_ids": _source_case_ids(related_cases),
    }

    return {
        "available": True,
        "topic_id": topic_id,
        "entry_key": entry_key,
        "coverage": str(candidate.get("coverage", "missing")).strip() or "missing",
        "matched_wiki_entry": str(candidate.get("matched_wiki_entry", "")).strip(),
        "case_count": int(candidate.get("case_count", 0) or 0),
        "unresolved_count": int(candidate.get("unresolved_count", 0) or 0),
        "draft_entry": draft_entry,
    }


def format_wiki_stub_summary(stub: dict[str, Any]) -> str:
    if not stub.get("available"):
        return str(stub.get("error", "Wiki stub unavailable."))

    draft_entry = stub.get("draft_entry", {})
    lines = [
        "Wiki stub draft:",
        (
            f"- topic_id={stub.get('topic_id', 'unknown')} | "
            f"coverage={stub.get('coverage', 'missing')} | "
            f"case_count={stub.get('case_count', 0)} | "
            f"unresolved={stub.get('unresolved_count', 0)}"
        ),
        f"- entry_key={stub.get('entry_key', '')}",
    ]
    if draft_entry.get("scene_scope"):
        lines.append("- scene_scope=" + " / ".join(draft_entry.get("scene_scope", [])))
    if draft_entry.get("related_progress_segments"):
        lines.append("- progress_segments=" + " / ".join(draft_entry.get("related_progress_segments", [])))
    if draft_entry.get("player_need_patterns"):
        lines.append("- player_need_patterns=" + " / ".join(draft_entry.get("player_need_patterns", [])))
    if draft_entry.get("common_questions"):
        lines.append("- example_question=" + draft_entry.get("common_questions", [""])[0])
    if draft_entry.get("likely_missing_knowledge"):
        lines.append("- likely_missing_knowledge=" + str(draft_entry.get("likely_missing_knowledge", "")))
    lines.append("- save_rule=Use `save_wiki_stub_draft` to persist this draft into wiki_stub_drafts.json.")
    return "\n".join(lines)


def generate_wiki_stub(view: str = "summary", topic_id: str = "", adapter_dir: str = "", **_kwargs) -> str:
    stub = build_wiki_stub(topic_id=topic_id, adapter_dir=adapter_dir)
    if view == "all":
        return json.dumps(stub, ensure_ascii=False, indent=2)
    return format_wiki_stub_summary(stub)


def save_wiki_stub_draft(
    topic_id: str = "",
    overwrite: bool = False,
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    stub = build_wiki_stub(topic_id=topic_id, adapter_dir=adapter_dir)
    if not stub.get("available"):
        return str(stub.get("error", "Wiki stub unavailable."))

    drafts = _load_drafts(adapter_dir)
    draft_key = str(stub.get("topic_id", "")).strip() or str(stub.get("entry_key", "")).strip()
    existing = drafts.setdefault("drafts", {}).get(draft_key)
    if existing and not overwrite:
        return f"Draft already exists for {draft_key}. Use overwrite=true to replace it."

    if isinstance(existing, dict):
        stub["review_status"] = str(existing.get("review_status", "pending")).strip() or "pending"
        stub["reviewed_at"] = str(existing.get("reviewed_at", "")).strip()
        stub["review_note"] = str(existing.get("review_note", "")).strip()
        stub["review_history"] = _normalize_review_history(existing.get("review_history", []))
        stub["applied_to_local_wiki"] = existing.get("applied_to_local_wiki", {})
        _append_review_history(
            stub,
            action="regenerated",
            status=str(stub.get("review_status", "pending")).strip(),
            note="Draft content was regenerated from latest case evidence.",
            previous_status=str(existing.get("review_status", "")).strip(),
        )
    else:
        stub["review_status"] = "pending"
        stub["reviewed_at"] = ""
        stub["review_note"] = ""
        stub["review_history"] = []
        stub["applied_to_local_wiki"] = {}
        _append_review_history(
            stub,
            action="created",
            status="pending",
            note="Draft saved from wiki-gap recommendation.",
        )

    drafts["drafts"][draft_key] = _ensure_stub_lifecycle(stub)
    drafts["updated_at"] = _now_text()
    _save_drafts(drafts, adapter_dir)
    return f"Saved wiki stub draft for {draft_key}."


def apply_wiki_stub_to_local_wiki(
    topic_id: str = "",
    overwrite: bool = False,
    target_entry_key: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    drafts = _load_drafts(adapter_dir)
    draft_key = _select_draft_key(drafts, topic_id=topic_id)
    stub: dict[str, Any]
    saved_draft = False

    if draft_key:
        stub = _ensure_stub_lifecycle(dict(drafts.get("drafts", {}).get(draft_key, {})))
        saved_draft = True
    else:
        stub = _ensure_stub_lifecycle(build_wiki_stub(topic_id=topic_id, adapter_dir=adapter_dir))
        draft_key = str(stub.get("topic_id", "")).strip()
        saved_draft = True

    if not stub.get("available"):
        return str(stub.get("error", "Wiki stub unavailable."))

    wiki_data, wiki_path = _load_wiki_for_write(adapter_dir)
    draft_entry = stub.get("draft_entry", {})
    explicit_target = str(target_entry_key or "").strip()
    matched_key = str(stub.get("matched_wiki_entry", "")).strip()
    entry_key = explicit_target or matched_key or str(stub.get("entry_key", "")).strip() or draft_key
    if not entry_key:
        return "Wiki stub has no valid entry key."

    if entry_key in wiki_data and not overwrite:
        return f"Wiki entry already exists for {entry_key}. Use overwrite=true to replace it."

    wiki_data[entry_key] = _build_applied_wiki_entry(stub)
    _save_local_wiki(wiki_data, wiki_path)

    draft_entry["status"] = "applied_to_local_wiki"
    stub["draft_entry"] = draft_entry
    previous_status = str(stub.get("review_status", "")).strip()
    stub["review_status"] = "applied"
    stub["reviewed_at"] = _now_text()
    stub["review_note"] = "Promoted into local wiki."
    _append_review_history(
        stub,
        action="applied",
        status="applied",
        note=f"Promoted into local wiki entry {entry_key}.",
        previous_status=previous_status,
    )
    stub["applied_to_local_wiki"] = {
        "entry_key": entry_key,
        "wiki_path": _display_path(str(wiki_path)),
        "applied_at": _now_text(),
    }

    if saved_draft and draft_key:
        drafts.setdefault("drafts", {})[draft_key] = _ensure_stub_lifecycle(stub)
        drafts["updated_at"] = _now_text()
        _save_drafts(drafts, adapter_dir)

    return f"Applied wiki stub {draft_key or entry_key} into local wiki entry {entry_key}."


def review_wiki_stub_draft(
    action: str,
    topic_id: str = "",
    note: str = "",
    adapter_dir: str = "",
    **_kwargs,
) -> str:
    normalized_action = str(action or "").strip().lower()
    if normalized_action not in REVIEW_ACTION_TO_STATUS:
        valid = ", ".join(sorted(REVIEW_ACTION_TO_STATUS))
        return f"Unsupported wiki stub review action: {action}. Use one of: {valid}."

    drafts = _load_drafts(adapter_dir)
    draft_key = _select_draft_key(drafts, topic_id=topic_id)
    if not draft_key:
        return "No saved wiki stub draft was found."

    stub = _ensure_stub_lifecycle(dict(drafts.get("drafts", {}).get(draft_key, {})))
    current_status = str(stub.get("review_status", "pending")).strip() or "pending"
    next_status = REVIEW_ACTION_TO_STATUS[normalized_action]

    if current_status == "applied" and normalized_action in {"approve", "reject", "reopen"}:
        return f"Draft {draft_key} has already been applied. Only archive is allowed now."
    if current_status == next_status:
        return f"Draft {draft_key} is already in status {current_status}."

    stub["review_status"] = next_status
    stub["reviewed_at"] = _now_text()
    stub["review_note"] = str(note or "").strip()
    _append_review_history(
        stub,
        action=normalized_action,
        status=next_status,
        note=str(note or "").strip(),
        previous_status=current_status,
    )

    drafts.setdefault("drafts", {})[draft_key] = _ensure_stub_lifecycle(stub)
    drafts["updated_at"] = _now_text()
    _save_drafts(drafts, adapter_dir)
    return f"Updated wiki stub draft {draft_key}: {current_status} -> {next_status}."


def read_wiki_stub_drafts(view: str = "summary", adapter_dir: str = "", **_kwargs) -> str:
    drafts = _load_drafts(adapter_dir)
    if view == "all":
        return json.dumps(drafts, ensure_ascii=False, indent=2)

    entries = drafts.get("drafts", {})
    normalized_view = str(view or "summary").strip().lower()
    filtered_entries = entries
    if normalized_view in REVIEW_STATUS_VALUES:
        filtered_entries = {
            key: stub
            for key, stub in entries.items()
            if str(stub.get("review_status", "pending")).strip() == normalized_view
        }

    status_counts = {
        status: sum(
            1
            for stub in entries.values()
            if str(stub.get("review_status", "pending")).strip() == status
        )
        for status in REVIEW_STATUS_VALUES
    }
    lines = [
        "Wiki stub drafts:",
        f"- total_drafts={len(entries)}",
        "- statuses="
        + " / ".join(f"{status}:{count}" for status, count in status_counts.items()),
    ]
    if drafts.get("updated_at"):
        lines.append(f"- updated_at={drafts['updated_at']}")
    if normalized_view in REVIEW_STATUS_VALUES:
        lines.append(f"- filtered_view={normalized_view} | filtered_total={len(filtered_entries)}")
    for key, stub in list(filtered_entries.items())[-3:]:
        applied = stub.get("applied_to_local_wiki", {})
        applied_text = ""
        if isinstance(applied, dict) and str(applied.get("entry_key", "")).strip():
            applied_text = f" | applied={applied.get('entry_key', '')}"
        review_note = str(stub.get("review_note", "")).strip()
        note_text = f" | note={review_note}" if review_note else ""
        lines.append(
            "- "
            f"{key} | status={stub.get('review_status', 'pending')} | coverage={stub.get('coverage', 'missing')} | "
            f"case_count={stub.get('case_count', 0)} | "
            f"entry_key={stub.get('entry_key', '')}{applied_text}{note_text}"
        )
    return "\n".join(lines)
