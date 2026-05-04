from __future__ import annotations

import json
import os
import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
COMBAT_FIXTURE = ADAPTER_DIR / "fixtures" / "captured" / "act2_reptomancer_t3.json"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def build_event_state() -> dict:
    return {
        "screen": "EVENT",
        "event": {
            "title": "Golden Idol",
            "options": [
                {"index": 0, "title": "Take damage and claim the idol"},
                {"index": 1, "title": "Leave"},
            ],
        },
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 41,
            "max_hp": 80,
            "gold": 118,
            "floor": 7,
            "deck": [
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
        "available_actions": ["choose_event_option"],
    }


def load_combat_state() -> dict:
    payload = json.loads(COMBAT_FIXTURE.read_text(encoding="utf-8"))
    state = payload.get("state", {})
    if not isinstance(state, dict):
        raise ValueError(f"Unexpected combat fixture shape: {COMBAT_FIXTURE}")
    return state


def expect(condition: bool, label: str, detail: str = "") -> None:
    if not condition:
        raise AssertionError(f"{label} failed{': ' + detail if detail else ''}")


def main() -> int:
    combat_state = load_combat_state()
    event_state = build_event_state()

    original_profile = os.environ.get("STS2_TOOL_PROFILE", "")
    try:
        os.environ["STS2_TOOL_PROFILE"] = "full"

        tool_profile = skills.get_tool_profile(request_state=combat_state)
        expect(tool_profile.get("profile") == "full", "get_tool_profile", repr(tool_profile))
        expect("query_combat_turn_plan" in list(tool_profile.get("tool_surface", []) or []), "get_tool_profile", repr(tool_profile))

        planner_context = skills.get_planner_context(
            user_text="What is the safest line?",
            request_state=combat_state,
        )
        expect(bool(str(planner_context.get("state_revision", "")).strip()), "get_planner_context", repr(planner_context))
        expect("shared_scene_snapshot" in planner_context, "get_planner_context", repr(planner_context))
        expect("phase_snapshot" in planner_context, "get_planner_context", repr(planner_context))

        planner_handoff = skills.create_planner_handoff(
            user_text="Plan this turn.",
            request_state=combat_state,
        )
        expect(planner_handoff.get("handoff_kind") == "planner", "create_planner_handoff", repr(planner_handoff))
        expect(isinstance(planner_handoff.get("recommended_next_tools"), list), "create_planner_handoff", repr(planner_handoff))

        combat_context = skills.get_combat_context(
            user_text="Preview the turn.",
            request_state=combat_state,
        )
        expect(combat_context.get("available") is True, "get_combat_context", repr(combat_context))
        expect("turn_plan_preview" in combat_context, "get_combat_context", repr(combat_context))

        combat_handoff = skills.create_combat_handoff(
            user_text="Take over combat planning.",
            request_state=combat_state,
        )
        expect(combat_handoff.get("handoff_kind") == "combat", "create_combat_handoff", repr(combat_handoff))
        expect("query_monster_guide" in list(combat_handoff.get("recommended_next_tools", []) or []), "create_combat_handoff", repr(combat_handoff))

        combat_knowledge = skills.append_combat_knowledge(
            note="If both daggers are alive and incoming damage is high, prefer stabilizing before pushing face damage.",
            request_state=combat_state,
            tags=["verification"],
            promote_to_rule=False,
        )
        expect(combat_knowledge.get("recorded") is True, "append_combat_knowledge", repr(combat_knowledge))

        combat_complete = skills.complete_combat_handoff(
            summary="Stabilized first, then prepared the cleaner next turn.",
            request_state=combat_state,
        )
        expect(combat_complete.get("completed") is True, "complete_combat_handoff", repr(combat_complete))

        event_knowledge = skills.append_event_knowledge(
            note="When current HP is healthy, Golden Idol is often worth the immediate pain for future scaling.",
            request_state=event_state,
            tags=["verification"],
            promote_to_rule=False,
        )
        expect(event_knowledge.get("recorded") is True, "append_event_knowledge", repr(event_knowledge))

        event_complete = skills.complete_event_handoff(
            summary="Picked the long-term value option.",
            chosen_option="Take damage and claim the idol",
            request_state=event_state,
        )
        expect(event_complete.get("completed") is True, "complete_event_handoff", repr(event_complete))

        active_tools = skills.get_active_tools(
            all_tools=skills.TOOLS,
            user_text="Plan this combat turn.",
            request_state=combat_state,
        )
        tool_names = {
            str(tool.get("function", {}).get("name", "")).strip()
            for tool in active_tools
            if isinstance(tool, dict)
        }
        expect("get_planner_context" in tool_names, "get_active_tools", repr(sorted(tool_names)))
        expect("get_combat_context" in tool_names, "get_active_tools", repr(sorted(tool_names)))
        expect("create_combat_handoff" in tool_names, "get_active_tools", repr(sorted(tool_names)))

        print("verify_runtime_handoffs: PASS")
        return 0
    finally:
        if original_profile:
            os.environ["STS2_TOOL_PROFILE"] = original_profile
        else:
            os.environ.pop("STS2_TOOL_PROFILE", None)


if __name__ == "__main__":
    raise SystemExit(main())
