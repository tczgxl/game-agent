from __future__ import annotations


IRONCLAD_SCOPE_LABEL = "\u6218\u58eb"
IRONCLAD_ID_MARKERS = {"ironclad", "warrior"}
IRONCLAD_NAME_MARKERS = {"\u6218\u58eb", "ironclad", "warrior"}


def tool_name(tool: dict) -> str:
    if not isinstance(tool, dict):
        return ""
    return str(tool.get("function", {}).get("name", "")).strip()


def normalize_scope_text(value) -> str:
    text = str(value or "").strip().lower()
    for token in (" ", "\n", "\t", "\r", "_", "-", "/", "\\"):
        text = text.replace(token, "")
    return text


def get_current_character_info(state: dict) -> dict:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    character_id = str(run.get("character_id", "")).strip()
    character_name = str(run.get("character_name", "")).strip()

    if not character_id and not character_name:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        character_id = str(player.get("character_id", "")).strip()
        character_name = str(player.get("character_name", "")).strip()

    if not character_id and not character_name:
        character_select = state.get("character_select", {}) if isinstance(state.get("character_select"), dict) else {}
        character_id = str(character_select.get("selected_character_id", "")).strip()
        character_name = str(character_select.get("selected_character_name", "")).strip()

    return {
        "character_id": character_id,
        "character_name": character_name,
    }


def is_ironclad_character(state: dict) -> bool | None:
    info = get_current_character_info(state)
    normalized_id = normalize_scope_text(info.get("character_id", ""))
    normalized_name = normalize_scope_text(info.get("character_name", ""))

    if not normalized_id and not normalized_name:
        return None

    if any(marker in normalized_id for marker in IRONCLAD_ID_MARKERS):
        return True
    if any(marker in normalized_name for marker in IRONCLAD_NAME_MARKERS):
        return True
    return False


def ironclad_scope_message(state: dict, topic: str) -> str:
    info = get_current_character_info(state)
    label = info.get("character_name") or info.get("character_id") or "当前角色"
    return (
        f"当前 STS2 demo 只对【{IRONCLAD_SCOPE_LABEL}】提供完整的{topic}建议。"
        f"你这一局识别到的角色是【{label}】，我先不做构筑级判断，避免误导。"
    )


def get_deck_cards(state: dict) -> list[dict]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    deck = run.get("deck", [])
    return deck if isinstance(deck, list) else []


def get_visible_card_choices(state: dict, fallback_cards=None) -> list:
    reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
    reward_cards = reward.get("card_options", [])
    if isinstance(reward_cards, list) and reward_cards:
        return reward_cards

    selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
    selection_cards = selection.get("cards", [])
    if isinstance(selection_cards, list) and selection_cards:
        return selection_cards

    return list(fallback_cards or [])


def build_demo_scope_context(state: dict) -> list[str]:
    ironclad_status = is_ironclad_character(state)
    info = get_current_character_info(state)
    label = info.get("character_name") or info.get("character_id") or "unknown"

    lines = [
        "",
        "Demo scope:",
        "- Full strategic build support is currently limited to Ironclad only.",
        "- For reward-card picks and deck-card picks, use deck/archetype reasoning before the final recommendation.",
        "- Final replies should be natural-language advice rather than internal tool or analysis traces.",
        "- Do not invent hidden card costs, hidden effects, or unsupported route logic.",
    ]
    if ironclad_status is True:
        lines.append(f"- Current run character: {label}. Full build advice is allowed.")
    elif ironclad_status is False:
        lines.append(f"- Current run character: {label}. Block detailed build, route, and card-pick advice for this class.")
    else:
        lines.append("- Current run character is unknown. Stay conservative when class-specific reasoning would matter.")
    return lines


__all__ = [
    "IRONCLAD_SCOPE_LABEL",
    "build_demo_scope_context",
    "get_current_character_info",
    "get_deck_cards",
    "get_visible_card_choices",
    "ironclad_scope_message",
    "is_ironclad_character",
    "normalize_scope_text",
    "tool_name",
]
