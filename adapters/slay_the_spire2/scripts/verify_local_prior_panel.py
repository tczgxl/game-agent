from __future__ import annotations

import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[3]
ADAPTER_DIR = Path(__file__).resolve().parents[1]

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

sys.argv = ["ow_companion_llm.py", "--adapter_dir", str(ADAPTER_DIR)]

import ow_companion_llm as host  # noqa: E402
from adapters.slay_the_spire2.scripts.verify_route_absolute_floors import build_sample_state  # noqa: E402


def main() -> int:
    state = build_sample_state()
    prior = host.get_local_scene_prior("map select", request_state=state)
    if not isinstance(prior, dict):
        raise AssertionError("local scene prior missing")

    panel = host.build_runtime_panel_payload(
        user_text="map select",
        request_state=state,
        runtime_metrics={
            "local_scene_prior": prior,
            "response_path": "single_model_reply",
            "tool_execution_mode": "none",
        },
        selected_tool_names=["execute_action"],
        successful_tool_names=[],
        image_attached=False,
        vision_enabled=False,
        vision_error="",
        enable_session_summary=True,
    )
    debug_text = host.build_runtime_debug_text_v2(
        panel_payload=panel,
        runtime_metrics={
            "local_scene_prior": prior,
            "response_path": "single_model_reply",
            "tool_execution_mode": "none",
        },
        selected_tool_names=["execute_action"],
        successful_tool_names=[],
    )

    required_debug_fragments = (
        "PRIOR_ONLY",
        'execute_action(command="choose_map_node", option_index=0)',
        "[local prior]",
    )
    for fragment in required_debug_fragments:
        if fragment not in debug_text:
            raise AssertionError(f"debug text missing {fragment!r}\n\n{debug_text}")

    if str(panel.get("local_confidence_level", "")).strip().lower() not in {"high", "medium", "low"}:
        raise AssertionError(f"unexpected local confidence level: {panel!r}")

    print("verify_local_prior_panel: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
