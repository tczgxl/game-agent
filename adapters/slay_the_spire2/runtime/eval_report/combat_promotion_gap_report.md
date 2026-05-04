# Combat Promotion Gap Checklist

- generated_at: 2026-04-20T18:51:55.079296+00:00
- promotion_gate_status: ok
- offline_accuracy: 0.681298
- offline_pairwise_accuracy: 0.897251
- eval_rows: 1048
- live_capture_tag: live_coach
- live_capture_accuracy: 0.447619
- live_capture_rows: 315
- queue_pending_items: 0
- queue_auto_ready_items: 0
- queue_auto_ready_gate: gap>=0.0 conf>=0.35 max_eq=2 profiles=lagavulin_setup_window

## Shortest Checklist
1. [p1] High-Priority Sample Collection Slice | action=Collect additional samples for this encounter-turn slice and re-run refresh.
   encounter_signature=多尼斯异鸟, focus_turn=4, target_intent=output_mid_loss, suggested_additional_samples=31
2. [p1] High-Priority Sample Collection Slice | action=Collect additional samples for this encounter-turn slice and re-run refresh.
   encounter_signature=captured_state, focus_turn=4, target_intent=output_mid_loss, suggested_additional_samples=20
3. [p2] Weak Capture Segment | action=Target this capture segment with focused labels or sample balancing.
   segment=piles_present, accuracy=0.292683, rows=41
4. [p2] Weak Capture Segment | action=Target this capture segment with focused labels or sample balancing.
   segment=encounter_captured_state_captured_state, accuracy=0.313043, rows=115

