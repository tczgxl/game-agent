from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
COMBAT_FIXTURE = ADAPTER_DIR / "fixtures" / "captured" / "act2_reptomancer_t3.json"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def build_map_state() -> dict:
    return {
        "screen": "MAP",
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 72,
            "max_hp": 80,
            "gold": 99,
            "floor": 3,
            "relics": [],
            "deck": [
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Defend"},
                {"name": "Defend"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
        "map": {
            "available_nodes": [
                {"index": 0, "node_type": "event", "row": 5, "col": 0},
                {"index": 1, "node_type": "monster", "row": 5, "col": 1},
                {"index": 2, "node_type": "rest", "row": 5, "col": 2},
            ],
            "nodes": [
                {"row": 5, "col": 0, "node_type": "event", "children": [{"row": 6, "col": 0}]},
                {"row": 5, "col": 1, "node_type": "monster", "children": [{"row": 6, "col": 1}]},
                {"row": 5, "col": 2, "node_type": "rest", "children": [{"row": 6, "col": 2}]},
                {"row": 6, "col": 0, "node_type": "event", "children": []},
                {"row": 6, "col": 1, "node_type": "monster", "children": []},
                {"row": 6, "col": 2, "node_type": "shop", "children": []},
            ],
        },
        "available_actions": ["choose_map_node"],
    }


def build_event_state() -> dict:
    return {
        "screen": "EVENT",
        "event": {
            "title": "祝福神殿",
            "options": [
                {"index": 0, "title": "获得一个随机遗物"},
                {"index": 1, "title": "将一张牌升级"},
                {"index": 2, "title": "最大生命值+7"},
            ],
        },
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 34,
            "max_hp": 80,
            "gold": 120,
            "floor": 5,
            "deck": [
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
        "available_actions": ["choose_event_option"],
    }


def build_reward_state() -> dict:
    return {
        "screen": "REWARD",
        "reward": {
            "card_options": [
                {"name": "Shrug It Off"},
                {"name": "Armaments"},
                {"name": "Anger"},
            ]
        },
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 60,
            "max_hp": 80,
            "gold": 99,
            "floor": 3,
            "deck": [
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
    }


def build_remove_state() -> dict:
    return {
        "screen": "CARD_SELECTION",
        "selection": {
            "prompt": "Choose a card to remove",
            "cards": [
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 60,
            "max_hp": 80,
            "gold": 99,
            "floor": 3,
            "deck": [
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
        },
        "available_actions": ["choose_card"],
    }


def build_shop_state() -> dict:
    return {
        "screen": "SHOP",
        "shop": {
            "is_open": True,
            "cards": [{"name": "Demon Form"}, {"name": "Uppercut"}],
            "relics": [{"name": "Burning Blood"}],
            "card_remove_cost": 75,
        },
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 52,
            "max_hp": 80,
            "gold": 175,
            "floor": 7,
            "deck": [
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Bash"},
            ],
            "relics": [],
        },
    }


def build_postmortem_state() -> dict:
    return {
        "screen": "DEFEAT",
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 0,
            "max_hp": 80,
            "gold": 15,
            "floor": 18,
            "deck": [
                {"name": "Strike"},
                {"name": "Strike"},
                {"name": "Defend"},
                {"name": "Defend"},
                {"name": "Bash"},
                {"name": "Inflame"},
            ],
            "relics": [],
        },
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


def expect_contains(text: object, needle: str, label: str) -> None:
    haystack = str(text or "")
    expect(needle in haystack, label, f"missing {needle!r}\n{haystack}")


def expect_not_contains(text: object, needle: str, label: str) -> None:
    haystack = str(text or "")
    expect(needle not in haystack, label, f"stale fragment {needle!r}\n{haystack}")


def main() -> int:
    checks: list[tuple[str, callable]] = []
    combat_state = load_combat_state()

    def add(name: str, fn):
        checks.append((name, fn))

    add(
        "query_event_decision",
        lambda: (
            lambda result: (
                expect_contains(result, "最佳事件选项", "query_event_decision"),
                expect_contains(result, "序号", "query_event_decision"),
                expect_not_contains(result, "Best event option", "query_event_decision"),
            )
        )(skills.query_event_decision("祝福神殿", request_state=build_event_state())),
    )
    add(
        "query_card_pick",
        lambda: (
            lambda result: (
                expect_contains(result.get("sys_msg"), "选卡建议", "query_card_pick"),
                expect("reply_lock" in result, "query_card_pick", "missing reply_lock"),
                expect(result["reply_lock"].get("option_index") == 0, "query_card_pick", repr(result["reply_lock"])),
            )
        )(skills.query_card_pick(request_state=build_reward_state())),
    )
    add(
        "query_card_remove",
        lambda: (
            lambda result: (
                expect_contains(result, "删牌建议", "query_card_remove"),
                expect_contains(result, "推荐删除", "query_card_remove"),
            )
        )(skills.query_card_remove(request_state=build_remove_state())),
    )
    add(
        "query_route_planning",
        lambda: (
            lambda result: (
                expect_contains(result.get("direct_reply"), "路线", "query_route_planning"),
                expect("reply_lock" in result, "query_route_planning", "missing reply_lock"),
                expect(isinstance(result["reply_lock"].get("option_index"), int), "query_route_planning", repr(result["reply_lock"])),
            )
        )(skills.query_route_planning(request_state=build_map_state())),
    )
    add(
        "query_shop_analysis",
        lambda: (
            lambda result: (
                expect_contains(result.get("sys_msg"), "商店分析", "query_shop_analysis"),
                expect_contains(result.get("sys_msg"), "金币", "query_shop_analysis"),
            )
        )(skills.query_shop_analysis(request_state=build_shop_state())),
    )
    add(
        "query_run_postmortem",
        lambda: (
            lambda result: (
                expect_contains(result.get("sys_msg"), "失败复盘", "query_run_postmortem"),
                expect_contains(result.get("sys_msg"), "修正优先级", "query_run_postmortem"),
            )
        )(skills.query_run_postmortem(request_state=build_postmortem_state())),
    )
    add(
        "query_monster_guide",
        lambda: (
            lambda result: (
                expect_contains(result, "怪物打法图鉴", "query_monster_guide"),
                expect_contains(result, "威胁等级", "query_monster_guide"),
            )
        )(skills.query_monster_guide(request_state=combat_state)),
    )
    add(
        "query_combat_action_preview",
        lambda: (
            lambda result: (
                expect(result.get("enabled") is True, "query_combat_action_preview", repr(result)),
                expect_contains(result.get("label"), "痛击", "query_combat_action_preview"),
                expect(result.get("confidence", 0.0) > 0.0, "query_combat_action_preview", repr(result)),
            )
        )(skills.query_combat_action_preview(request_state=combat_state, action_name="play_card", card_index=1, target_index=0)),
    )
    add(
        "query_combat_turn_plan",
        lambda: (
            lambda result: (
                expect(isinstance(result.get("steps"), list) and len(result["steps"]) >= 1, "query_combat_turn_plan", repr(result)),
                expect(result.get("confidence", 0.0) > 0.0, "query_combat_turn_plan", repr(result)),
            )
        )(skills.query_combat_turn_plan(request_state=combat_state, max_steps=3)),
    )
    add(
        "record_case_memory",
        lambda: (
            lambda result: (
                expect(result.get("recorded") is True, "record_case_memory", repr(result)),
                expect(bool(str(result.get("summary", "")).strip()), "record_case_memory", repr(result)),
                expect(isinstance(result.get("record_id"), str) and bool(result.get("record_id")), "record_case_memory", repr(result)),
            )
        )(skills.record_case_memory(
            case_text="地图先验不要只剩参数。",
            tags=["ux", "route"],
            promote_to_rule=False,
            request_state=build_map_state(),
        )),
    )
    add(
        "execute_action",
        lambda: (
            lambda result: (
                expect_contains(result, "动作", "execute_action"),
                expect_contains(result, "场景", "execute_action"),
                expect_not_contains(result, "Action execution failed", "execute_action"),
            )
        )(
            skills.execute_action(command="choose_map_node", option_index=0),
        ),
    )
    add(
        "get_active_tools",
        lambda: (
            lambda names: (
                expect({"query_monster_guide", "query_combat_action_preview", "query_combat_turn_plan"} <= set(names), "get_active_tools combat", repr(names)),
                expect("query_route_planning" in [tool["function"]["name"] for tool in skills.get_active_tools(all_tools=skills.TOOLS, request_state=build_map_state(), user_text="地图路线", allow_ai_action=False)], "get_active_tools map", "missing route tool"),
                expect("query_card_pick" in [tool["function"]["name"] for tool in skills.get_active_tools(all_tools=skills.TOOLS, request_state=build_reward_state(), user_text="选牌", allow_ai_action=False)], "get_active_tools reward", "missing pick tool"),
            )
        )([tool["function"]["name"] for tool in skills.get_active_tools(all_tools=skills.TOOLS, request_state=combat_state, user_text="看下战斗", allow_ai_action=False)]),
    )

    original_execute_action = skills.api_layer.execute_action
    skills.api_layer.execute_action = lambda action_name, args: {
        "status": "ok",
        "state": {
            "screen": "MAP",
            "available_actions": ["choose_map_node"],
        },
    }
    try:
        passed = 0
        failures: list[str] = []
        for name, fn in checks:
            try:
                fn()
            except Exception as error:
                failures.append(f"[FAIL] {name}: {error}")
            else:
                passed += 1
                print(f"[PASS] {name}")
    finally:
        skills.api_layer.execute_action = original_execute_action

    if failures:
        for item in failures:
            print(item)
        print(f"\nSummary: {passed}/{len(checks)} checks passed.")
        return 1

    print(f"\nSummary: {passed}/{len(checks)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
