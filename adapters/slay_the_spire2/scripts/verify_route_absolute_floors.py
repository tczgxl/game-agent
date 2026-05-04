from __future__ import annotations

import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def build_sample_state() -> dict:
    return {
        "screen": "MAP",
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 62,
            "max_hp": 80,
            "gold": 107,
            "floor": 2,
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
        "available_actions": ["choose_map_node"],
        "map": {
            "available_nodes": [
                {"index": 0, "node_type": "monster", "row": 2, "col": 0},
                {"index": 1, "node_type": "event", "row": 2, "col": 1},
            ],
            "nodes": [
                {
                    "index": 0,
                    "node_type": "monster",
                    "row": 2,
                    "col": 0,
                    "children": [{"row": 3, "col": 0}, {"row": 3, "col": 1}],
                },
                {
                    "index": 1,
                    "node_type": "event",
                    "row": 2,
                    "col": 1,
                    "children": [{"row": 3, "col": 1}],
                },
                {
                    "node_type": "monster",
                    "row": 3,
                    "col": 0,
                    "children": [{"row": 4, "col": 0}],
                },
                {
                    "node_type": "monster",
                    "row": 3,
                    "col": 1,
                    "children": [{"row": 4, "col": 1}],
                },
                {
                    "node_type": "shop",
                    "row": 4,
                    "col": 0,
                    "children": [{"row": 5, "col": 0}],
                },
                {
                    "node_type": "elite",
                    "row": 4,
                    "col": 1,
                    "children": [{"row": 5, "col": 1}],
                },
                {
                    "node_type": "rest",
                    "row": 5,
                    "col": 0,
                    "children": [{"row": 6, "col": 0}],
                },
                {
                    "node_type": "monster",
                    "row": 5,
                    "col": 1,
                    "children": [{"row": 6, "col": 1}],
                },
                {"node_type": "treasure", "row": 6, "col": 0, "children": []},
                {"node_type": "rest", "row": 6, "col": 1, "children": []},
            ],
        },
    }


def require(text: str, needle: str, label: str) -> None:
    if needle not in text:
        raise AssertionError(f"{label} missing expected fragment: {needle!r}\n\n{text}")


def forbid(text: str, needle: str, label: str) -> None:
    if needle in text:
        raise AssertionError(f"{label} contains stale fragment: {needle!r}\n\n{text}")


def main() -> int:
    state = build_sample_state()

    dynamic_context = skills.get_dynamic_context(
        request_state=state,
        action_permission="suggest_only",
        user_text="map select",
    )
    route_payload = skills.query_route_planning(request_state=state)
    direct_reply = route_payload.get("direct_reply", "") if isinstance(route_payload, dict) else ""

    require(dynamic_context, "\u6700\u65e9\u5546\u5e97\u7b2c5\u5c42", "dynamic_context")
    require(dynamic_context, "\u7b2c5\u5c42\u5546\u5e97", "dynamic_context")
    require(dynamic_context, "Local tactical prior for this live scene:", "dynamic_context")
    require(dynamic_context, 'execute_action(command="choose_map_node", option_index=0)', "dynamic_context")
    forbid(dynamic_context, "\u6700\u65e9\u5546\u5e97\u7b2c2\u5c42", "dynamic_context")
    forbid(dynamic_context, "\u7b2c2\u5c42\u5546\u5e97", "dynamic_context")

    require(direct_reply, "\u5de6\u4fa7\u666e\u901a\u6218\u6597", "route_direct_reply")
    require(direct_reply, "\u53f3\u4fa7\u95ee\u53f7\u623f", "route_direct_reply")
    forbid(direct_reply, "\u6700\u65e9\u7b2c2\u5c42\u63a5\u5546\u5e97", "route_direct_reply")
    forbid(direct_reply, "\u7b2c2\u5c42\u5546\u5e97", "route_direct_reply")

    print("verify_route_absolute_floors: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
