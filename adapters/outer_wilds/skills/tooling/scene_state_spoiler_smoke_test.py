from __future__ import annotations

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from adapters.outer_wilds.skills import scene_state as ss


def _fake_snapshot(*, save_dir: str = "") -> dict:
    _ = save_dir
    return {
        "available": True,
        "primary_segment": {"key": "final_route_ready"},
        "dlc_segment": {"key": "dlc_dream_entry"},
    }


def run() -> None:
    original_get_progress_snapshot = ss.get_progress_snapshot
    ss.get_progress_snapshot = _fake_snapshot
    try:
        location_state = ss.infer_scene_state(
            user_text="这是哪？",
            spoiler_level="normal",
            interaction_mode="advisor",
        )
        assert location_state["help_request"] is True
        assert location_state["player_need_type"] == "navigation"
        assert location_state["spoiler_clarify_first"] is False
        assert location_state["should_clarify"] is False
        assert location_state["response_posture"] == "route_guidance"
        assert str(location_state.get("spoiler_guard", "")).strip() == ""

        casual_state = ss.infer_scene_state(
            user_text="你在吗",
            spoiler_level="normal",
            interaction_mode="advisor",
        )
        assert casual_state["help_request"] is False
        assert casual_state["spoiler_clarify_first"] is False
    finally:
        ss.get_progress_snapshot = original_get_progress_snapshot

    print("scene_state_spoiler_smoke_test: PASS")


if __name__ == "__main__":
    run()
