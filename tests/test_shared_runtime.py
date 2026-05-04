from __future__ import annotations

import unittest

from adapters.shared.runtime_contract import (
    build_local_decision_prompt,
    build_local_decision_summary,
    build_scene_snapshot_payload,
    build_scene_snapshot_prompt,
    build_scene_snapshot_summary,
    coerce_local_decision,
    coerce_scene_snapshot,
)
from adapters.shared.runtime_observability import (
    build_request_metrics_summary,
    build_request_points,
)


class SharedRuntimeObservabilityTests(unittest.TestCase):
    def test_build_request_points_uses_runtime_usage_metrics(self) -> None:
        entries = [
            {
                "timestamp": "2026-04-15 12:34:56",
                "request_id": "req-1",
                "runtime_metrics": {
                    "prompt_tokens": 120,
                    "completion_tokens": 80,
                    "total_tokens": 200,
                    "usage_source": "chat_completions",
                    "total_ms": 3200,
                    "first_model_ms": 1200,
                    "tool_total_ms": 500,
                    "second_model_ms": 900,
                    "response_path": "second_pass_after_tool_calls",
                },
            }
        ]

        points = build_request_points(entries, tail=6)
        self.assertEqual(1, len(points))
        point = points[0]
        self.assertEqual("12:34", point.label)
        self.assertEqual(120, point.prompt_tokens)
        self.assertEqual(80, point.completion_tokens)
        self.assertEqual(200, point.total_tokens)
        self.assertEqual("chat_completions", point.token_source)
        self.assertEqual("second_pass_after_tool_calls", point.response_path)
        self.assertGreater(point.output_tokens_per_sec, 0.0)

        summary = build_request_metrics_summary(points)
        self.assertEqual(1, summary["tail_count"])
        self.assertEqual({"chat_completions": 1}, summary["token_source_breakdown"])
        self.assertEqual({"second_pass_after_tool_calls": 1}, summary["response_path_breakdown"])
        self.assertEqual("req-1", summary["latest"]["request_id"])

    def test_build_request_points_falls_back_to_legacy_estimate(self) -> None:
        entries = [
            {
                "timestamp": "2026-04-15 08:00:00",
                "request_id": "req-legacy",
                "assistant_reply": "Use the left path first.",
                "assistant_reply_chars": 24,
                "payload_meta": {
                    "user_chars": 18,
                    "image_attached": True,
                },
                "exact_payload_sent_to_ai": {
                    "messages": [
                        {"role": "system", "content": "You are helpful."},
                        {"role": "user", "content": "What should I do?"},
                    ]
                },
                "runtime_metrics": {
                    "total_ms": 1800,
                    "first_model_ms": 1700,
                },
            }
        ]

        points = build_request_points(entries, tail=1)
        self.assertEqual(1, len(points))
        point = points[0]
        self.assertEqual("estimated_text_only", point.token_source)
        self.assertGreater(point.prompt_tokens, 0)
        self.assertGreater(point.completion_tokens, 0)
        self.assertGreater(point.total_tokens, 0)


class SharedRuntimeContractTests(unittest.TestCase):
    def test_scene_snapshot_helpers_normalize_and_render(self) -> None:
        payload = build_scene_snapshot_payload(
            scene_kind="combat",
            title="Elite Fight",
            summary="Two enemies are threatening lethal next turn.",
            focus="Preserve HP while stabilizing block.",
            available_actions=[
                {"name": "play_card", "label": "Play Card"},
                "end_turn",
            ],
            choice_groups=[
                {
                    "title": "Playable Cards",
                    "options": [
                        {"id": "shrug", "label": "Shrug It Off"},
                        {"id": "bash", "label": "Bash"},
                    ],
                }
            ],
            entities=[{"label": "Lagavulin", "kind": "enemy", "summary": "hp 82/82"}],
            resources=[{"label": "energy", "value": "3"}],
            metadata={"screen": "COMBAT"},
        )

        normalized = coerce_scene_snapshot(payload)
        self.assertEqual("combat", normalized["scene_kind"])
        self.assertEqual(2, len(normalized["available_actions"]))
        self.assertEqual("end_turn", normalized["available_actions"][1]["name"])

        summary_text = build_scene_snapshot_summary(normalized)
        prompt_text = build_scene_snapshot_prompt(normalized)
        self.assertIn("Elite Fight", summary_text)
        self.assertIn("actions=2", summary_text)
        self.assertIn("Shared scene snapshot:", prompt_text)
        self.assertIn("Playable Cards", prompt_text)
        self.assertIn("Lagavulin", prompt_text)
        self.assertIn("energy=3", prompt_text)

    def test_local_decision_helpers_build_prompt_and_summary(self) -> None:
        payload = {
            "source": "sts2_local_prompt_contract",
            "reply_lock": {
                "decision_kind": "combat_line",
                "recommended_label": "Play Shrug It Off first",
                "confidence": 0.88,
                "reason_summary": "Need block before taking the heavy hit.",
                "action_name": "execute_action",
                "card_index": 1,
                "target_index": 0,
            },
            "debug_summary": {"screen": "COMBAT"},
        }

        normalized = coerce_local_decision(payload, source_kind="combat")
        self.assertEqual("Play Shrug It Off first", normalized["label"])
        self.assertEqual("combat_line", normalized["decision_kind"])
        self.assertIn('command="execute_action"', normalized["action_call"])

        summary_text = build_local_decision_summary(payload, source_kind="combat")
        prompt_text = build_local_decision_prompt(payload, source_kind="combat")
        self.assertIn("Play Shrug It Off first", summary_text)
        self.assertIn("confidence=0.88", summary_text)
        self.assertIn("Shared local guidance:", prompt_text)
        self.assertIn("Need block before taking the heavy hit.", prompt_text)


if __name__ == "__main__":
    unittest.main()
